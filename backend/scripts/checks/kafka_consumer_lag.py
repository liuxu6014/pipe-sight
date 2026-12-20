"""查看 news_pipeline 消费组 pipesight_news_consumer 的积压（lag），不扰动消费组。"""
import asyncio

from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient

BOOTSTRAP = '172.16.4.182:9092'
TOPIC = 'news_pipeline'
GROUP = 'pipesight_news_consumer'


async def main() -> None:
    admin = AIOKafkaAdminClient(bootstrap_servers=BOOTSTRAP)
    await admin.start()
    consumer = AIOKafkaConsumer(bootstrap_servers=BOOTSTRAP)
    await consumer.start()
    try:
        offsets = await admin.list_consumer_group_offsets(GROUP)
        committed = {tp: meta.offset for tp, meta in offsets.items() if tp.topic == TOPIC}
        end = await consumer.end_offsets(list(committed.keys()))
        total_lag = 0
        print(f'topic={TOPIC} group={GROUP} 分区数={len(committed)}')
        for tp in sorted(committed.keys(), key=lambda x: x.partition):
            end_offset = end.get(tp, committed[tp])
            lag = end_offset - committed[tp]
            total_lag += lag
            print(f'  partition {tp.partition}: end={end_offset} committed={committed[tp]} lag={lag}')
        print(f'合计积压: {total_lag}')
    finally:
        await consumer.stop()
        await admin.close()


asyncio.run(main())
