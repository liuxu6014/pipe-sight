"""报告概念图与思维导图：从报告正文提炼结构，再渲染为图片资源。

概念图：文本模型提炼概念与关系 → 生图模型生成概念图。
思维导图：文本模型提炼层级树 → graphviz 直接渲染 PNG，不走生图模型。
两者复用 ``report_assets``（``type='image'``），以 ``config_snapshot.kind`` 区分：
``illustration``（既有配图）、``concept``（概念图）、``mindmap``（思维导图）。
"""

from __future__ import annotations

import asyncio
import json
import re
from copy import deepcopy
from typing import Any

from app.business_ids import parse_business_id, wire_id
from app.research.models.research_models import PipelineReportAsset, utcnow
from app.research.repositories.research_repository import ResearchDao
from app.research.services.model_generation import ModelGateway
from app.research.services.reports import ResearchReportService
from exceptions.exception import ServiceException

MAX_CONCEPTS = 10
MAX_RELATIONS = 20
MAX_TREE_NODES = 40
MAX_ITEM_CHARS = 200


def _parse_json(answer: str) -> dict:
    fenced = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', answer.strip(), re.DOTALL | re.IGNORECASE)
    if fenced:
        answer = fenced[1]
    value = json.loads(answer)
    if not isinstance(value, dict):
        raise ValueError('not an object')
    return value


