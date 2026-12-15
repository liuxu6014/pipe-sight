"""统一图片/导出资源；持久化队列与独立重试，不另建导出表。"""

import asyncio
import re
from copy import deepcopy
from typing import Any
from types import SimpleNamespace

from sqlalchemy import select

from app.business_ids import parse_business_id, wire_id
from app.business_time import format_business_time
from app.research.models.research_models import PipelineReportAsset, utcnow
from app.research.repositories.research_repository import ResearchDao
from app.research.services.export_storage import ReportExportStorage
from app.research.services.exporters import build_file
from app.research.services.model_generation import ModelGateway
from app.research.services.report_content import sections_from_markdown
from app.research.services.report_revision import report_revision
from app.research.services.reports import ResearchReportService
from config.database import AsyncSessionLocal
from exceptions.exception import ServiceException


class ResearchReportExportService:
    MAX_ATTEMPTS = 3
    _media_types = {
        'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'pdf': 'application/pdf',
        'png': 'image/png',
    }

    @classmethod
    def _extension(cls, mime) -> str:
        for ext, value in cls._media_types.items():
            if mime == value:
                return ext
        raise ServiceException(message='不支持的资源类型')

    @classmethod
    def _record_dict(cls, row) -> dict:
        ext = cls._extension(row.mime_type)
        return {
            'id': wire_id(row.id),
            'exportId': wire_id(row.id),
            'reportId': wire_id(row.report_id),
            'taskId': wire_id(row.task_id),
            'type': row.type,
            'format': ext,
            'status': row.status,
            'contentType': row.mime_type,
            'reportVersionNo': row.config_snapshot.get('version'),
            'errorMessage': row.error or '',
            'createdAt': format_business_time(row.created_at),
            'downloadUrl': f'/pipeline/research/assets/{row.id}/download' if row.status == 'completed' else '',
        }

    @classmethod
    async def create(cls, db, *, user_id, report_id, file_format, allow_draft=False) -> dict:
        if file_format not in {'docx', 'pdf'}:
            raise ServiceException(message='仅支持 DOCX/PDF 导出')
        # Serialize create/reuse against this report's edits and other requests,
        # including requests from another API process. The snapshot is read only
        # after this database lock is acquired and committed before returning.
        report, _ = await ResearchReportService._get_export_report(
            db, user_id, report_id, allow_draft=allow_draft, lock=True
        )
        snapshot = {
            'version': report.version,
            'revision': report_revision(report),
            'allowDraft': bool(allow_draft),
            'report': ResearchReportService.export_snapshot(report),
        }
        pending = await db.scalars(
            select(PipelineReportAsset)
            .where(
                PipelineReportAsset.report_id == report.id,
                PipelineReportAsset.type == 'export',
                PipelineReportAsset.mime_type == cls._media_types[file_format],
                PipelineReportAsset.status.in_(['queued', 'running']),
                PipelineReportAsset.config_snapshot['version'].as_integer() == report.version,
                PipelineReportAsset.config_snapshot['revision'].as_string() == snapshot['revision'],
                PipelineReportAsset.config_snapshot['allowDraft'].as_boolean() == bool(allow_draft),
            )
            .order_by(PipelineReportAsset.id.desc())
        )
        for existing in pending:
            if existing.config_snapshot == snapshot:
                await db.commit()
                return cls._record_dict(existing)
        row = PipelineReportAsset(
            report_id=report.id,
            type='export',
            mime_type=cls._media_types[file_format],
            status='queued',
            config_snapshot=snapshot,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        await ResearchDao.add_report_export(db, row)
        await db.commit()
        return cls._record_dict(row)

    @classmethod
    async def list(cls, db, *, user_id, report_id, include_all=False) -> dict:
        await ResearchReportService._owned(db, user_id, report_id, include_all=include_all)
        rows = await ResearchDao.list_assets(db, report_id, 'export')
        return {'rows': [cls._record_dict(row) for row in rows], 'total': len(rows)}

    _BOLD_HEADING_RE = re.compile(r'^\*\*(.+?)\*\*$')
    _MARKDOWN_HEADING_RE = re.compile(r'^#{2,3}\s+(.+?)\s*#*$')

    @classmethod
    def _heading_title(cls, block: str) -> str | None:
        stripped = block.strip()
        if not stripped or stripped.startswith('!['):
            return None
        for pattern in (cls._BOLD_HEADING_RE, cls._MARKDOWN_HEADING_RE):
            match = pattern.match(stripped)
            if match:
                title = match.group(1).strip()
                return title if title and len(title) <= 60 else None  # noqa: PLR2004
        return None

    @classmethod
    def _sections_with_ranges(cls, blocks: 'list[str]') -> 'list[tuple[str, int, int]]':
        headings = [
            (index, title)
            for index, block in enumerate(blocks)
            if (title := cls._heading_title(block)) is not None
        ]
        sections = []
        for position, (index, title) in enumerate(headings):
            end = headings[position + 1][0] if position + 1 < len(headings) else len(blocks)
            if '参考' in title:
                continue
            body = [
                block.strip()
                for block in blocks[index + 1 : end]
                if block.strip() and not block.strip().startswith('![')
            ]
            if body:
                sections.append((title, index, end))
        return sections

    @classmethod
    def _content_sections(cls, content: str) -> 'list[tuple[str, str]]':
        """从正文拆出（章节标题, 正文），排除参考资料；兼容 **标题** 与 Markdown ## 标题。"""
        blocks = str(content or '').split('\n\n')
        sections = []
        for title, start, end in cls._sections_with_ranges(blocks):
            lines = [
                block.strip()
                for block in blocks[start + 1 : end]
                if block.strip() and not block.strip().startswith('![')
            ]
            if lines:
                sections.append((title, '\n'.join(lines)))
        return sections

    IMAGE_REALISTIC_STYLE = (
        '真实摄影照片风格，模拟真实现场场景，写实照片质感，自然光影，真实材质与细节，专业纪实摄影，'
        '非卡通，非动画，非插画，非扁平信息图，不出现文字、水印或标志'
    )

    @classmethod
    def _realistic_image_prompt(cls, prompt: str) -> str:
        text = str(prompt or '').strip()
        if not text or '专业纪实摄影，非卡通' in text:
            return text
        return text if text.endswith(('。', '.', '；', ';')) else f'{text}。' + cls.IMAGE_REALISTIC_STYLE

    @classmethod
    async def queue_images(cls, db, job, report) -> None:
        # 情报简报（日报/周报/月报）不生成配图。
        if str(getattr(report, 'type', '') or '').lower() in {'daily', 'weekly', 'monthly'}:
            return
        config = job.config_snapshot['template'].get('image_config') or {}
        if not config.get('enabled'):
            return
        model = job.config_snapshot.get('image_model')
        if not model:
            raise ServiceException(message='图片模型未配置')
        count = int(config.get('count', 1))
        if not 1 <= count <= 10:  # noqa: PLR2004
            raise ServiceException(message='配图数量须在 1 至 10 之间')
        text_model = job.config_snapshot.get('model')
        sections = cls._content_sections(str(report.content or ''))
        # 启用配图后每个正文章节各生成一张并插入该章节；识别不到章节标题时才按配置数量回退。
        targets = (
            [(index, title, text) for index, (title, text) in enumerate(sections)]
            if sections
            else [(index, '', '') for index in range(count)]
        )
        for position, (section_index, section_title, section_text) in enumerate(targets, start=1):
            excerpt = section_text[:400].strip()
            base_prompt = str(config.get('prompt') or report.title)
            subject_parts = [base_prompt]
            if section_title:
                subject_parts.append(f'本节标题：{section_title}')
            if excerpt:
                subject_parts.append(f'本节内容：{excerpt}')
            prompt = cls._realistic_image_prompt('\n'.join(subject_parts))
            row = PipelineReportAsset(
                report_id=report.id,
                task_id=job.id,
                type='image',
                mime_type='image/png',
                prompt=prompt,
                model_id=parse_business_id(model['id']),
                config_snapshot={
                    'model': deepcopy(model),
                    'image_config': deepcopy(config),
                    'text_model': deepcopy(text_model) if text_model else None,
                    'title': report.title,
                    'section_index': section_index,
                    'section_title': section_title,
                    'section_excerpt': excerpt,
                },
                position=str(position),
                status='queued',
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            await ResearchDao.add_report_export(db, row)

    @classmethod
    async def process(cls, export_id, worker_id='asset-worker') -> None:
        export_id = parse_business_id(export_id)
        # 资源表没有租约列。使用行锁跨外部调用：进程退出回滚 queued；
        # 锁竞争 SKIP LOCKED；按稳定资源 ID 寻找落盘文件避免重复收费。
        async with AsyncSessionLocal() as db:
            row = await db.scalar(
                select(PipelineReportAsset)
                .where(PipelineReportAsset.id == export_id, PipelineReportAsset.status == 'queued')
                .with_for_update(skip_locked=True)
            )
            if not row:
                return
            ext = cls._extension(row.mime_type)
            key = ReportExportStorage.build_key(
                row.id, ext, row.created_at.year, row.created_at.month, row.created_at.day
            )
            row.status = 'running'
            try:
                try:
                    content = await asyncio.to_thread(ReportExportStorage.read, key)
                except FileNotFoundError:
                    if row.type == 'image':
                        if (row.config_snapshot or {}).get('kind') == 'mindmap':
                            from app.research.services.diagrams import render_mindmap_png  # noqa: PLC0415

                            content = await render_mindmap_png(row.config_snapshot['structure'])
                        else:
                            prompt = row.prompt
                            if (row.config_snapshot or {}).get('kind') not in {'concept', 'mindmap'}:
                                # 所有正文配图统一强制写实摄影风格，避免模板/手动提示词生成卡通动画插画。
                                prompt = cls._realistic_image_prompt(prompt)
                            content = await ModelGateway.call(
                                db,
                                row.config_snapshot['model'],
                                capability='image_generate',
                                prompt=prompt,
                                request_id=row.id,
                                task_id=row.task_id,
                            )
                    else:
                        _, mime, content = await asyncio.to_thread(
                            build_file, SimpleNamespace(**row.config_snapshot['report']), ext, is_draft=False
                        )
                        if mime != row.mime_type:
                            raise ValueError('MIME mismatch') from None
                    await asyncio.to_thread(ReportExportStorage.write, key, content)
                row.storage_key = key
                row.status, row.error = 'completed', None
                if row.type == 'image':
                    await cls._generate_caption(row, db)
                    await cls._embed_image(row, db)
            except asyncio.CancelledError:
                raise
            except Exception:
                row.status, row.error = 'failed', '资源生成失败；请检查模型配置后明确重试'
            row.updated_at = utcnow()
            await db.commit()

    @classmethod
    async def _embed_image(cls, row, db) -> None:
        """图片生成完成后，把 Markdown 图片标记插入报告正文的对应章节。"""
        from app.research.repositories.research_repository import ResearchDao  # noqa: PLC0415

        report = await ResearchDao.get_report(db, row.report_id, None, lock=True)
        if report is None:
            return
        content = str(report.content or '')
        marker_id = f'asset:{row.id}'
        caption = (row.caption or '').strip()
        if marker_id in content:
            # 图片重新生成后，同步正文中已有标记的图注（保留 图N 编号）。
            if caption:
                import re  # noqa: PLC0415

                pattern = re.compile(r'!\[(图\d+\s+)?[^\]]*\]\(' + re.escape(marker_id) + r'\)')

                def replace_alt(match: Any) -> str:
                    return f'![{match.group(1) or ""}{caption}]({marker_id})'

                updated = cls._renumber_figures(pattern.sub(replace_alt, content))
                if updated != content:
                    report.content = updated
                    report.updated_at = utcnow()
                    from app.research.models.research_models import PipelineReportVersion  # noqa: PLC0415
                    from sqlalchemy import update  # noqa: PLC0415

                    await db.execute(
                        update(PipelineReportVersion)
                        .where(
                            PipelineReportVersion.report_id == report.id,
                            PipelineReportVersion.version == report.version,
                        )
                        .values(content=report.content, sections=sections_from_markdown(report.content))
                    )
            return
        kind = (row.config_snapshot or {}).get('kind') or 'illustration'
        if not caption:
            caption = {'concept': '概念图', 'mindmap': '思维导图'}.get(kind, '配图')
        marker = f'![{caption}]({marker_id})'
        blocks = content.split('\n\n')
        ranges = cls._sections_with_ranges(blocks)
        usable = [(start, end) for _, start, end in ranges] or [(0, len(blocks))]
        if kind == 'mindmap':
            target = usable[-1]
        elif kind == 'concept':
            target = usable[min(1, len(usable) - 1)]
        else:
            target = None
            section_title = str((row.config_snapshot or {}).get('section_title') or '').strip()
            if section_title:
                target = next(((start, end) for title, start, end in ranges if title == section_title), None)
            if target is None:
                try:
                    position = max(0, int(str((row.config_snapshot or {}).get('section_index') or 0)))
                except ValueError:
                    position = 0
                target = usable[position % len(usable)]
        insert_at = target[1]
        if insert_at <= target[0]:
            insert_at = target[0] + 1
        lead_in = await cls._figure_lead_in(row, db)
        insert_blocks = ([lead_in] if lead_in else []) + [marker]
        for offset, block in enumerate(insert_blocks):
            blocks.insert(min(insert_at + offset, len(blocks)), block)
        report.content = cls._renumber_figures('\n\n'.join(blocks))
        # 插图属于内容补充，不产生新版本号；同步当前版本的 content，
        # 避免版本内容与报告正文不一致导致前端降级为纯文本渲染。
        report.updated_at = utcnow()
        from app.research.models.research_models import PipelineReportVersion  # noqa: PLC0415
        from sqlalchemy import update  # noqa: PLC0415

        await db.execute(
            update(PipelineReportVersion)
            .where(PipelineReportVersion.report_id == report.id, PipelineReportVersion.version == report.version)
            .values(content=report.content, sections=sections_from_markdown(report.content))
        )

    @classmethod
    async def _figure_lead_in(cls, row, db) -> str:
        """让正文用一句话引出配图（编号在重排阶段统一写入）。"""
        snapshot = row.config_snapshot or {}
        text_model = snapshot.get('text_model')
        excerpt = str(snapshot.get('section_excerpt') or '')[:600]
        if not text_model or not excerpt:
            return ''
        caption = (row.caption or '').strip() or snapshot.get('section_title') or ''
        try:
            answer = await ModelGateway.call(
                db,
                text_model,
                capability='text_generate',
                prompt=(
                    '下面是一段科技报告正文和一张即将插入的配图。请写一句引出配图的话，'
                    '不超过45字，以“如图所示，”开头（不要写具体编号），概括图与该段内容的对应关系。'
                    '只能依据给定段落，不得编造数据或结论，不要使用引号。\n'
                    f'段落：{excerpt}\n配图内容：{caption}'
                ),
                system_prompt='你是科技报告编辑，只输出一句话，不输出解释。',
                request_id=f'{row.id}:lead',
                task_id=row.task_id,
            )
        except Exception:  # noqa: BLE001 —— 引出语失败不阻塞配图入库
            return ''
        text = str(answer or '').strip().strip('。')
        if not text:
            return ''
        text = text.replace('如图X所示', '如图所示')
        return text + '。'

    @staticmethod
    def _renumber_figures(content: str) -> str:
        """按正文出现顺序给图片编「图N」号，并同步引出语的编号。"""
        import re  # noqa: PLC0415

        blocks = content.split('\n\n')
        marker_pattern = re.compile(r'^!\[(.*?)\]\(asset:(\d+)\)$')
        number = 0
        numbers = {}
        for index, block in enumerate(blocks):
            match = marker_pattern.match(block.strip())
            if not match:
                continue
            number += 1
            caption = re.sub(r'^图\d+\s*', '', match.group(1).strip()) or '配图'
            blocks[index] = f'![图{number} {caption}](asset:{match.group(2)})'
            numbers[index] = number
        for index, figure_number in numbers.items():
            if index == 0:
                continue
            previous = blocks[index - 1].strip()
            if previous.startswith('如图') and previous.endswith('。'):
                rest = re.sub(r'^(?:如图[\dX]*所示[，,]|如图所示[，,])+', '', previous)
                blocks[index - 1] = f'如图{figure_number}所示，{rest}'
        return '\n\n'.join(blocks)

    @classmethod
    async def _generate_caption(cls, row, db) -> None:
        text_model = (row.config_snapshot or {}).get('text_model')
        if not text_model:
            return
        title = (row.config_snapshot or {}).get('title') or ''
        try:
            caption = await ModelGateway.call(
                db,
                text_model,
                capability='text_generate',
                prompt=(
                    '为下面这张报告配图写一句简短的中文图注，只描述图片内容，10 到 30 字，'
                    '不要包含“图”字编号，不要输出引号或多余解释。\n'
                    f'报告标题：{title}\n配图生成提示词：{row.prompt}'
                ),
                system_prompt='你是科技报告配图说明撰写助手，只输出一句中文图注，不输出任何其他内容。',
                request_id=f'{row.id}:caption',
                task_id=row.task_id,
            )
            row.caption = str(caption).strip()[:200]
        except Exception:
            # 图注失败不连累图片本身；保持为空，前端按无图注处理。
            row.caption = None

    @classmethod
    async def retry(cls, db, user_id, asset_id) -> dict:
        row = await ResearchDao.get_asset(db, asset_id, user_id, lock=True)
        if not row:
            raise ServiceException(message='资源不存在或无权访问')
        if row.status == 'completed':
            return cls._record_dict(row)
        if row.status != 'failed':
            raise ServiceException(message='仅失败资源可重试')
        if row.type == 'image' and (row.config_snapshot or {}).get('kind') != 'mindmap':
            model_id = (row.config_snapshot.get('model') or {}).get('id')
            model = await ResearchDao.get_model(db, model_id) if model_id is not None else None
            if not model or not model.is_enabled or 'image_generate' not in (model.capabilities or []):
                raise ServiceException(message='配图需配置启用且具备 image_generate 能力的模型')
            if model.provider not in ModelGateway.supported_providers:
                raise ServiceException(message='图片模型原生协议不受支持，请明确配置 compatible 端点')
        row.status, row.error = 'queued', None
        await db.commit()
        return cls._record_dict(row)

    @classmethod
    async def download(cls, db, *, user_id, export_id) -> tuple[str, str, bytes]:
        row = await ResearchDao.get_asset(db, export_id, user_id)
        if not row or row.status != 'completed' or not row.storage_key:
            raise ServiceException(message='资源不存在、尚未完成或无权访问')
        try:
            content = await asyncio.to_thread(ReportExportStorage.read, row.storage_key)
        except OSError:
            raise ServiceException(message='资源文件已失效') from None
        return f'{row.id}.{cls._extension(row.mime_type)}', row.mime_type, content
