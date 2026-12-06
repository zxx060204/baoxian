import json
import unittest

from baoxian_api.picchealth_adapter import PiccHealthAdapter

ON_SALE_ID = '83'
STOPPED_ID = '84'


def record(name, **fields):
    item = {'id': '1', 'title': name, 'productPayment': '', 'productInstructions': '',
            'productDesc': '', 'schedule': '', 'cash': '', 'isflag': 'false', 'stopDate': ''}
    item.update(fields)
    return item


class PiccHealthAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_maps_five_fields_to_four_kinds_with_asset_urls(self):
        rows = [record(
            '人保健康示例医疗保险',
            productPayment='upload/2026/11-26/a.pdf',
            productInstructions='upload/2026/11-26/b.pdf',
            productDesc='upload/2026/11-26/c.pdf',
            schedule='upload/2026/11-26/d.pdf',
            cash='upload/2026/11-26/e.pdf',
        )]

        class Gateway:
            async def fetch_page(self, url, request=None):
                category = ON_SALE_ID if f'categoryId={ON_SALE_ID}' in url else STOPPED_ID
                return {'url': url, 'html': json.dumps(rows if category == ON_SALE_ID else [], ensure_ascii=False)}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '人保健康示例医疗保险', 'salesStatus': 'on_sale'}],
        )
        by_kind = {item['type']: item for item in result['candidates']}
        self.assertEqual(set(by_kind), {'clause', 'prospectus', 'rate_table', 'cash_value_table'})
        self.assertEqual(by_kind['clause']['downloadUrl'],
                         'https://www.picchealth.com/picchealth/webfile/upload/2026/11-26/a.pdf')
        self.assertIn('json/contentList.json', by_kind['clause']['sourcePageUrl'])
        self.assertEqual(by_kind['clause']['snapshotKind'], 'api_response')
        self.assertEqual(result['searchedProductIds'], [11])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['pageFailures'], [])

    async def test_two_prospectus_fields_never_collide_on_one_product(self):
        rows = [record('人保健康示例护理保险',
                       productPayment='upload/a.pdf',
                       productInstructions='upload/b.pdf',
                       productDesc='upload/c.pdf')]

        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': json.dumps(rows if f'categoryId={ON_SALE_ID}' in url else [], ensure_ascii=False)}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '人保健康示例护理保险', 'salesStatus': 'on_sale'}],
        )
        urls = sorted(item['downloadUrl'] for item in result['candidates'] if item['type'] == 'prospectus')
        self.assertEqual(urls, ['https://www.picchealth.com/picchealth/webfile/upload/b.pdf',
                                'https://www.picchealth.com/picchealth/webfile/upload/c.pdf'])

    async def test_on_sale_and_stopped_categories_stay_separate(self):
        name = '人保健康同名保险'
        on = [record(name, productPayment='upload/on.pdf')]
        off = [record(name, productPayment='upload/off.pdf', stopDate='2026-06-30')]

        class Gateway:
            async def fetch_page(self, url, request=None):
                rows = on if f'categoryId={ON_SALE_ID}' in url else off
                return {'url': url, 'html': json.dumps(rows, ensure_ascii=False)}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': name, 'salesStatus': 'on_sale'},
             {'id': 22, 'name': name, 'salesStatus': 'stopped'}],
        )
        by_id = {item['productIds'][0]: item for item in result['candidates']}
        self.assertEqual(by_id[11]['downloadUrl'], 'https://www.picchealth.com/picchealth/webfile/upload/on.pdf')
        self.assertEqual(by_id[22]['downloadUrl'], 'https://www.picchealth.com/picchealth/webfile/upload/off.pdf')
        self.assertIn('停售时间 2026-06-30', by_id[22]['sourceText'])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])

    async def test_online_cash_value_query_keeps_pdf_and_notes_it(self):
        rows = [record('人保健康示例保险', cash='upload/cash.pdf', isflag='true')]

        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': json.dumps(rows if f'categoryId={ON_SALE_ID}' in url else [], ensure_ascii=False)}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '人保健康示例保险', 'salesStatus': 'on_sale'}],
        )
        cash = [item for item in result['candidates'] if item['type'] == 'cash_value_table']
        self.assertEqual(len(cash), 1)
        self.assertTrue(cash[0]['downloadUrl'].endswith('upload/cash.pdf'))
        self.assertIn('另有在线查询', cash[0]['sourceText'])

    async def test_one_category_failure_does_not_mark_the_other_unfound(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                if f'categoryId={STOPPED_ID}' in url:
                    raise RuntimeError('接口不可用')
                return {'url': url, 'html': '[]'}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '在售产品', 'salesStatus': 'on_sale'},
             {'id': 22, 'name': '停售产品', 'salesStatus': 'stopped'}],
        )
        self.assertEqual(result['searchedProductIds'], [11])
        self.assertEqual(result['notFoundProductIds'], [11])
        self.assertEqual(result['pageFailures'][0]['productIds'], [22])
        self.assertIn('停售目录读取失败', result['pageFailures'][0]['message'])

    async def test_non_list_response_is_a_page_failure(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': json.dumps({'error': 'forbidden'})}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '示例产品', 'salesStatus': 'on_sale'}],
        )
        self.assertEqual(result['searchedProductIds'], [])
        self.assertIn('目录读取失败', result['pageFailures'][0]['message'])

    async def test_full_batch_is_reported_as_possible_truncation(self):
        rows = [record(f'占位产品{index}') for index in range(1000)]

        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': json.dumps(rows, ensure_ascii=False)}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '不在目录里的产品', 'salesStatus': 'on_sale'}],
        )
        self.assertTrue(any('截断' in failure['message'] for failure in result['pageFailures']))

    async def test_unknown_sales_status_is_kept_unsearched(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': '[]'}

        result = await PiccHealthAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保健康', 'officialSiteUrl': 'http://picchealth.com'},
            [{'id': 11, 'name': '在售产品', 'salesStatus': 'on_sale'},
             {'id': 33, 'name': '未知状态产品', 'salesStatus': 'unknown'}],
        )
        self.assertEqual(result['unsearchedProductIds'], [33])
        self.assertEqual(result['searchedProductIds'], [11])


if __name__ == '__main__':
    unittest.main()
