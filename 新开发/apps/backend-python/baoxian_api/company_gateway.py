import asyncio
from urllib.parse import urlsplit

from .browser_renderer import DEFAULT_USER_AGENT, looks_like_shell
from .downloader import PDF_MAX_BYTES, download_official_material
from .material_archive import single_pdf_member
from .tls_compat import TlsRescueClient

# 这些状态码基本只有一个含义：源站认出了机器人。重试多少遍都一样，只能换渲染。
RENDERABLE_STATUS = {401, 403, 406, 412, 418, 429}


class CompanyHttpError(RuntimeError):
    def __init__(self, status):
        super().__init__(f'官网页面读取失败 HTTP {status}')
        self.status = status


def render_mode(request):
    """读取调用的渲染要求：always / never / auto（默认）。

    适配器可以显式要求渲染（SPA 站点没必要先浪费一次纯 HTTP 请求），
    也可以显式关掉（已知返回 PDF/JSON，渲染毫无意义）。
    """
    value = (request or {}).get('render', 'auto')
    if value is True or value == 'always':
        return 'always'
    if value is False or value == 'never':
        return 'never'
    return 'auto'


# 适配器里写 renderOptions 用的是和契约其他字段一致的驼峰，这里统一折成渲染器的参数名。
RENDER_OPTION_NAMES = {
    'waitForSelector': 'wait_for_selector',
    'waitForResponse': 'wait_for_response',
    'waitForIdleMs': 'wait_for_idle_ms',
    'scrollToBottom': 'scroll_to_bottom',
    'capture': 'capture',
    'clicks': 'clicks',
    'referer': 'referer',
}
KNOWN_RENDER_OPTIONS = set(RENDER_OPTION_NAMES.values())


def _render_options(options):
    mapped = {RENDER_OPTION_NAMES.get(key, key): value for key, value in options.items()}
    unknown = set(mapped) - KNOWN_RENDER_OPTIONS
    if unknown:
        raise ValueError(f'未知的渲染参数：{"、".join(sorted(unknown))}')
    return mapped


class CompanyHttpGateway:
    def __init__(self, client, settings, wait_for_domain, renderer=None):
        # 部分保司官网的 TLS 握手需要放宽（见 tls_compat），包一层不影响纯 HTTP 行为。
        self.client = TlsRescueClient(client)
        self.settings = settings
        self.wait_for_domain = wait_for_domain
        self.renderer = renderer

    async def fetch_pdf(self, url):
        settings = await asyncio.to_thread(self.settings)
        await self.wait_for_domain(urlsplit(url).netloc, settings['domainIntervalMs'])
        result = await download_official_material(url, client=self.client, timeout_ms=settings['requestTimeoutMs'])
        if result.get('format') != 'zip':
            return result
        member = await asyncio.to_thread(single_pdf_member, result['body'], PDF_MAX_BYTES)
        if member is None:
            return {'ok': False, 'reason': 'archive_pdf_unconfirmed', 'message': '压缩包未能确认唯一的条款 PDF'}
        return {**result, 'format': 'pdf', 'body': member.body, 'contentType': 'application/pdf'}

    async def fetch_page(self, url, request=None):
        settings = await asyncio.to_thread(self.settings)
        mode = render_mode(request)
        if mode == 'always' and self.renderer is not None:
            return await self._render(url, request, settings)
        try:
            page = await self._fetch_http(url, request, settings)
            http_error = None
        except Exception as error:
            page, http_error = None, error
        if mode == 'auto' and self.renderer is not None:
            blocked = getattr(http_error, 'status', None) in RENDERABLE_STATUS
            shell = (http_error is None and 'html' in page.get('contentType', '')
                     and looks_like_shell(page.get('html')))
            if blocked or shell:
                try:
                    return await self._render(url, request, settings)
                except Exception as render_error:
                    # 渲染也救不回来：纯 HTTP 已经报错就保留原报错，让失败信息仍然指向
                    # 「网站怎么挡的」，而不是被浏览器错误盖掉。
                    if http_error is not None:
                        raise http_error from render_error
                    page['renderFailure'] = f'{type(render_error).__name__}: {render_error}'
        if http_error is not None:
            raise http_error
        return page

    async def _fetch_http(self, url, request, settings):
        attempts = max(1, settings['retryAttempts'])
        for attempt in range(attempts):
            try:
                async with asyncio.timeout(settings['requestTimeoutMs'] / 1000):
                    await self.wait_for_domain(urlsplit(url).netloc, settings['domainIntervalMs'])
                    headers = {'user-agent': DEFAULT_USER_AGENT}
                    if request:
                        headers.update(request.get('headers', {}))
                    response = await self.client.request(
                        request.get('method', 'GET') if request else 'GET', url,
                        content=request.get('body') if request else None, headers=headers,
                        follow_redirects=request.get('followRedirects', True) if request else True,
                    )
                if not response.is_success:
                    raise CompanyHttpError(response.status_code)
                return {'url': str(response.url) or url, 'html': response.text,
                        'contentType': response.headers.get('content-type', ''), 'rendered': False}
            except CompanyHttpError as error:
                if error.status < 500 or attempt == attempts - 1:
                    raise
                await asyncio.sleep(min(0.5 * (attempt + 1), 5))
            except Exception:
                if attempt == attempts - 1:
                    raise
                # 源站 5xx/超时往往是瞬时的：退避后重试，避免一次抖动丢掉整页目录。
                await asyncio.sleep(min(0.5 * (attempt + 1), 5))

    async def _render(self, url, request, settings):
        request = request or {}
        options = dict(request.get('renderOptions') or {})
        timeout_ms = options.pop('timeoutMs', None) or max(settings['requestTimeoutMs'], 30000)
        await self.wait_for_domain(urlsplit(url).netloc, settings['domainIntervalMs'])
        headers = {'user-agent': DEFAULT_USER_AGENT}
        headers.update(request.get('headers') or {})
        page = await self.renderer.render(url, headers=headers, timeout_ms=timeout_ms,
                                          **_render_options(options))
        page.setdefault('title', '')
        return page
