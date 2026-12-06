import ssl
import unittest
from unittest import mock

import httpx

from baoxian_api.company_gateway import CompanyHttpGateway
from baoxian_api.tls_compat import (
    PROFILES,
    TlsRescueClient,
    legacy_cipher_context,
    legacy_renegotiation_context,
    looks_like_tls_failure,
)

SETTINGS = {'retryAttempts': 1, 'domainIntervalMs': 0, 'requestTimeoutMs': 3000}


def tls_connect_error(message='[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled'):
    error = httpx.ConnectError(message, request=httpx.Request('GET', 'https://www.abchinalife.com/'))
    error.__cause__ = ssl.SSLError(1, 'unsafe legacy renegotiation disabled')
    return error


class FakeClient:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def response():
    return httpx.Response(200, text='官网', headers={'content-type': 'text/html'},
                          request=httpx.Request('GET', 'https://www.abchinalife.com/'))


class TlsFailureDetectionTests(unittest.TestCase):
    def test_ssl_cause_and_ssl_message_count_as_tls_failures(self):
        self.assertTrue(looks_like_tls_failure(tls_connect_error()))
        bare = httpx.ConnectError('[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] handshake failure',
                                  request=httpx.Request('GET', 'https://life.sinosig.com/'))
        self.assertTrue(looks_like_tls_failure(bare))

    def test_dns_and_timeout_are_not_tls_failures(self):
        dns = httpx.ConnectError('[Errno 11001] getaddrinfo failed',
                                 request=httpx.Request('GET', 'https://www.bocommsig.com/'))
        self.assertFalse(looks_like_tls_failure(dns))
        self.assertFalse(looks_like_tls_failure(httpx.ReadTimeout('timeout')))

    def test_contexts_keep_certificate_verification(self):
        for build in (legacy_renegotiation_context, legacy_cipher_context):
            context = build()
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
        self.assertEqual(legacy_cipher_context().maximum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual([name for name, _ in PROFILES], ['legacy-renegotiation', 'legacy-ciphers'])


class TlsRescueClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_tls_failure_retries_with_next_profile_and_sticks_to_host(self):
        primary = FakeClient(tls_connect_error())
        legacy = FakeClient(tls_connect_error())
        ciphers = FakeClient(response())
        rescue = {'legacy-renegotiation': legacy, 'legacy-ciphers': ciphers}
        client = TlsRescueClient(primary, client_factory=lambda profile: rescue[profile[0]])
        first = await client.request('GET', 'https://life.sinosig.com/product')
        second = await client.request('GET', 'https://life.sinosig.com/other')
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(len(primary.calls), 1)
        self.assertEqual(len(legacy.calls), 1)
        self.assertEqual(len(ciphers.calls), 2)
        self.assertEqual(client.profile_for('life.sinosig.com'), 1)

    async def test_non_tls_errors_are_not_retried(self):
        dns = httpx.ConnectError('[Errno 11001] getaddrinfo failed',
                                 request=httpx.Request('GET', 'https://example.test/'))
        primary = FakeClient(dns)
        client = TlsRescueClient(primary, client_factory=lambda profile: FakeClient(response()))
        with self.assertRaises(httpx.ConnectError):
            await client.request('GET', 'https://example.test/')
        self.assertIsNone(client.profile_for('example.test'))

    async def test_exhausted_profiles_raise_last_tls_error(self):
        primary = FakeClient(tls_connect_error())
        client = TlsRescueClient(primary, client_factory=lambda profile: FakeClient(tls_connect_error()))
        with self.assertRaises(httpx.ConnectError):
            await client.request('GET', 'https://www.abchinalife.com/')
        self.assertIsNone(client.profile_for('www.abchinalife.com'))


class GatewayTlsRescueTests(unittest.IsolatedAsyncioTestCase):
    async def test_gateway_recovers_page_from_legacy_tls_site(self):
        async def wait(host, interval):
            pass

        primary = FakeClient(tls_connect_error())
        fallback = FakeClient(response())
        with mock.patch('baoxian_api.tls_compat.rescue_client', return_value=fallback):
            gateway = CompanyHttpGateway(primary, lambda: SETTINGS, wait)
            page = await gateway.fetch_page('https://www.abchinalife.com/')
        self.assertEqual(page['html'], '官网')
        self.assertEqual(len(fallback.calls), 1)
