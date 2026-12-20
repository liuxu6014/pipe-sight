"""核对网站数据源与已知来源清单：打印可映射 host、重复 host 与未映射来源。

只读诊断脚本，不修改数据。域名 → 中文来源名来自 data/sources/site_names.json。
"""

import asyncio
import json
import os
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

os.environ['APP_ENV'] = 'dockerpg'

from config.database import AsyncSessionLocal  # noqa: E402
from sqlalchemy import text  # noqa: E402

_SITE_NAMES = Path(__file__).resolve().parents[2] / 'data' / 'sources' / 'site_names.json'
names = json.loads(_SITE_NAMES.read_text(encoding='utf-8'))['names']
def norm(h):
    h = (h or '').lower().strip()
    return h[4:] if h.startswith('www.') else h
lookup = {norm(k): v for k, v in names.items()}

async def main():
    async with AsyncSessionLocal() as s:
        r = await s.execute(text("""
            select ds.id, ds.name, ds.url,
                   (select count(*) from news_articles na where na.source_id = ds.id) as cnt
            from data_sources ds
            where ds.deleted_at is null and ds.type='website' order by ds.id
        """))
        rows = r.fetchall()
        by_host = defaultdict(list)
        unmatched = []
        for dsid, name, url, cnt in rows:
            host = norm(urlparse(name).netloc if '://' in name else urlparse(url or '').netloc or name)
            if host in lookup:
                by_host[host].append((dsid, name, int(cnt)))
            else:
                unmatched.append((dsid, name, int(cnt), url))
        print(f'总来源 {len(rows)}；可映射 host {len(by_host)}（行 {sum(len(v) for v in by_host.values())}）；未映射 {len(unmatched)}')
        dups = {h: v for h, v in by_host.items() if len(v) > 1}
        print(f'重复 host {len(dups)}：')
        for h, v in dups.items():
            print('  ', h, '->', lookup[h], v)
        print('未映射明细：')
        for dsid, name, cnt, url in unmatched:
            print(f'  id={dsid} name={name!r} url={url!r} 文章={cnt}')
asyncio.run(main())