def _clean_str(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError('not a string')
    return value.strip()[:MAX_ITEM_CHARS]


def _valid_concept_structure(value: dict) -> dict:
    title = _clean_str(value.get('title') or '报告主题')
    concepts = value.get('concepts')
    relations = value.get('relations')
    if not isinstance(concepts, list) or not 1 <= len(concepts) <= MAX_CONCEPTS:
        raise ValueError('concepts invalid')
    nodes = []
    for item in concepts:
        if not isinstance(item, dict):
            raise ValueError('concept invalid')
        name = _clean_str(item.get('name'))
        detail = item.get('detail')
        detail = _clean_str(detail) if isinstance(detail, str) and detail.strip() else ''
        if not name:
            raise ValueError('concept name empty')
        nodes.append({'name': name, 'detail': detail})
    edges = []
    if relations is not None:
        if not isinstance(relations, list) or len(relations) > MAX_RELATIONS:
            raise ValueError('relations invalid')
        for item in relations:
            if not isinstance(item, dict):
                raise ValueError('relation invalid')
            edge = {
                'from': _clean_str(item.get('from')),
                'to': _clean_str(item.get('to')),
                'label': _clean_str(item.get('label')) if isinstance(item.get('label'), str) and item.get('label') else '',
            }
            if not edge['from'] or not edge['to']:
                raise ValueError('relation endpoint empty')
            edges.append(edge)
    return {'title': title, 'concepts': nodes, 'relations': edges}


def _valid_tree(value: dict, budget: int = MAX_TREE_NODES) -> dict:
    def walk(node: Any) -> dict:
        if not isinstance(node, dict):
            raise ValueError('tree node invalid')
        name = _clean_str(node.get('name'))
        if not name:
            raise ValueError('tree node name empty')
        children = node.get('children') or []
        if not isinstance(children, list):
            raise ValueError('tree children invalid')
        return {'name': name, 'children': [walk(child) for child in children]}

    title = _clean_str(value.get('title') or '报告主题')
    children = value.get('children')
    if not isinstance(children, list) or not children:
        raise ValueError('tree children empty')
    tree = {'title': title, 'children': [walk(child) for child in children]}

    def count(node: dict) -> int:
        return 1 + sum(count(child) for child in node.get('children') or [])

    total = 1 + sum(count(child) for child in tree['children'])
    if total > budget:
        raise ValueError('tree too large')
    return tree


_CONCEPT_SYSTEM = (
    '你是科技情报概念提炼助手。阅读给定的报告正文，提炼其中的核心概念及其关系，用于绘制概念图。'
    '概念应为报告中的关键技术、研究对象、方法与结论，不编造正文没有的概念。'
    '关系只写正文明确表达的联系。'
    '仅返回 JSON：{"title":"主题","concepts":[{"name":"概念","detail":"一句话说明"}],'
    '"relations":[{"from":"概念A","to":"概念B","label":"关系"}]}。'
    'concepts 为 3 至 10 项；relations 可为空数组，最多 20 项。不输出解释。'
)

_TREE_SYSTEM = (
    '你是科技情报思维导图提炼助手。阅读给定的报告正文，提炼出一棵层级结构树，用于绘制思维导图。'
    '根为主题，子节点为正文中的要点；层级不超过 4 层，总节点不超过 40 个。'
    '不编造正文没有的要点。'
    '仅返回 JSON：{"title":"主题","children":[{"name":"分支","children":[{"name":"子项"}]}]}。'
    '不输出解释。'
)


class ResearchReportDiagramService:
    @staticmethod
    async def _history_snapshot(db, report) -> dict:
        history = await ResearchDao.get_report_version(db, report.id, report.version)
        if not history:
            raise ServiceException(message='报告尚无历史版本，不能生成图形')
        return deepcopy(history.model_snapshot or {})

    @staticmethod
    async def _text_model(db, snapshot) -> dict:
        model = snapshot.get('model')
        if not model or not isinstance(model, dict):
            raise ServiceException(message='报告缺少文本模型快照，不能提炼结构')
        return model

    @staticmethod
    async def _extract(db, report, *, kind: str) -> dict:
        snapshot = await ResearchReportDiagramService._history_snapshot(db, report)
        text_model = await ResearchReportDiagramService._text_model(db, snapshot)
        content = (report.content or '').strip()
        if not content:
            raise ServiceException(message='报告正文为空，不能生成图形')
        # 只取正文前一段预算，避免超上下文；正文结构提炼不需要全文。
        source = content[:40000]
        system_prompt = _CONCEPT_SYSTEM if kind == 'concept' else _TREE_SYSTEM
        answer = await ModelGateway.call(
            db,
            text_model,
            capability='text_generate',
            system_prompt=system_prompt,
            prompt=f'报告正文：\n{source}',
            request_id=f'{report.id}:diagram:{kind}',
        )
        try:
            value = _parse_json(str(answer))
            return _valid_concept_structure(value) if kind == 'concept' else _valid_tree(value)
        except (ValueError, TypeError) as error:
            raise ServiceException(message='模型没有返回有效的图形结构，请重试') from error

    @staticmethod
    def _concept_image_prompt(structure: dict) -> str:
        concepts = '；'.join(
            f'{item["name"]}' + (f'（{item["detail"]}）' if item['detail'] else '') for item in structure['concepts']
        )
        relations = '；'.join(
            f'{item["from"]}→{item["to"]}' + (f'：{item["label"]}' if item['label'] else '') for item in structure['relations']
        )
        return (
            f'请生成一张清晰的中文概念图，主题为「{structure["title"]}」。'
            f'概念节点：{concepts}。'
            f'概念间关系：{relations or "无明确关系"}。'
            '风格简洁、层次分明、适合科技报告插图，文字使用简体中文。'
        )

    @classmethod
    async def _queue(cls, db, report, *, kind: str, structure: dict, text_model: dict, image_model: dict | None, prompt: str) -> dict:
        row = PipelineReportAsset(
            report_id=report.id,
            type='image',
            mime_type='image/png',
            prompt=prompt,
            model_id=parse_business_id((image_model or text_model)['id']),
            config_snapshot={
                'kind': kind,
                'structure': structure,
                'model': deepcopy(image_model) if image_model else None,
                'text_model': deepcopy(text_model),
                'title': report.title,
            },
            position=kind,
            status='queued',
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        await ResearchDao.add_report_export(db, row)
        await db.commit()
        return {'id': wire_id(row.id), 'kind': kind, 'status': row.status, 'prompt': prompt}

    @classmethod
    async def create_concept(cls, db, *, user_id, report_id) -> dict:
        report = await ResearchReportService._owned(db, user_id, report_id)
        if str(getattr(report, 'type', '') or '').lower() in {'daily', 'weekly', 'monthly'}:
            raise ServiceException(message='情报简报不支持配图')
        snapshot = await cls._history_snapshot(db, report)
        text_model = await cls._text_model(db, snapshot)
        image_model = snapshot.get('image_model')
        if not image_model or not isinstance(image_model, dict):
            raise ServiceException(message='报告缺少生图模型快照，不能生成概念图')
        structure = await cls._extract(db, report, kind='concept')
        prompt = cls._concept_image_prompt(structure)
        return await cls._queue(db, report, kind='concept', structure=structure, text_model=text_model, image_model=image_model, prompt=prompt)

    @classmethod
    async def create_mindmap(cls, db, *, user_id, report_id) -> dict:
        report = await ResearchReportService._owned(db, user_id, report_id)
        if str(getattr(report, 'type', '') or '').lower() in {'daily', 'weekly', 'monthly'}:
            raise ServiceException(message='情报简报不支持配图')
        snapshot = await cls._history_snapshot(db, report)
        text_model = await cls._text_model(db, snapshot)
        tree = await cls._extract(db, report, kind='mindmap')
        prompt = tree['title']
        return await cls._queue(db, report, kind='mindmap', structure=tree, text_model=text_model, image_model=None, prompt=prompt)

    @classmethod
    async def regenerate_prompt(cls, db, *, user_id, asset_id, prompt) -> dict:
        """二次修改：以新提示词重新生成一张图片资源。"""
        prompt = (prompt or '').strip()
        if not prompt or len(prompt) > 4000:
            raise ServiceException(message='提示词须为 1 至 4000 字')
        row = await ResearchDao.get_asset(db, asset_id, user_id, lock=True)
        if not row or row.type != 'image':
            raise ServiceException(message='资源不存在、无权访问或不是图片资源')
        if row.status == 'queued' or row.status == 'running':
            raise ServiceException(message='资源正在处理中，请稍后再修改')
        old_key = row.storage_key
        row.prompt = prompt
        row.status, row.error = 'queued', None
        # 清掉旧文件键，保证按新提示词重新生成，而不是复用旧文件。
        row.storage_key = None
        if old_key:
            from app.research.services.export_storage import ReportExportStorage  # noqa: PLC0415

            # 同步删除旧文件，确保按新提示词重新生成而不是复用旧文件。
            try:
                await asyncio.to_thread(ReportExportStorage.remove, old_key)
            except (ValueError, OSError):
                pass
        await db.commit()
        return {'id': wire_id(row.id), 'status': row.status, 'prompt': prompt}


async def render_mindmap_png(tree: dict) -> bytes:
    """用 graphviz 把层级树渲染成 PNG。需要系统安装 graphviz。"""
    try:
        import graphviz  # noqa: PLC0415
    except ImportError as error:
        raise ServiceException(message='服务端未安装 graphviz，不能生成思维导图') from error

    def wrap(text: str, width: int = 14) -> str:
        value = str(text or '').strip()
        if not value:
            return ''
        lines = [value[index:index + width] for index in range(0, len(value), width)]
        return '\\n'.join(lines[:4])

    def build() -> bytes:
        font = 'WenQuanYi Zen Hei'
        # 横向分层（根在左、层级向右展开），并把长标签折行，避免生成数万像素宽的细条。
        dot = graphviz.Digraph(
            format='png',
            graph_attr={'fontname': font, 'rankdir': 'LR', 'ranksep': '0.45', 'nodesep': '0.3', 'dpi': '110', 'pad': '0.2'},
            node_attr={
                'shape': 'box', 'style': 'rounded,filled', 'fillcolor': '#eef5fb',
                'fontname': font, 'fontsize': '12', 'margin': '0.12,0.06',
            },
            edge_attr={'fontname': font, 'color': '#94a3b8'},
        )
        dot.node('root', wrap(tree.get('title') or '主题', 16), shape='box', style='rounded,filled',
                 fillcolor='#dbeafe', fontname=font, fontsize='14')
        counter = 0

        def add(parent_id, children):
            nonlocal counter
            for child in children or []:
                counter += 1
                node_id = f'n{counter}'
                dot.node(node_id, wrap(child.get('name') or ''))
                dot.edge(parent_id, node_id)
                add(node_id, child.get('children'))

        add('root', tree.get('children'))
        return dot.pipe(format='png')

    return await asyncio.to_thread(build)


__all__ = ['ResearchReportDiagramService', 'render_mindmap_png']
