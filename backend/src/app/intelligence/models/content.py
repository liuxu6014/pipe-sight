"""Canonical collected content: news, paper abstracts, and one category each."""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.business_ids import business_pk
from app.business_time import BeijingAuditTime, audit_now, server_now
from app.intelligence.models.categories import PipelineCategory
from config.database import Base

__all__ = ['PipelineArticle', 'PipelineCategory', 'PipelinePaper']


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PipelineArticle(Base):
    __tablename__ = 'news_articles'
    __table_args__ = (
        CheckConstraint('length(trim(title)) > 0 AND length(trim(url)) > 0', name='ck_news_articles_title_url'),
        {'comment': '新闻网站与公众号的文章，不包含人工审核或交接字段'},
    )

    id = business_pk(comment='文章ID')
    source_id = Column(
        BigInteger, ForeignKey('data_sources.id', ondelete='RESTRICT'), nullable=False, comment='来源ID；类型在来源表'
    )
    title = Column(String(1000), nullable=False, comment='原文标题')
    url = Column(Text, nullable=False, comment='规范化原文地址')
    author = Column(Text, nullable=True, comment='原始作者，未知时为空')
    published_at = Column(DateTime(timezone=True), nullable=True, comment='来源原文发布时间，不是平台入库时间')
    content = Column(Text, nullable=True, comment='原文正文')
    content_zh = Column(Text, nullable=True, comment='中文译文，原文已中文则无需重复保存')
    summary = Column(Text, nullable=True, comment='约200字中文摘要，基于原文生成；短原文允许更短，未处理时为空')
    entities = Column(
        JSON().with_variant(JSONB(), 'postgresql'),
        nullable=True,
        comment='核心事件实体JSON数组；每项含type与name，通常3至5项，最多6项；不为凑数补齐类型',
    )
    ai_insight = Column(
        JSON().with_variant(JSONB(), 'postgresql'),
        nullable=True,
        comment='管网洞察六字段JSON对象；仅官网来源新闻有值，普通新闻为NULL；每字段为附原文依据的中文字符串',
    )
    category_id = Column(
        BigInteger,
        ForeignKey('categories.id', ondelete='RESTRICT'),
        nullable=True,
        comment='唯一类别ID；未分类或未命中为空',
    )
    is_pushed = Column(Boolean, nullable=False, default=False, server_default='false', comment='是否已成功推送')
    created_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        comment='平台入库时间',
    )
    updated_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        onupdate=audit_now,
        comment='更新时间',
    )
    source = relationship('PipelineSource', lazy='selectin')
    category = relationship('PipelineCategory', lazy='selectin')


Index('uk_news_articles_url', func.md5(PipelineArticle.url), unique=True)
Index('idx_news_articles_published_at', PipelineArticle.published_at.desc(), PipelineArticle.id)
Index(
    'idx_news_articles_source_id',
    PipelineArticle.source_id,
    PipelineArticle.published_at.desc(),
    PipelineArticle.id,
)
Index(
    'idx_news_articles_category_id',
    PipelineArticle.category_id,
    PipelineArticle.published_at.desc(),
    PipelineArticle.id,
)


