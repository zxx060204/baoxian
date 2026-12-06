"""浏览器渲染兜底：把「纯 HTTP 拿不到」的站点补上可抓取能力。

集团官网里有一半是前端渲染（Nuxt/Vue/Vite）或前置了 JS 挑战型 WAF（瑞数一类）：
纯 httpx 请求要么只拿到一个空的挂载点，要么直接被 412/403 挡回。这类站点并不是
没有产品目录，而是目录必须由浏览器执行脚本、拿 cookie、再发 XHR 才出现。

本模块只做一件事：给定 URL，返回渲染后的 HTML（以及可选的 XHR 响应体）。
它不解析业务结构，解析仍由各公司适配器负责——保持「适配器只关心自己站点」的分层。

依赖（可选，缺了不影响纯 HTTP 站点）：

    pip install playwright
    python -m playwright install chromium

未安装时所有调用抛 BrowserUnavailable，消息里带修复命令，适配器据此写 pageFailures。
"""

import asyncio
import logging
import re
from urllib.parse import urlsplit

DEFAULT_USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36')

# 隐藏自动化特征：瑞数这类 WAF 会读 navigator.webdriver 决定是否下发 cookie。
STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh', 'en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3]});
window.chrome = window.chrome || {runtime: {}};
"""

_MOUNT_POINT = re.compile(r'<div[^>]+id=["\'](?:app|root|__nuxt|__next)["\']', re.I)
_SCRIPT_STYLE = re.compile(r'<script.*?</script>|<style.*?</style>', re.S | re.I)
_TAGS = re.compile(r'<[^>]+>')


class BrowserUnavailable(RuntimeError):
    """浏览器能力不可用（未安装 / 内核缺失 / 启动失败）。"""


class BrowserRenderError(RuntimeError):
    """浏览器可用，但这一页没渲染成功。"""


def visible_text_length(html):
    if not html:
        return 0
    body = _TAGS.sub(' ', _SCRIPT_STYLE.sub(' ', html))
    return len(re.sub(r'\s+', '', body))


def looks_like_shell(html):
    """判断拿到的 HTML 是不是「空壳」：只有挂载点、没有可见正文。

    前端渲染站点在纯 HTTP 下就是这个形态——用 mounts 标记 + 极短正文双条件判断，
    避免把正文本来就短的正常页面误判成空壳。
    """
    if not html:
        return True
    if not _MOUNT_POINT.search(html):
        return False
    return visible_text_length(html) < 300


def _playwright_hint(error):
    message = str(error)
    lowered = message.lower()
    if 'executable' in lowered and ('doesn' in lowered or 'not exist' in lowered):
        return 'Chromium 内核未安装，执行：python -m playwright install chromium'
    if 'host system is missing dependencies' in lowered:
        return f'Chromium 缺少系统依赖：{message}'
    return f'浏览器启动失败：{message}'


async def _launch_playwright(renderer):
    try:
        from playwright.async_api import async_playwright
    except ImportError as error:  # pragma: no cover - 取决于部署环境
        raise BrowserUnavailable(
            '未安装 playwright，浏览器渲染不可用；安装：pip install playwright && '
            'python -m playwright install chromium') from error
    playwright = await async_playwright().start()
    try:
        browser = await renderer._start_browser(playwright)
    except Exception as error:  # pragma: no cover - 取决于部署环境
        try:
            await playwright.stop()
        except Exception:
            pass
        raise BrowserUnavailable(_playwright_hint(error)) from error
    return playwright, browser


class BrowserRenderer:
    """按主机复用浏览器上下文（cookie 才能沉淀下来），并限并发。"""

    def __init__(self, *, headless=True, timeout_ms=45000, max_concurrency=2,
                 channel=None, executable_path=None, user_agent=DEFAULT_USER_AGENT,
                 launch=None):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.channel = channel
        self.executable_path = executable_path
        self.user_agent = user_agent
        self._launch = launch or _launch_playwright
        self._engine = None
        self._browser = None
        self._loop = None
        self._contexts = {}
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self.logger = logging.getLogger(__name__)

    async def _start_browser(self, playwright):
        options = {'headless': self.headless,
                   'args': ['--disable-blink-features=AutomationControlled',
                            '--disable-dev-shm-usage',
                            '--no-sandbox']}
        if self.channel:
            options['channel'] = self.channel
        if self.executable_path:
            options['executable_path'] = self.executable_path
        return await playwright.chromium.launch(**options)

    async def _ensure_browser(self):
        loop = asyncio.get_running_loop()
        if self._browser is not None and self._loop is loop:
            return self._browser
        async with self._lock:
            if self._browser is not None and self._loop is loop:
                return self._browser
            if self._engine is not None:
                # 事件循环换了（多见于测试或多进程重启）：旧实例绑在旧 loop 上，只能丢弃。
                try:
                    await self._engine.stop()
                except Exception:
                    pass
                self._engine = self._browser = None
                self._contexts = {}
            engine, browser = await self._launch(self)
            self._engine, self._browser, self._loop = engine, browser, loop
            return browser

    async def _context(self, host):
        context = self._contexts.get(host)
        if context is not None:
            return context
        context = await self._browser.new_context(
            user_agent=self.user_agent,
            locale='zh-CN',
            timezone_id='Asia/Shanghai',
            viewport={'width': 1440, 'height': 900},
            ignore_https_errors=True,
            extra_http_headers={'accept-language': 'zh-CN,zh;q=0.9'},
        )
        try:
            await context.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass
        self._contexts[host] = context
        return context

    async def render(self, url, *, headers=None, wait_for_selector=None,
                     wait_for_response=None, wait_for_idle_ms=0,
                     scroll_to_bottom=False, capture=None, timeout_ms=None,
                     referer=None):
        """渲染一页，返回 {url, html, contentType, rendered, title, responses}。

        capture：URL 子串列表，命中这些 XHR 时把 JSON/文本响应体一起带回来——
        前端渲染站点的产品目录通常就在这些响应里，比解析渲染后的 DOM 更稳。
        """
        timeout = timeout_ms or self.timeout_ms
        async with self._semaphore:
            await self._ensure_browser()
            context = await self._context(urlsplit(url).netloc.lower())
            page = await context.new_page()
            page.set_default_timeout(timeout)
            collected = []
            try:
                await page.set_extra_http_headers(
                    {**(headers or {}), 'user-agent': (headers or {}).get('user-agent', self.user_agent),
                     **({'referer': referer} if referer else {})})
                if capture:
                    async def on_response(response):
                        if not any(pattern in response.url for pattern in capture):
                            return
                        try:
                            content_type = (response.headers or {}).get('content-type', '').lower()
                            if 'json' in content_type:
                                collected.append({'url': response.url, 'status': response.status,
                                                  'json': await response.json()})
                            elif 'html' in content_type or 'text' in content_type:
                                collected.append({'url': response.url, 'status': response.status,
                                                  'text': (await response.text())[:200000]})
                        except Exception:
                            pass
                    page.on('response', on_response)
                response = await page.goto(url, wait_until='domcontentloaded', timeout=timeout)
                if response is not None and response.status >= 400:
                    raise BrowserRenderError(f'HTTP {response.status}')
                try:
                    await page.wait_for_load_state('load', timeout=min(timeout, 15000))
                except Exception:
                    pass
                if wait_for_response:
                    try:
                        await page.wait_for_response(
                            lambda item: wait_for_response in item.url, timeout=timeout)
                    except Exception:
                        pass
                if wait_for_selector:
                    try:
                        await page.wait_for_selector(wait_for_selector, timeout=timeout)
                    except Exception:
                        pass
                if scroll_to_bottom:
                    await self._scroll(page)
                if wait_for_idle_ms:
                    await page.wait_for_timeout(wait_for_idle_ms)
                html = await page.content()
                try:
                    title = await page.title()
                except Exception:
                    title = ''
                return {'url': page.url, 'html': html,
                        'contentType': 'text/html; rendered=true',
                        'rendered': True, 'title': title, 'responses': collected}
            except BrowserRenderError:
                raise
            except Exception as error:
                raise BrowserRenderError(f'渲染失败：{type(error).__name__}: {error}') from error
            finally:
                try:
                    await page.close()
                except Exception:
                    pass

    async def _scroll(self, page, steps=6):
        for _ in range(steps):
            try:
                await page.evaluate(
                    'window.scrollTo(0, document.body ? document.body.scrollHeight : 0)')
                await page.wait_for_timeout(400)
            except Exception:
                return

    async def close(self):
        for context in list(self._contexts.values()):
            try:
                await context.close()
            except Exception:
                pass
        self._contexts = {}
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._engine is not None:
            try:
                await self._engine.stop()
            except Exception:
                pass
        self._browser = self._engine = None

    @staticmethod
    async def probe():
        """返回浏览器能力是否可用及原因，供启动自检/运维脚本使用。"""
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return {'available': False,
                    'reason': '未安装 playwright：pip install playwright && '
                              'python -m playwright install chromium'}
        playwright = None
        try:
            playwright = await async_playwright().start()
            # executable_path / name 在 playwright 里是属性而不是方法。
            path = playwright.chromium.executable_path
            name = getattr(playwright.chromium, 'name', '')
            return {'available': True, 'executable': path, 'name': name}
        except Exception as error:
            return {'available': False, 'reason': _playwright_hint(error)}
        finally:
            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    pass
