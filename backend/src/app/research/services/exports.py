"""统一图片/导出资源；持久化队列与独立重试，不另建导出表。"""

import asyncio
from copy import deepcopy
from types import SimpleNamespace

from sqlalchemy import select

from app.business_ids import parse_business_id, wire_id
from app.business_time import format_business_time
from app.research.models.research_models import PipelineReportAsset, utcnow
from app.research.repositories.research_repository import ResearchDao
from app.research.services.export_storage import ReportExportStorage
from app.research.services.exporters import build_file
from app.research.services.model_generation import ModelGateway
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

    @classmethod
    async def queue_images(cls, db, job, report) -> None:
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
        for index in range(count):
            row = PipelineReportAsset(
                report_id=report.id,
                task_id=job.id,
                type='image',
                mime_type='image/png',
                prompt=str(config.get('prompt') or report.title),
                model_id=parse_business_id(model['id']),
                config_snapshot={
                    'model': deepcopy(model),
                    'image_config': deepcopy(config),
                    'text_model': deepcopy(text_model) if text_model else None,
                    'title': report.title,
                },
                position=str(index + 1),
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
                            content = await ModelGateway.call(
                                db,
                                row.config_snapshot['model'],
                                capability='image_generate',
                                prompt=row.prompt,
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
        if marker_id in content:
            return
        kind = (row.config_snapshot or {}).get('kind') or 'illustration'
        caption = (row.caption or '').strip()
        if not caption:
            caption = {'concept': '概念图', 'mindmap': '思维导图'}.get(kind, '配图')
        marker = f'![{caption}]({marker_id})'
        blocks = content.split('\n\n')
        headings = [
            index for index, block in enumerate(blocks)
            if block.lstrip().startswith('**') or block.lstrip().startswith('### ')
        ]
        boundaries = headings + [len(blocks)]
        sections = list(zip(boundaries, boundaries[1:])) or [(0, len(blocks))]
        usable = [item for item in sections if not blocks[item[0]].lstrip().startswith('**参考')] or sections
        if kind == 'mindmap':
            target = usable[-1]
        elif kind == 'concept':
            target = usable[min(1, len(usable) - 1)]
        else:
            try:
                position = max(1, int(str(row.position or '1')))
            except ValueError:
                position = 1
            target = usable[(position - 1) % len(usable)]
        insert_at = target[1]
        if insert_at <= target[0]:
            insert_at = target[0] + 1
        blocks.insert(min(insert_at, len(blocks)), marker)
        report.content = '\n\n'.join(blocks)
        report.version += 1
        report.updated_at = utcnow()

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
