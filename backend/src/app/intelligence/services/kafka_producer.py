"""公众号采集 → Kafka topic ``news_pipeline`` 生产者。

把 PipeSight 公众号采集（wechat_rss）拉到的文章推送到与爬虫同一条
Kafka topic，交给 ``kafka_content_consumer`` 统一翻译/打标签/入库。
消息格式对齐消费端 ``_normalize_crawler_message``：
``{title,url,author,ctime,content,content_md,site_name,domain}``。
"""

from __future__ import annotations

import json

from aiokafka import AIOKafkaProducer

from config.env import KafkaConfig


def _published_at_to_unix(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value.timestamp())
    except (AttributeError, ValueError, OSError):
        return None


async def push_wechat_records(records: list[dict], account: str) -> int:
    """把公众号文章推送到 Kafka；返回成功推送条数。"""
    producer = AIOKafkaProducer(
        bootstrap_servers=KafkaConfig.kafka_bootstrap_servers,
        value_serializer=lambda value: json.dumps(value, ensure_ascii=False).encode('utf-8'),
    )
    await producer.start()
    pushed = 0
    try:
        for record in records:
            title = (record.get('title') or '').strip()
            url = (record.get('url') or '').strip()
            if not title or not url:
                continue
            message = {
                'title': title,
                'url': url,
                'author': record.get('author') or account,
                'ctime': _published_at_to_unix(record.get('published_at')),
                'content': record.get('content'),
                'content_md': None,
                'site_name': account,
                'domain': 'mp.weixin.qq.com',
            }
            await producer.send(KafkaConfig.kafka_topic, message)
            pushed += 1
    finally:
        await producer.stop()
    return pushed
