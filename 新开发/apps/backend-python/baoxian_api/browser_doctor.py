"""浏览器渲染通道的自检小工具。

用法：

    python -m baoxian_api.browser_doctor              # 只看能力是否就绪
    python -m baoxian_api.browser_doctor <url> ...     # 顺便渲染这些页面并给出统计

输出是逐行 JSON，方便贴进工单或运维记录。渲染统计里的 `documents` 是「按链接文字
判成条款/费率/说明书/现金价值」的条数——为 0 说明这页渲染出来了但没有可抓的文件。
"""

import asyncio
import json
import sys

from .browser_renderer import BrowserRenderer, visible_text_length
from .rendered_catalog import extract_documents


async def inspect(url):
    renderer = BrowserRenderer(timeout_ms=45000, max_concurrency=1)
    try:
        page = await renderer.render(url, wait_for_idle_ms=2000, scroll_to_bottom=True)
    except Exception as error:
        return {'url': url, 'ok': False, 'error': f'{type(error).__name__}: {error}'}
    finally:
        await renderer.close()
    documents = extract_documents(page['html'], page['url'])
    return {'url': url, 'ok': True, 'final': page['url'], 'title': page.get('title', ''),
            'visibleChars': visible_text_length(page['html']),
            'documents': len(documents),
            'samples': [{'type': item['kind'], 'title': item['title'][:60]} for item in documents[:5]]}


async def main(argv):
    report = {'browser': await BrowserRenderer.probe()}
    print(json.dumps(report, ensure_ascii=False))
    if not report['browser'].get('available'):
        return 1
    for url in argv:
        print(json.dumps(await inspect(url), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main(sys.argv[1:])))
