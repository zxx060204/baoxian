"""老站点 TLS 握手兼容层。

有一小撮保司官网的 HTTPS 配置停留在十几年前，Python 3.12 + OpenSSL 3 的默认策略
直接握手失败，连「403」都拿不到：

- 农银人寿（www.abchinalife.com）没有实现 RFC 5746，缺少 secure renegotiation
  扩展，Python 侧报 ``UNSAFE_LEGACY_RENEGOTIATION_DISABLED``；
- 阳光人寿（life.sinosig.com）只协商低强度套件，OpenSSL 默认安全等级 2 下
  报 ``SSLV3_ALERT_HANDSHAKE_FAILURE``。

两档 profile 都**保留证书校验**，只把上面两点放开；命中之后按域名记住档位，
同域名后续请求直接走那档，不必每次都先失败一次。
"""

import ssl
from urllib.parse import urlsplit

import httpx

USER_AGENT = 'Mozilla/5.0 (compatible; baoxian-doc-crawler/0.1)'
RESCUE_TIMEOUT = httpx.Timeout(30.0, connect=15.0)

# 缺失的常量在老版本 OpenSSL 上没有，退回到标准值 0x4。
LEGACY_RENEGOTIATION = getattr(ssl, 'OP_LEGACY_SERVER_CONNECT', 0x4)


def legacy_renegotiation_context():
    context = ssl.create_default_context()
    context.options |= LEGACY_RENEGOTIATION
    return context


def legacy_cipher_context():
    context = legacy_renegotiation_context()
    context.set_ciphers('DEFAULT@SECLEVEL=1')
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    return context


# 顺序即尝试顺序：先只放开 renegotiation，不行再降套件强度。
PROFILES = (
    ('legacy-renegotiation', legacy_renegotiation_context),
    ('legacy-ciphers', legacy_cipher_context),
)

TLS_MARKERS = (
    'SSL',
    'TLS',
    'CERTIFICATE_VERIFY_FAILED',
    'handshake',
    'renegotiation',
)


def looks_like_tls_failure(error):
    """判断异常是不是「TLS 握手/证书」层面的问题，而不是 DNS、超时或源站拒绝。"""
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ssl.SSLError):
            return True
        if isinstance(current, ssl.CertificateError):
            return True
        current = current.__cause__ or current.__context__
    if not isinstance(error, httpx.ConnectError):
        return False
    # httpx 有时把底层错误折叠成字符串，只能靠关键字兜底。
    text = str(error)
    return any(marker in text for marker in TLS_MARKERS)


_CLIENTS = {}


def rescue_client(profile):
    """按 profile 取共享客户端，避免每次重试都新建连接池。"""
    client = _CLIENTS.get(profile[0])
    if client is None:
        client = httpx.AsyncClient(verify=profile[1](), timeout=RESCUE_TIMEOUT,
                                   follow_redirects=True)
        _CLIENTS[profile[0]] = client
    return client


def rescue_clients():
    return [rescue_client(profile) for profile in PROFILES]


async def close_rescue_clients():
    clients = list(_CLIENTS.values())
    _CLIENTS.clear()
    for client in clients:
        await client.aclose()


class TlsRescueClient:
    """把网关的 httpx 客户端包一层：TLS 握手失败时换档重试，并记住能通的档位。

    只在异常确实是 TLS 问题时介入，DNS/超时/5xx 一律原样抛出，不改原有语义。
    """

    def __init__(self, client, profiles=PROFILES, client_factory=None):
        self._client = client
        self._profiles = tuple(profiles)
        self._factory = client_factory
        self._sticky = {}

    def profile_for(self, host):
        return self._sticky.get(host)

    async def request(self, method, url, **kwargs):
        host = urlsplit(url).netloc
        sticky = self._sticky.get(host)
        if sticky is None:
            try:
                return await self._client.request(method, url, **kwargs)
            except Exception as error:
                if not looks_like_tls_failure(error):
                    raise
                last_error = error
        else:
            last_error = None
        for index, profile in enumerate(self._profiles):
            if sticky is not None and index < sticky:
                continue
            try:
                response = await self._client_for(profile).request(method, url, **kwargs)
            except Exception as error:
                last_error = error
                if not looks_like_tls_failure(error):
                    raise
                continue
            self._sticky[host] = index
            return response
        if last_error is None:
            raise RuntimeError(f'{host} 的 TLS 兼容档位已用尽')
        raise last_error

    def _client_for(self, profile):
        if self._factory is not None:
            return self._factory(profile)
        return rescue_client(profile)

    def stream(self, method, url, **kwargs):
        # 下载链路用的是流式请求：这里直接交给底层客户端，TLS 失败由 downloader 自己换档重试。
        return self._client.stream(method, url, **kwargs)
