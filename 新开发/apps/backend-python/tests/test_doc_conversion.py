import struct
import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

import httpx
import olefile
from docx import Document
from pypdf import PdfReader

from baoxian_api import doc_convert
from baoxian_api.doc_convert import (_decode_ansi, _piece_table, convert_to_pdf, sniff_format)
from baoxian_api.document_ingestion import DocumentIngestionService
from baoxian_api.downloader import download_official_material, download_pdf


def make_docx(*paragraphs, table=True):
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    if table:
        grid = document.add_table(rows=1, cols=2)
        grid.cell(0, 0).text = '险种'
        grid.cell(0, 1).text = '费率'
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_piece_table(compressed_offset, length, *, compressed=True):
    """拼一段只含一个 piece 的 CLX，用来验证 piece table 解析。"""
    limits = struct.pack('<II', 0, length)
    raw = compressed_offset | (0x40000000 if compressed else 0)
    descriptor = struct.pack('<HIH', 0, raw, 0)
    return b'\x02' + struct.pack('<I', len(limits) + len(descriptor)) + limits + descriptor


class SniffFormatTests(unittest.TestCase):
    def test_pdf_and_docx_are_recognised_by_signature(self):
        self.assertEqual(sniff_format(b'%PDF-1.7 body'), 'pdf')
        self.assertEqual(sniff_format(make_docx('条款正文')), 'docx')

    def test_plain_zip_is_not_mistaken_for_docx(self):
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('a.pdf', b'%PDF-1.4')
        self.assertEqual(sniff_format(buffer.getvalue()), 'zip')

    def test_rtf_and_word_html_are_recognised(self):
        self.assertEqual(sniff_format(b'{\\rtf1\\ansi hello}'), 'rtf')
        self.assertEqual(sniff_format(b'<html><body>\xe6\x9d\xa1\xe6\xac\xbe</body></html>'), 'html')

    def test_ole_without_word_stream_is_not_treated_as_doc(self):
        body = doc_convert.OLE_SIGNATURE + b'\x00' * 64
        with patch.object(doc_convert, '_ole_streams', return_value={'workbook'}):
            self.assertEqual(sniff_format(body), 'ole')
        with patch.object(doc_convert, '_ole_streams', return_value={'worddocument'}):
            self.assertEqual(sniff_format(body), 'doc')


class PieceTableTests(unittest.TestCase):
    def test_compressed_piece_points_at_half_offset(self):
        clx = make_piece_table(100, 4)
        self.assertEqual(_piece_table(clx), ((0, 4, 100, True),))

    def test_uncompressed_piece_keeps_offset(self):
        clx = make_piece_table(200, 4, compressed=False)
        self.assertEqual(_piece_table(clx), ((0, 4, 200, False),))

    def test_prc_groups_are_skipped_before_the_piece_table(self):
        prc = b'\x01' + struct.pack('<H', 3) + b'abc'
        clx = prc + make_piece_table(10, 2)
        self.assertEqual(_piece_table(clx), ((0, 2, 10, True),))

    def test_ansi_pieces_decode_as_gbk_first(self):
        self.assertEqual(_decode_ansi('条款'.encode('gbk')), '条款')


class ConvertTests(unittest.TestCase):
    def test_docx_is_converted_to_a_readable_pdf(self):
        with patch.object(doc_convert, 'soffice_path', return_value=None):
            result = convert_to_pdf(make_docx('示例终身寿险条款', '第二条 保险责任'), 'docx', title='示例条款')
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['backend'], 'python-text')
        self.assertTrue(result['body'].startswith(b'%PDF-'))
        self.assertGreaterEqual(len(PdfReader(BytesIO(result['body'])).pages), 1)

    def test_empty_docx_reports_a_conversion_failure(self):
        with patch.object(doc_convert, 'soffice_path', return_value=None):
            result = convert_to_pdf(make_docx(table=False), 'docx')
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'convert_failed')
        self.assertIn('未抽出正文', result['message'])

    def test_unknown_format_is_rejected_before_any_conversion(self):
        result = convert_to_pdf(b'PK\x03\x04', 'zip')
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'format')

    def test_pdf_passes_through_untouched(self):
        result = convert_to_pdf(b'%PDF-1.7', 'pdf')
        self.assertEqual(result, {'ok': True, 'body': b'%PDF-1.7', 'backend': 'none', 'sourceFormat': 'pdf'})


