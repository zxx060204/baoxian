import unittest

from baoxian_api.document_ingestion import DocumentIngestionService


class MemoryStorage:
    def __init__(self):
        self.objects = {}

    async def put(self, key, body, content_type):
        self.objects[key] = {'body': body, 'contentType': content_type}


class InlineDocumentIngestionTests(unittest.IsolatedAsyncioTestCase):
    """人保财险只提供 HTML 正文，没有可 GET 的原件地址；入库要能直接吃内联正文。"""

    def build_service(self, storage):
        calls = []

        async def download(url, **kwargs):
            calls.append(url)
            raise AssertionError('内联正文不应触发下载')

        service = DocumentIngestionService('mysql://unused', 'mysql://unused', storage, download)
        service._find_document = lambda digest, kind, product_id: None
        service._insert_document = lambda digest, key, downloaded, candidate, product_id: {
            'id': 1, 'source_url': candidate.get('officialProductUrl')}
        service._snapshot = lambda *args, **kwargs: 2
        service._link_existing = lambda *args, **kwargs: None
        return service, calls

    async def test_inline_body_is_stored_as_html_without_download(self):
        storage = MemoryStorage()
        service, calls = self.build_service(storage)
        candidate = {
            'productIds': [5],
            'type': 'clause',
            'title': '示例条款',
            'downloadUrl': 'https://property.picc.com.cn/ecenter/synthetical/lifeInsurance/info?clauseCode=1&type=01',
            'sourcePageUrl': 'https://property.picc.com.cn/gkxx/zxxx/dqjkx/',
            'snapshotHtml': '<pre>{}</pre>',
            'filename': '示例条款-条款.html',
            'inlineBody': '<html>条款正文</html>',
            'inlineContentType': 'text/html; charset=utf-8',
        }

        result = await service.ingest_candidate(3, candidate, product_id=5, task_id=9)

        self.assertEqual(result['status'], 'stored')
        self.assertEqual(calls, [])
        keys = list(storage.objects)
        self.assertEqual(len(keys), 2)
        document_key = next(key for key in keys if key.startswith('documents/'))
        self.assertTrue(document_key.endswith('.html'))
        self.assertEqual(storage.objects[document_key]['body'], '<html>条款正文</html>'.encode('utf-8'))
        self.assertEqual(storage.objects[document_key]['contentType'], 'text/html; charset=utf-8')

    async def test_pdf_candidates_keep_pdf_storage_key(self):
        storage = MemoryStorage()

        async def download(url, **kwargs):
            return {'ok': True, 'body': b'%PDF-example', 'contentType': 'application/pdf'}

        service = DocumentIngestionService('mysql://unused', 'mysql://unused', storage, download)
        service._find_document = lambda digest, kind, product_id: None
        service._insert_document = lambda digest, key, downloaded, candidate, product_id: {'id': 1, 'source_url': None}
        service._snapshot = lambda *args, **kwargs: 2
        service._link_existing = lambda *args, **kwargs: None
        candidate = {
            'productIds': [5], 'type': 'clause', 'title': '示例条款',
            'downloadUrl': 'https://example.test/a.pdf',
            'sourcePageUrl': 'https://example.test/list',
            'snapshotHtml': '<html></html>',
        }

        await service.ingest_candidate(3, candidate, product_id=5, task_id=9)

        document_key = next(key for key in storage.objects if key.startswith('documents/'))
        self.assertTrue(document_key.endswith('.pdf'))


if __name__ == '__main__':
    unittest.main()