class PipelinePaper(Base):
    __tablename__ = 'papers'
    __table_args__ = (
        CheckConstraint('length(trim(title)) > 0', name='ck_papers_title'),
        CheckConstraint(
            "nullif(trim(doi), '') IS NOT NULL OR nullif(trim(url), '') IS NOT NULL", name='ck_papers_source_link'
        ),
        CheckConstraint(
            "published_date IS NULL OR CASE WHEN published_date ~ '^[0-9]{4}(-[0-9]{2}){0,2}$' "
            'THEN make_date(substring(published_date, 1, 4)::integer, '
            "coalesce(nullif(substring(published_date, 6, 2), '')::integer, 1), "
            "coalesce(nullif(substring(published_date, 9, 2), '')::integer, 1)) IS NOT NULL ELSE false END",
            name='ck_papers_published_date',
        ).ddl_if(dialect='postgresql'),
        {'comment': '论文文献信息及中英文摘要，不保存全文'},
    )
    id = business_pk(comment='论文ID')
    source_id = Column(
        BigInteger, ForeignKey('data_sources.id', ondelete='SET NULL'), nullable=True, comment='论文来源ID'
    )
    title = Column(String(1000), nullable=False, comment='原始论文标题')
    title_zh = Column(String(1000), nullable=True, comment='中文论文标题')
    url = Column(Text, nullable=True, comment='论文来源页面，不表示平台拥有全文')
    doi = Column(String(255), nullable=True, comment='不含URL前缀的规范化DOI')
    authors = Column(Text, nullable=True, comment='原始作者名单')
    journal = Column(String(255), nullable=True, comment='期刊或会议名称')
    journal_id = Column(
        BigInteger, ForeignKey('journals.id', ondelete='SET NULL'), nullable=True, comment='规范化期刊ID，关联journals.id'
    )
    published_date = Column(String(10), nullable=True, comment='真实发表日期：YYYY或YYYY-MM或YYYY-MM-DD')
    abstract = Column(Text, nullable=True, comment='原文摘要')
    abstract_zh = Column(Text, nullable=True, comment='中文摘要')
    summary = Column(Text, nullable=True, comment='采集处理时生成的中文概述，不替换原始论文摘要')
    entities = Column(
        JSON().with_variant(JSONB(), 'postgresql'),
        nullable=True,
        comment='核心研究实体JSON数组；仅依据标题及摘要，最多6项，不推测作者机构或论文全文',
    )
    ai_insight = Column(
        JSON().with_variant(JSONB(), 'postgresql'),
        nullable=True,
        comment='论文AI解读四字段JSON对象；仅依据标题和摘要，缺少证据的字段为null',
    )
    category_id = Column(
        BigInteger, ForeignKey('categories.id', ondelete='RESTRICT'), nullable=True, comment='唯一类别ID'
    )
    is_pushed = Column(Boolean, nullable=False, default=False, server_default='false', comment='是否已成功推送')
    created_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        comment='平台入库时间',
    )
    updated_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        onupdate=audit_now,
        comment='更新时间',
    )
    source = relationship('PipelineSource', lazy='selectin')
    category = relationship('PipelineCategory', lazy='selectin')


Index('uk_papers_doi', PipelinePaper.doi, unique=True, postgresql_where=text('doi IS NOT NULL'))
Index(
    'uk_papers_url', func.md5(PipelinePaper.url), unique=True, postgresql_where=text('doi IS NULL AND url IS NOT NULL')
)
# Match the existing PostgreSQL partial-date ordering expression, not lexical YYYY[-MM[-DD]].
paper_date = func.rpad(PipelinePaper.published_date, 10, '-01')
Index('idx_papers_date', paper_date.desc(), PipelinePaper.id).ddl_if(dialect='postgresql')
Index('idx_papers_category_id', PipelinePaper.category_id, paper_date.desc(), PipelinePaper.id).ddl_if(
    dialect='postgresql'
)
Index('idx_papers_source_id', PipelinePaper.source_id)
Index('idx_papers_journal_id', PipelinePaper.journal_id)


class Journal(Base):
    __tablename__ = 'journals'
    __table_args__ = (
        CheckConstraint('length(trim(name)) > 0', name='ck_journals_name'),
        {'comment': '规范化期刊维度表；papers.journal 原始值经规范化后指向本表'},
    )
    id = business_pk(comment='期刊ID')
    name = Column(String(255), nullable=False, comment='规范后期刊名')
    created_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        comment='期刊建档时间',
    )
    updated_at = Column(
        BeijingAuditTime(),
        nullable=False,
        default=audit_now,
        server_default=server_now(),
        onupdate=audit_now,
        comment='期刊名称最近更新时间',
    )


Index('uk_journals_name', Journal.name, unique=True)
