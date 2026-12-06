"""集团官网适配器的公共部件。

十四个集团里有相当一部分站点没有可被纯 HTTP 客户端读取的产品目录：要么整站是
前端渲染（Vue/Nuxt），数据靠接口在浏览器里二次拉取；要么前置了瑞数一类的
JS 挑战型 WAF，直接请求返回 412。适配器契约要求「说清楚为什么没抓到」，而不是
静默返回空结果，所以这里提供一个 UnsupportedSiteAdapter：它不发起请求，直接把
站点当前的技术障碍写进 pageFailures，让运营在任务报告里一眼看到该补什么能力。
"""

import re

from .company_adapter import normalize_text

BROWSER_HEADERS = {
    'user-agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'),
    'accept-language': 'zh-CN,zh;q=0.9',
}


def build_index(products):
    """把产品名归一化一次，供上千行目录逐行比对。"""
    return [(product, normalize_text(product['name'])) for product in products]


def match_indexed(name, index):
    """官网产品名与系统产品名对齐：全等 → 系统名是官网名子串（取最长）→ 反向唯一。"""
    key = normalize_text(name)
    if not key:
        return []
    exact = [product for product, norm in index if norm == key]
    if exact:
        return exact
    contained = [(product, norm) for product, norm in index if norm and norm in key]
    if contained:
        longest = max(len(norm) for _, norm in contained)
        return [product for product, norm in contained if len(norm) == longest]
    reversed_match = [product for product, norm in index if key in norm]
    return reversed_match if len(reversed_match) == 1 else []


def match_products(name, products):
    """官网产品名与系统产品名对齐：全等 → 系统名是官网名子串（取最长）→ 反向唯一。

    官网普遍把公司名、险种类别、「条款」后缀写进标题，系统里的产品名往往更短，
    所以子串匹配要取最长命中，避免「xx 医疗保险」同时命中主险和一堆附加险。
    """
    return match_indexed(name, build_index(products))


def clamp_pages(declared, limit):
    """页数按单轮上限截断，并告诉调用方「是否被截断」。

    「只读到第 N 页」和「服务端只有 N 页」在结果里长得一样，但口径完全不同：
    前者必须记一条 pageFailure 并把产品记为 unsearched，否则报告会假装「官网没有」。
    """
    try:
        value = int(declared or 1)
    except (TypeError, ValueError):
        value = 1
    if value < 1:
        value = 1
    return min(value, limit), value > limit


def merge_results(results, products):
    """把多个子目录适配器的结果合并成一份契约结果，productIds 取并集。"""
    candidates, searched, failures = [], [], []
    searched_ids, found, seen = set(), set(), set()
    statuses = []
    for result in results:
        for page in result.get('searchedPages') or []:
            if page not in searched:
                searched.append(page)
        for status in result.get('searchedSalesStatuses') or []:
            if status not in statuses:
                statuses.append(status)
        searched_ids.update(result.get('searchedProductIds') or [])
        found.update(product_id for candidate in result.get('candidates') or []
                     for product_id in candidate['productIds'])
        for failure in result.get('pageFailures') or []:
            failures.append(failure)
        for candidate in result.get('candidates') or []:
            dedupe = (candidate['downloadUrl'], candidate['type'], tuple(candidate['productIds']))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            candidates.append(candidate)
    # 未搜索取交集：只要有一家子公司目录搜过，这个产品就不算「没查」；
    # 只有三家都没查，才算集团层面确实没覆盖。
    uncovered = None
    for result in results:
        ids = set(result.get('unsearchedProductIds') or [])
        uncovered = ids if uncovered is None else uncovered & ids
    unsearched = [product['id'] for product in products if product['id'] in (uncovered or set())]
    not_found = []
    for result in results:
        for product_id in result.get('notFoundProductIds') or []:
            if product_id not in not_found:
                not_found.append(product_id)
    not_found = [product_id for product_id in not_found
                 if product_id not in found and product_id not in unsearched]
    return {
        'candidates': candidates,
        'searchedPages': searched,
        'searchedSalesStatuses': statuses,
        'searchedProductIds': [product['id'] for product in products
                               if product['id'] in searched_ids],
        'notFoundProductIds': not_found,
        'unsearchedProductIds': unsearched,
        'pageFailures': failures,
    }


def result_without_source(reason, url, products):
    """站点当前抓不到时的标准返回：全部产品标注未抓取，并把原因挂在页面上。"""
    ids = [product['id'] for product in products]
    return {
        'candidates': [],
        'searchedPages': [],
        'searchedSalesStatuses': [],
        'searchedProductIds': [],
        'notFoundProductIds': [],
        'unsearchedProductIds': ids,
        'pageFailures': [{'url': url, 'message': reason, 'productIds': ids}] if ids else
                        [{'url': url, 'message': reason}],
    }


class UnsupportedSiteAdapter:
    """站点暂不具备纯 HTTP 抓取条件时的占位适配器。

    子类只需要给出 key、site_name、entry_url、reason 四个属性。
    """

    key = 'unsupported-site'
    site_name = ''
    entry_url = ''
    reason = ''

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        url = (company or {}).get('documentEntryUrl') or (company or {}).get('officialSiteUrl') or self.entry_url
        return result_without_source(f'{self.site_name}：{self.reason}', url, products)


def text_of(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()
