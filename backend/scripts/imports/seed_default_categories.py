"""幂等补齐「其他」兜底类别。

采集放宽过滤后（见 ``content_processing.py``），所有未命中特定类别的内容会落到
「其他」类别，且不再排除任何文章。该类别是业务数据、按环境各自维护，本脚本
幂等地在目标库补齐：

- 已存在同名类别则跳过，不重复插入；
- 内容处理模型已配置时，写入 ``is_enabled=true`` 并绑定该模型；
- 未配置内容处理模型时，写入 ``is_enabled=false``（满足启用类别的模型约束），
  配置好模型后再在管理端启用。

用法（需指定目标环境，与其它脚本一致）：

    .venv/Scripts/python.exe scripts/imports/seed_default_categories.py --dry-run
    .venv/Scripts/python.exe scripts/imports/seed_default_categories.py --apply
"""

from __future__ import annotations

import argparse

import psycopg2

DEFAULT_CATEGORY_NAME = '其他'
DEFAULT_CATEGORY_PROMPT = '不属于上述任何类别的其他内容，作为兜底类别收纳所有未命中特定类别的文章。'
PROCESSING_MODEL_KEY = 'pipeline.processing.modelId'


def connect() -> psycopg2.extensions.connection:
    from config.env import DataBaseConfig as config  # noqa: PLC0415

    if config.db_type != 'postgresql':
        raise ValueError('仅支持 PostgreSQL')
    return psycopg2.connect(
        host=config.db_host,
        port=config.db_port,
        user=config.db_username,
        password=config.db_password,
        dbname=config.db_database,
        connect_timeout=8,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='写入；缺省为 dry-run')
    parser.add_argument('--dry-run', action='store_true', help='仅预览，不写入（默认）')
    args = parser.parse_args()

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                'SELECT id, name, model_id, is_enabled, sort_order '
                'FROM public.categories WHERE name = %s',
                (DEFAULT_CATEGORY_NAME,),
            )
            existing = cur.fetchone()
            if existing:
                print('已存在「其他」类别：id=%s model_id=%s enabled=%s sort=%s' % (existing[0], existing[2], existing[3], existing[4]))
                print('无需写入')
                return

            cur.execute(
                'SELECT value FROM public.sys_config WHERE key = %s', (PROCESSING_MODEL_KEY,)
            )
            model_row = cur.fetchone()
            raw = model_row[0] if model_row else None
            model_id = int(raw) if raw not in (None, '') else None
            cur.execute('SELECT COALESCE(max(sort_order), 0) FROM public.categories')
            next_sort = cur.fetchone()[0] + 1

            enabled = model_id is not None
            print('未找到「其他」类别，计划写入：')
            print('  name=%s' % DEFAULT_CATEGORY_NAME)
            print('  model_id=%s（内容处理模型 %s）' % (model_id, PROCESSING_MODEL_KEY))
            print('  applies_to=all, is_enabled=%s, sort_order=%s' % (enabled, next_sort))
            if not enabled:
                print('  提示：未配置内容处理模型，先按 is_enabled=false 写入；配置模型后再启用。')

            if not args.apply:
                print('[dry-run] 未写入；加 --apply 执行')
                return

            cur.execute(
                """
                INSERT INTO public.categories (name, prompt, model_id, applies_to, is_enabled, sort_order)
                VALUES (%s, %s, %s, 'all', %s, %s)
                ON CONFLICT (name) DO NOTHING
                """,
                (DEFAULT_CATEGORY_NAME, DEFAULT_CATEGORY_PROMPT, model_id, enabled, next_sort),
            )
            conn.commit()
            print('已写入「其他」类别')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