class DownloadOfficeTests(unittest.IsolatedAsyncioTestCase):
    def client(self, body, content_type):
        transport = httpx.MockTransport(lambda request: httpx.Response(
            200, content=body, headers={'Content-Type': content_type}))
        return httpx.AsyncClient(transport=transport)

    async def test_official_material_accepts_docx_bodies(self):
        async with self.client(make_docx('条款正文'), 'application/msword') as client:
            result = await download_official_material('https://example.test/a.doc', client=client)
        self.assertTrue(result['ok'])
        self.assertEqual(result['format'], 'docx')

    async def test_pdf_only_entry_point_still_rejects_word_bodies(self):
        async with self.client(make_docx('条款正文'), 'application/msword') as client:
            result = await download_pdf('https://example.test/a.doc', client=client)
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'format')

    async def test_office_accept_can_be_switched_off(self):
        async with self.client(rb'{\rtf1\ansi \u26465?\u27454?}', 'application/rtf') as client:
            result = await download_official_material('https://example.test/a.doc', client=client,
                                                      allow_office=False)
        self.assertFalse(result['ok'])


class MemoryStorage:
    def __init__(self):
        self.objects = {}

    async def put(self, key, body, content_type):
        self.objects[key] = {'body': body, 'contentType': content_type}


class OfficeIngestionTests(unittest.IsolatedAsyncioTestCase):
    def build_service(self, storage, download):
        service = DocumentIngestionService('mysql://unused', 'mysql://unused', storage, download)
        service.inserted = {}
        service._find_document = lambda digest, kind, product_id: None

        def insert(digest, key, downloaded, candidate, product_id):
            service.inserted = {'digest': digest, 'key': key, 'downloaded': downloaded,
                                'candidate': candidate}
            return {'id': 1, 'source_url': None}

        service._insert_document = insert
        service._snapshot = lambda *args, **kwargs: 2
        service._link_existing = lambda *args, **kwargs: None
        return service

    async def test_word_original_is_stored_as_converted_pdf(self):
        body = make_docx('示例终身寿险条款')
        storage = MemoryStorage()

        async def download(url, **kwargs):
            return {'ok': True, 'format': 'docx', 'body': body,
                    'contentType': 'application/msword', 'finalUrl': url}

        service = self.build_service(storage, download)
        candidate = {
            'productIds': [5], 'type': 'clause', 'title': '示例条款',
            'downloadUrl': 'https://example.test/示例条款.doc',
            'sourcePageUrl': 'https://example.test/list',
            'snapshotHtml': '<html></html>',
        }
        result = await service.ingest_candidate(3, candidate, product_id=5, task_id=9)

        self.assertEqual(result['status'], 'stored')
        key = service.inserted['key']
        self.assertTrue(key.endswith('.pdf'))
        stored = storage.objects[key]
        self.assertTrue(stored['body'].startswith(b'%PDF-'))
        self.assertEqual(stored['contentType'], 'application/pdf')
        self.assertEqual(service.inserted['downloaded']['contentType'], 'application/pdf')
        self.assertEqual(service.inserted['candidate']['originalFilename'], '示例条款.pdf')
        self.assertEqual(service.inserted['candidate']['conversion']['sourceFormat'], 'docx')
        # 去重与身份核验仍按官网原件的哈希，不按转出来的 PDF。
        import hashlib
        self.assertEqual(service.inserted['digest'], hashlib.sha256(body).hexdigest())
        snapshot_key = next(key for key in storage.objects if key.startswith('snapshots/'))
        self.assertIn(b'conversion-evidence', storage.objects[snapshot_key]['body'])

    async def test_failed_conversion_is_recorded_as_a_document_failure(self):
        storage = MemoryStorage()
        recorded = {}

        async def download(url, **kwargs):
            return {'ok': True, 'format': 'docx', 'body': make_docx(table=False), 'contentType': 'application/msword'}

        service = self.build_service(storage, download)
        service._record_failure = lambda company_id, product_id, task_id, candidate, reason, message: (
            recorded.update({'reason': reason, 'message': message}) or 7)
        candidate = {'productIds': [5], 'type': 'clause', 'title': '空条款',
                     'downloadUrl': 'https://example.test/empty.docx',
                     'sourcePageUrl': 'https://example.test/list', 'snapshotHtml': '<html></html>'}
        with patch.object(doc_convert, 'soffice_path', return_value=None):
            result = await service.ingest_candidate(3, candidate, product_id=5, task_id=9)

        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['reason'], 'convert_failed')
        self.assertEqual(recorded['reason'], 'convert_failed')
        self.assertEqual(storage.objects, {})
