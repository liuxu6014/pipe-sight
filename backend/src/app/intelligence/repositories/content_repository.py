"""Collected content queries using only canonical columns and bounded SQL pages."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, and_, case, cast, func, literal, or_, select

from app.business_ids import parse_business_id
from app.business_time import BeijingAuditTime, audit_as_utc
from app.intelligence.models.collection import PipelineSource
from app.intelligence.models.content import PipelineArticle, PipelineCategory, PipelinePaper
from app.library.models.materials import PipelineMaterial
from app.research.models.research_models import PipelineReport

SearchCursor = tuple[int, datetime, str, int]

# 检索结果总数封顶：精确 COUNT 对常见二字关键词会全表扫描（数秒），而分页展示本就不需要
# 精确到成千上万。用 LIMIT 提前停止，把 count 从秒级降到百毫秒级；前端也只展示前 100 页。
COUNT_CAP = 500


def _contains(value: str) -> str:
    return '%' + value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def _category_identity(value: Any) -> int | None:
    """A free-text filter may name a category rather than reference its ID."""
    try:
        return parse_business_id(value)
    except ValueError:
        return None


class ContentDao:
    @staticmethod
    async def filter_options(db: Any) -> dict[str, Any]:
        """Public facet labels only, independent of the current result page."""
        news_tags = (
            (
                await db.execute(
                    select(PipelineCategory.name)
                    .join(PipelineArticle, PipelineArticle.category_id == PipelineCategory.id)
                    .distinct()
                    .order_by(PipelineCategory.name)
                )
            )
            .scalars()
            .all()
        )
        paper_journals = (
            (
                await db.execute(
                    select(func.lower(func.trim(PipelinePaper.journal)))
                    .where(PipelinePaper.journal.isnot(None), PipelinePaper.journal != '')
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        paper_years = (
            (
                await db.execute(
                    select(func.substr(PipelinePaper.published_date, 1, 4))
                    .where(PipelinePaper.published_date.isnot(None))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        referenced = select(PipelineArticle.category_id).union(select(PipelinePaper.category_id))
        categories = (
            (
                await db.execute(
                    select(PipelineCategory.name)
                    .where(PipelineCategory.id.in_(referenced))
                    .distinct()
                    .order_by(PipelineCategory.name)
                )
            )
            .scalars()
            .all()
        )
        # Classification enablement controls future processing, not whether
        # users can filter historical articles by a configured category.
        article_categories = (
            (
                await db.execute(
                    select(PipelineCategory.name)
                    .where(PipelineCategory.applies_to.in_(['news', 'all']))
                    .order_by(PipelineCategory.sort_order, PipelineCategory.name, PipelineCategory.id)
                )
            )
            .scalars()
            .all()
        )
        return {
            'articleCategories': list(article_categories),
            'newsTags': list(news_tags),
            'journals': sorted({journal for journal in paper_journals if journal and journal.strip()}),
            'years': sorted({int(year) for year in paper_years if year and str(year).isdigit()}, reverse=True),
            'categories': list(categories),
        }

    @staticmethod
    def query(model: Any, **filters: Any) -> Any:
        statement = select(model)
        is_article = model is PipelineArticle
        is_paper = model is PipelinePaper
        is_public = is_article or is_paper
        if is_public:
            statement = statement.outerjoin(PipelineCategory, model.category_id == PipelineCategory.id)
        if is_article:
            statement = statement.join(PipelineSource, model.source_id == PipelineSource.id)
            source_type = filters.get('article_type')
            if source_type:
                statement = statement.where(PipelineSource.type == {'news': 'website'}.get(source_type, source_type))
        if model in {PipelineMaterial, PipelineReport}:
            statement = statement.where(model.user_id == filters['user_id'])
        if is_article:
            values = (model.title, model.content_zh, model.content, model.author)
            date = model.published_at
        elif is_paper:
            values = (model.title, model.title_zh, model.abstract_zh, model.abstract, model.authors)
            date = model.published_date
        elif model is PipelineMaterial:
            values = (model.name, func.coalesce(model.edited_text, model.extracted_text))
            date = model.updated_at
        else:
            values = (model.title, model.content)
            date = model.updated_at
        keyword = (filters.get('keyword') or '').strip()
        if keyword:
            search_values = values
            # 短关键词(≤2字，中文常见)只匹配标题/作者等短列：短词在长正文列中频率高、
            # trigram 选择性差，全列检索会退化为全表扫描（数秒）。≥3 字时 trigram 已足够选择性，走全文。
            if len(keyword) < 3 and is_public:
                search_values = (
                    (model.title, model.author)
                    if is_article
                    else (model.title, model.title_zh, model.authors)
                )
            statement = statement.where(or_(*(value.ilike(_contains(keyword), escape='\\') for value in search_values)))
        category_id = filters.get('category_id')
        if category_id is not None and is_public:
            identity = _category_identity(category_id)
            statement = statement.where(
                or_(PipelineCategory.id == identity, PipelineCategory.name == str(category_id))
                if identity is not None
                else PipelineCategory.name == str(category_id)
            )
        for name in ('tag', 'legacy_tag'):
            category = filters.get(name)
            if category and is_public:
                identity = _category_identity(category)
                statement = statement.where(
                    or_(PipelineCategory.id == identity, PipelineCategory.name == str(category))
                    if identity is not None
                    else PipelineCategory.name == category
                )
        categories = filters.get('tags') or filters.get('directions') or []
        if categories:
            if is_public:
                identities = [identity for value in categories if (identity := _category_identity(value)) is not None]
                statement = statement.where(
                    or_(
                        PipelineCategory.id.in_(identities),
                        PipelineCategory.name.in_([str(value) for value in categories]),
                    )
                )
            else:
                statement = statement.where(
                    or_(*(value.ilike(_contains(term), escape='\\') for term in categories for value in values))
                )
        for key, lower in (
            ('published_from', True),
            ('published_to', False),
            ('updated_from', True),
            ('updated_to', False),
        ):
            boundary = filters.get(key)
            if boundary is not None:
                if is_paper:
                    # A year-only date cannot honestly satisfy a day-level lower bound.
                    # Compare its available precision rather than inventing Jan 1 timestamps.
                    boundary = boundary.strftime('%Y-%m-%d')
                    bound = func.left(boundary, func.length(date))
                else:
                    bound = boundary
                statement = statement.where(date >= bound if lower else date <= bound)
        if is_paper:
            if filters.get('year_from'):
                statement = statement.where(func.left(date, 4) >= str(filters['year_from']))
            if filters.get('year_to'):
                statement = statement.where(func.left(date, 4) <= str(filters['year_to']))
            if filters.get('journal'):
                statement = statement.where(model.journal.ilike(_contains(filters['journal']), escape='\\'))
            if filters.get('institution'):
                term = filters['institution']
                partners = func.coalesce(model.ai_insight['partners'].as_string(), '')
                institutions = func.coalesce(model.ai_insight['institutions'].as_string(), '')
                statement = statement.where(
                    or_(partners.ilike(_contains(term), escape='\\'), institutions.ilike(_contains(term), escape='\\'))
                )
        return statement, date, values

    @classmethod
    async def _list(cls, db: Any, model: Any, **filters: Any) -> list[Any]:
        statement, date, values = cls.query(model, **filters)
        keyword = (filters.get('keyword') or '').strip()
        rank = (
            case(
                *[
                    (value.ilike(_contains(keyword), escape='\\'), len(values) - index)
                    for index, value in enumerate(values)
                ],
                else_=0,
            )
            if keyword and (filters.get('ranked', False) or filters.get('search_after') is not None)
            else 0
        )
        # A cursor must use the same score/date/type/id ordering as the merged service.
        kind = {
            PipelineArticle: 'news',
            PipelinePaper: 'paper',
            PipelineMaterial: 'document',
            PipelineReport: 'report',
        }[model]
        if model is PipelinePaper:
            # Compare the technical midnight anchor as an instant, not a date
            # string: truncating a news cursor would skip same-day papers.
            order_date = func.timezone(
                'UTC', cast(func.rpad(func.coalesce(date, '1970'), 10, '-01'), DateTime(timezone=False))
            )
            # 纯论文分页可用不可变文本日期命中索引；跨类型游标才需要上面的绝对时间。
            paper_sort_date = func.rpad(date, 10, '-01')
        elif isinstance(date.type, BeijingAuditTime):
            # Audit storage is Beijing wall time. Normalize SQL values before
            # coalescing/comparing with absolute search cursors, independently
            # of the PostgreSQL session TimeZone.
            order_date = func.coalesce(audit_as_utc(date), datetime(1970, 1, 1, tzinfo=timezone.utc))
            paper_sort_date = None
        else:
            order_date = func.coalesce(date, datetime(1970, 1, 1, tzinfo=timezone.utc))
            paper_sort_date = None
        cursor = filters.get('search_after')
        if cursor:
            score, cursor_date, cursor_kind, identity = cursor
            identity = parse_business_id(identity)
            # Match numeric ID ordering used by the cross-type cursor.
            statement = statement.where(
                or_(
                    rank < score,
                    and_(
                        rank == score,
                        or_(
                            order_date < cursor_date,
                            and_(
                                order_date == cursor_date,
                                or_(kind < cursor_kind, and_(kind == cursor_kind, model.id < identity)),
                            ),
                        ),
                    ),
                )
            )
        if not isinstance(rank, int):
            statement = statement.order_by(rank.desc())
        # 纯论文分页（无游标、无排名）按不可变文本日期排序以命中索引；其余用绝对时间。
        sort_date = (
            paper_sort_date
            if paper_sort_date is not None and cursor is None and not filters.get('ranked', False)
            else order_date
        )
        statement = statement.order_by(sort_date.desc(), model.id.desc())
        if filters.get('ranked', False) or cursor is not None:
            statement = statement.add_columns(
                (literal(rank) if isinstance(rank, int) else rank).label('_search_rank'),
                order_date.label('_search_cursor_date'),
            )
            result = await db.execute(statement.offset(filters.get('offset', 0)).limit(filters.get('limit', 20)))
            items = []
            for item, score, instant in result.all():
                item._search_rank, item._search_cursor_date = int(score), instant
                items.append(item)
            return items
        return (
            (await db.execute(statement.offset(filters.get('offset', 0)).limit(filters.get('limit', 20))))
            .scalars()
            .all()
        )

    @classmethod
    async def _count(cls, db: Any, model: Any, **filters: Any) -> int:
        statement, _, _ = cls.query(model, **filters)
        # 封顶计数：只取常数列并 LIMIT COUNT_CAP，避免为常见关键词做精确 count 全表扫描。
        capped = statement.with_only_columns(literal(1)).limit(COUNT_CAP).subquery()
        return (await db.execute(select(func.count()).select_from(capped))).scalar_one()

    @classmethod
    async def list_articles(cls, db: Any, **filters: Any) -> list[Any]:
        return await cls._list(db, PipelineArticle, **filters)

    @classmethod
    async def count_articles(cls, db: Any, **filters: Any) -> int:
        return await cls._count(db, PipelineArticle, **filters)

    @classmethod
    async def list_papers(cls, db: Any, **filters: Any) -> list[Any]:
        return await cls._list(db, PipelinePaper, **filters)

    @classmethod
    async def count_papers(cls, db: Any, **filters: Any) -> int:
        return await cls._count(db, PipelinePaper, **filters)

    @staticmethod
    async def get_article(db: Any, identity: str) -> PipelineArticle | None:
        return await db.get(PipelineArticle, parse_business_id(identity))

    @staticmethod
    async def get_paper(db: Any, identity: str) -> PipelinePaper | None:
        return await db.get(PipelinePaper, parse_business_id(identity))

    @classmethod
    async def list_search_materials(cls, db: Any, user_id: int, **filters: Any) -> list[Any]:
        return await cls._list(db, PipelineMaterial, user_id=user_id, **filters)

    @classmethod
    async def count_search_materials(cls, db: Any, user_id: int, **filters: Any) -> int:
        return await cls._count(db, PipelineMaterial, user_id=user_id, **filters)

    @classmethod
    async def list_search_reports(cls, db: Any, user_id: int, **filters: Any) -> list[Any]:
        return await cls._list(db, PipelineReport, user_id=user_id, **filters)

    @classmethod
    async def count_search_reports(cls, db: Any, user_id: int, **filters: Any) -> int:
        return await cls._count(db, PipelineReport, user_id=user_id, **filters)

    @staticmethod
    async def portal_overview_counts(db: Any, *, user_id: int, start: datetime, end: datetime) -> dict[str, int]:
        # One round trip; every aggregate describes the same database statement snapshot.
        expressions = []
        for kind, source_type in (('news', 'website'), ('wechat', 'wechat')):
            count = (
                select(func.count())
                .select_from(PipelineArticle)
                .join(PipelineSource)
                .where(PipelineSource.type == source_type)
            )
            expressions.append(count.scalar_subquery().label(f'{kind}_count'))
            expressions.append(
                count.where(PipelineArticle.created_at >= start, PipelineArticle.created_at < end)
                .scalar_subquery()
                .label(f'today_{kind}_count')
            )
        expressions.extend(
            [
                select(func.count()).select_from(PipelinePaper).scalar_subquery().label('paper_count'),
                select(func.count())
                .select_from(PipelinePaper)
                .where(PipelinePaper.created_at >= start, PipelinePaper.created_at < end)
                .scalar_subquery()
                .label('today_paper_count'),
                select(func.count())
                .select_from(PipelineReport)
                .where(PipelineReport.user_id == user_id)
                .scalar_subquery()
                .label('report_count'),
            ]
        )
        result = dict((await db.execute(select(*expressions))).mappings().one())
        result['today_added_count'] = sum(result[f'today_{kind}_count'] for kind in ('paper', 'news', 'wechat'))
        return result
