import unittest

import httpx

from baoxian_api.browser_renderer import BrowserRenderer, BrowserUnavailable, looks_like_shell
from baoxian_api.company_gateway import CompanyHttpError, CompanyHttpGateway, render_mode
from baoxian_api.worker_runtime import build_renderer

SHELL_HTML = ('<!DOCTYPE html><html><head><script src="/assets/app.js"></script></head>'
              '<body><div id="app"></div></body></html>')
RENDERED_HTML = ('<html><body><div id="app"><table>'
                 + '<tr><td>某终身寿险</td><td>条款</td></tr>' * 80
                 + '</table></div></body></html>')
SETTINGS = {'retryAttempts': 2, 'domainIntervalMs': 0, 'requestTimeoutMs': 3000}


class StubRenderer:
    def __init__(self, result=None, error=None):
        self.calls, self.result, self.error = [], result, error

    async def render(self, url, **kwargs):
        self.calls.append({'url': url, **kwargs})
        if self.error is not None:
            raise self.error
        return dict(self.result, url=self.result.get('url', url))

    async def close(self):
        pass


def rendered_page(html=RENDERED_HTML):
    return {'url': 'https://example.test/list', 'html': html,
            'contentType': 'text/html; rendered=true', 'rendered': True,
            'title': '产品目录', 'responses': []}


class ShellDetectionTests(unittest.TestCase):
    def test_frontend_shell_is_detected(self):
        self.assertTrue(looks_like_shell(SHELL_HTML))
        self.assertTrue(looks_like_shell(''))

    def test_real_content_is_not_a_shell(self):
        self.assertFalse(looks_like_shell(RENDERED_HTML))
        # 正文很短但没有前端挂载点的页面，属于「小而完整」，不能误判成空壳。
        self.assertFalse(looks_like_shell('<html><body><p>暂无产品</p></body></html>'))

    def test_render_mode_defaults_to_auto(self):
        self.assertEqual(render_mode(None), 'auto')
        self.assertEqual(render_mode({'render': True}), 'always')
        self.assertEqual(render_mode({'render': False}), 'never')
        self.assertEqual(render_mode({'renderOptions': {'timeoutMs': 1}}), 'auto')


class GatewayRenderFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def build(self, handler, renderer):
        async def wait(host, interval):
            pass
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(client.aclose)
        return CompanyHttpGateway(client, lambda: SETTINGS, wait, renderer)

    async def test_blocked_page_falls_back_to_browser(self):
        calls = []
        async def handler(request):
            calls.append(request.url)
            return httpx.Response(412, text='<html>412</html>')
        stub = StubRenderer(rendered_page())
        gateway = await self.build(handler, stub)
        page = await gateway.fetch_page('https://example.test/list')
        self.assertTrue(page['rendered'])
        self.assertEqual(page['html'], RENDERED_HTML)
        self.assertEqual(len(calls), 1, '412 不该重试，应直接换渲染')
        self.assertEqual(stub.calls[0]['url'], 'https://example.test/list')

    async def test_spa_shell_is_upgraded_by_browser(self):
        async def handler(request):
            return httpx.Response(200, text=SHELL_HTML,
                                  headers={'content-type': 'text/html; charset=utf-8'})
        stub = StubRenderer(rendered_page())
        gateway = await self.build(handler, stub)
        page = await gateway.fetch_page('https://example.test/list')
        self.assertTrue(page['rendered'])
        self.assertEqual(len(stub.calls), 1)

    async def test_render_disabled_keeps_http_behaviour(self):
        async def handler(request):
            return httpx.Response(412, text='blocked')
        stub = StubRenderer(rendered_page())
        gateway = await self.build(handler, stub)
        with self.assertRaises(CompanyHttpError):
            await gateway.fetch_page('https://example.test/list', {'render': False})
        self.assertEqual(stub.calls, [])

    async def test_render_always_skips_http(self):
        calls = []
        async def handler(request):
            calls.append(request.url)
            return httpx.Response(200, text=SHELL_HTML)
        stub = StubRenderer(rendered_page())
        gateway = await self.build(handler, stub)
        page = await gateway.fetch_page('https://example.test/spa',
                                        {'render': 'always',
                                         'renderOptions': {'waitForSelector': '#list'}})
        self.assertEqual(calls, [])
        self.assertTrue(page['rendered'])
        self.assertEqual(stub.calls[0]['wait_for_selector'], '#list')

    async def test_render_failure_reports_the_site_problem(self):
        async def handler(request):
            return httpx.Response(412, text='blocked')
        stub = StubRenderer(error=RuntimeError('Chromium 内核未安装'))
        gateway = await self.build(handler, stub)
        with self.assertRaisesRegex(CompanyHttpError, 'HTTP 412'):
            await gateway.fetch_page('https://example.test/list')

    async def test_shell_stays_usable_when_render_fails(self):
        async def handler(request):
            return httpx.Response(200, text=SHELL_HTML,
                                  headers={'content-type': 'text/html; charset=utf-8'})
        stub = StubRenderer(error=RuntimeError('boom'))
        gateway = await self.build(handler, stub)
        page = await gateway.fetch_page('https://example.test/list')
        self.assertFalse(page['rendered'])
        self.assertEqual(page['html'], SHELL_HTML)
        self.assertIn('boom', page['renderFailure'])

    async def test_plain_pages_are_not_rendered(self):
        async def handler(request):
            return httpx.Response(200, text='<html><body><p>产品目录</p></body></html>',
                                  headers={'content-type': 'text/html; charset=utf-8'})
        stub = StubRenderer(rendered_page())
        gateway = await self.build(handler, stub)
        page = await gateway.fetch_page('https://example.test/list')
        self.assertFalse(page['rendered'])
        self.assertEqual(stub.calls, [])


class RendererConfigTests(unittest.TestCase):
    def test_renderer_can_be_switched_off(self):
        self.assertIsNone(build_renderer({'BROWSER_RENDER': 'false'}))

    def test_renderer_reads_environment(self):
        renderer = build_renderer({'BROWSER_TIMEOUT_MS': '20000',
                                   'BROWSER_MAX_CONCURRENCY': '1',
                                   'BROWSER_HEADLESS': 'false'})
        self.assertIsInstance(renderer, BrowserRenderer)
        self.assertEqual(renderer.timeout_ms, 20000)
        self.assertFalse(renderer.headless)


class RealBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_renders_local_html(self):
        renderer = BrowserRenderer(timeout_ms=20000, max_concurrency=1)
        self.addAsyncCleanup(renderer.close)
        try:
            page = await renderer.render(
                'data:text/html;charset=utf-8,<h1 id="t">product-clause</h1>',
                wait_for_selector='#t')
        except BrowserUnavailable as error:
            self.skipTest(f'当前环境没有浏览器内核：{error}')
        self.assertTrue(page['rendered'])
        self.assertIn('product-clause', page['html'])
        self.assertNotIn('<div id="app"></div>', page['html'])
