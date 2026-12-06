import json
import unittest

from baoxian_api.piccproperty_adapter import PiccPropertyAdapter

ON_SALE_ROW = {
    'index': 1,
    'clauseCode': '060297',
    'clauseCName': '营运交通工具乘客意外伤害保险（互联网专属）条款',
    'registerNo': 'C00000232312021122438193',
    'fileList': [{'name': '条款', 'type': '01'}, {'name': '费率表', 'type': '04'}],
}
STOPPED_ROW = {
    'index': 1,
    'clauseCode': '070564',
    'clauseCName': '中国人民财产保险股份有限公司法定传染病保险A款（互联网专属）',
    'registerNo': 'C00000232612021122434633',
    'fileList': [{'name': '停售披露文档', 'type': '14'}],
}


def list_response(rows, total=None):
    return json.dumps({'code': 'SUC_0001', 'msg': '成功', 'data': {'total': len(rows) if total is None else total, 'list': rows}}, ensure_ascii=False)


def info_response(html):
    return json.dumps({'code': 'SUC_0001', 'msg': '成功', 'data': {'clauseContent': html}}, ensure_ascii=False)


class RecordingGateway:
    def __init__(self, list_rows=None, pages=None, info_html='<html>条款正文</html>', list_error=None, info_error=None):
        self.list_rows = list_rows if list_rows is not None else []
        self.pages = pages
        self.info_html = info_html
        self.list_error = list_error
        self.info_error = info_error
        self.requests = []

    async def fetch_page(self, url, request=None):
        payload = json.loads((request or {}).get('body') or b'{}')
        self.requests.append((url, payload, request))
        if url.endswith('/lifeInsurance/list'):
            if self.list_error:
                raise self.list_error
            page_no = payload.get('pageNo', 1)
            if self.pages is not None:
                rows = self.pages.get(page_no, [])
                total = sum(len(items) for items in self.pages.values())
                return {'url': url, 'html': list_response(rows, total)}
            return {'url': url, 'html': list_response(self.list_rows)}
        if self.info_error:
            raise self.info_error
        return {'url': url, 'html': info_response(self.info_html)}


class PiccPropertyAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_maps_file_list_to_kinds_and_carries_inline_body(self):
        gateway = RecordingGateway(list_rows=[{
            **ON_SALE_ROW,
            'fileList': [{'name': '条款', 'type': '01'}, {'name': '费率表', 'type': '04'},
                         {'name': '产品现金价值全表', 'type': '11'}, {'name': '产品说明书', 'type': '12'}],
        }])
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 11, 'name': '营运交通工具乘客意外伤害保险（互联网专属）', 'salesStatus': 'on_sale'}],
        )
        by_kind = {item['type']: item for item in result['candidates']}
        self.assertEqual(set(by_kind), {'clause', 'rate_table', 'cash_value_table', 'prospectus'})
        clause = by_kind['clause']
        self.assertIn('clauseCode=060297', clause['downloadUrl'])
        self.assertIn('type=01', clause['downloadUrl'])
        self.assertEqual(clause['inlineBody'], '<html>条款正文</html>')
        self.assertEqual(clause['inlineContentType'], 'text/html; charset=utf-8')
        self.assertTrue(clause['filename'].endswith('条款.html'))
        self.assertNotIn('股份有限公司', clause['filename'])
        self.assertEqual(clause['snapshotKind'], 'api_response')
        self.assertEqual(clause['productIds'], [11])
        self.assertIn('注册号 C00000232312021122438193', clause['sourceText'])
        self.assertEqual(result['searchedProductIds'], [11])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['在售'])

    async def test_name_matching_ignores_company_prefix_and_clause_suffix(self):
        gateway = RecordingGateway(list_rows=[STOPPED_ROW | {
            'clauseCName': '中国人民财产保险股份有限公司示例责任保险条款',
            'fileList': [{'name': '条款', 'type': '01'}],
        }])
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com'},
            [{'id': 21, 'name': '示例责任保险', 'salesStatus': 'on_sale'}],
        )
        self.assertEqual([item['type'] for item in result['candidates']], ['clause'])
        self.assertEqual(result['candidates'][0]['productIds'], [21])

    async def test_stopped_products_are_unsearched_with_an_explicit_note(self):
        gateway = RecordingGateway(list_rows=[ON_SALE_ROW])
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 31, 'name': '已停售的财险产品', 'salesStatus': 'stopped'}],
        )
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [31])
        self.assertEqual(result['searchedProductIds'], [])
        self.assertTrue(all('/lifeInsurance/list' not in url for url, _, _ in gateway.requests))
        self.assertIn('停售公告', result['notes'][0]['message'])

    async def test_info_failure_is_reported_per_product_without_marking_not_found(self):
        gateway = RecordingGateway(list_rows=[ON_SALE_ROW], info_error=RuntimeError('HTTP 502'))
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 41, 'name': '营运交通工具乘客意外伤害保险（互联网专属）', 'salesStatus': 'on_sale'}],
        )
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 2)
        self.assertTrue(all(failure['productIds'] == [41] for failure in result['pageFailures']))
        self.assertIn('正文读取失败', result['pageFailures'][0]['message'])

    async def test_list_failure_marks_the_on_sale_group_failed(self):
        gateway = RecordingGateway(list_error=RuntimeError('HTTP 500'))
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 51, 'name': '示例产品', 'salesStatus': 'on_sale'}],
        )
        self.assertEqual(result['searchedProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [51])
        self.assertEqual(result['pageFailures'][0]['productIds'], [51])
        self.assertIn('在售目录第 1 页读取失败', result['pageFailures'][0]['message'])

    async def test_all_pages_are_read_until_total_is_reached(self):
        first = [{**ON_SALE_ROW, 'clauseCName': f'占位产品{index}条款', 'clauseCode': str(1000 + index)}
                 for index in range(100)]
        second = [{**ON_SALE_ROW, 'clauseCName': '目标产品条款', 'clauseCode': '2000'}]
        gateway = RecordingGateway(pages={1: first, 2: second})
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 61, 'name': '目标产品', 'salesStatus': 'on_sale'}],
        )
        page_numbers = [payload['pageNo'] for url, payload, _ in gateway.requests if url.endswith('/lifeInsurance/list')]
        self.assertEqual(page_numbers, [1, 2])
        self.assertEqual([item['productIds'] for item in result['candidates']], [[61], [61]])

    async def test_error_code_response_is_a_page_failure(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': json.dumps({'code': 'ERR_0003', 'msg': '服务异常'})}

        result = await PiccPropertyAdapter(Gateway()).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 71, 'name': '示例产品', 'salesStatus': 'on_sale'}],
        )
        self.assertEqual(result['candidates'], [])
        self.assertIn('ERR_0003', result['pageFailures'][0]['message'])
        self.assertEqual(result['unsearchedProductIds'], [71])

    async def test_same_product_same_kind_keeps_only_the_first_row(self):
        duplicate = [{**ON_SALE_ROW, 'clauseCode': '060297'}, {**ON_SALE_ROW, 'clauseCode': '060298'}]
        gateway = RecordingGateway(list_rows=duplicate)
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 81, 'name': '营运交通工具乘客意外伤害保险（互联网专属）', 'salesStatus': 'on_sale'}],
        )
        codes = sorted(item['downloadUrl'].split('clauseCode=')[1].split('&')[0] for item in result['candidates'])
        self.assertEqual(codes, ['060297', '060297'])

    async def test_unknown_sales_status_is_kept_unsearched(self):
        gateway = RecordingGateway(list_rows=[ON_SALE_ROW])
        result = await PiccPropertyAdapter(gateway).discover_documents(
            {'id': 1, 'name': '人保财险', 'officialSiteUrl': 'https://property.picc.com.cn'},
            [{'id': 91, 'name': '营运交通工具乘客意外伤害保险（互联网专属）', 'salesStatus': 'on_sale'},
             {'id': 92, 'name': '状态未知的产品', 'salesStatus': 'unknown'}],
        )
        self.assertEqual(result['unsearchedProductIds'], [92])
        self.assertEqual(result['searchedProductIds'], [91])


if __name__ == '__main__':
    unittest.main()
