"""中华联合保险集团官网资料目录适配器。

集团站 cic.cn 的「公开信息披露 - 产品基本信息」不放文件，只把读者分到两个子公司：
中华财险、中华人寿。中华财险的产品目录在 property.cic.cn，分七个险类频道：

    /carProposal/      车辆保险        1 页      8 份
    /caiChanProposal/  财产保险      152 页  1407 份
    /xinYongProposal/  信用保证保险   10 页    89 份
    /farmProposal/     农业保险      415 页  4145 份
    /yiwaiProposal/    意外和健康    57 页   545 份
    /zeRenProposal/    责任保险      148 页  1403 份
    /qitaProposal/     其他保险       38 页   376 份

一页 10 条、`index_N.jhtml` 翻页，全量 821 页 / 7973 份。按产品名逐页扫要 3~5 分钟，
所以走站内搜索 `/search.jspx?q=<关键字>`（一页 5 条、`search_N.jspx` 翻页）：
搜到了再用完整产品名核对标题，避免关键字撞上别的产品。

适配器只做「哪个产品对应哪份文件」。不下载、不算哈希、不写库。
"""

import html as html_module
import re
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .company_adapter import detect_type, normalize_text

BROWSER_HEADERS = {
    'user-agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'),
    'accept-language': 'zh-CN,zh;q=0.9',
}

BASE = 'http://property.cic.cn'
SEARCH_URL = BASE + '/search.jspx?q={query}'
SEARCH_PAGE_URL = BASE + '/search_{page}.jspx?q={query}'
SEARCH_PAGE_LIMIT = 8

# 七个险类频道（首次探查时用来确认入口，日常按产品搜索）。
CATEGORIES = (
    ('/carProposal/index.jhtml', '车辆保险'),
    ('/caiChanProposal/index.jhtml', '财产保险'),
    ('/xinYongProposal/index.jhtml', '信用保证保险'),
    ('/farmProposal/index.jhtml', '农业保险'),
    ('/yiwaiProposal/index.jhtml', '意外和健康保险'),
    ('/zeRenProposal/index.jhtml', '责任保险'),
    ('/qitaProposal/index.jhtml', '其他保险'),
)

# 早期版本按「一个 ul.list_ul、一页到底」抓的频道，保留给回放与单测。
DIRECTORIES = (
    ('http://property.cic.cn/productList/index.jhtml', '中华财险'),
)

# 集团站「产品基本信息」页，仅用于说明抓取入口。
GROUP_DISCLOSURE = 'https://www.cic.cn/cpjb/index.jhtml'

FILE_SUFFIX = re.compile(r'\.(pdf|docx?|xlsx?)(?:[?#]|$)', re.I)
COMPANY_PREFIX = re.compile(r'^(中华联合财产保险股份有限公司|中华联合财险|中华财险|中华联合|中国)')
BRACKETS = re.compile(r'[（(][^）)]*[）)]')
VERSION = re.compile(r'\d{4}年?版?')
TRAIL = re.compile(r'(-?产品条款|-?条款|-?已停售|-?已注销|-?停售)$')
PUNCTUATION = re.compile(r'[\s（）()【】\[\]·、,，。:：;；\-—_"' "'" r'“”]+')


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _key(value):
    return PUNCTUATION.sub('', normalize_text(value))


def parse_page(page_html):
    """解析旧版 productList 页，返回 [{name, href, grade, date}]。"""
    soup = BeautifulSoup(page_html, 'html.parser')
    rows = []
    container = soup.select_one('ul.list_ul')
    items = container.find_all('li', recursive=False) if container else soup.find_all('li')
    for item in items:
        link = item.find('a', href=True)
        if link is None or not re.search(r'\.pdf(?:[?#]|$)', link.get('href') or '', re.I):
            continue
        span = link.find('span')
        name = _text(span) if span else _text(link)
        if not name:
            continue
        others = [text for text in (_text(node) for node in item.find_all('span'))
                  if text and text != name]
        grade = next((text for text in others if re.fullmatch(r'P[0-9]', text)), '')
        date = next((text for text in others if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text)), '')
        rows.append({'name': name, 'href': link['href'], 'grade': grade, 'date': date})
    return rows


def parse_search(page_html):
    """解析站内搜索结果，返回 [{name, href}]（含 .doc/.xlsx，交给下载器判格式）。"""
    soup = BeautifulSoup(page_html, 'html.parser')
    rows, seen = [], set()
    for link in soup.find_all('a', href=True):
        href = link['href']
        if not href.startswith('/u/cms/') or not FILE_SUFFIX.search(href):
            continue
        name = _text(link)
        if not name or href in seen:
            continue
        seen.add(href)
        rows.append({'name': name, 'href': href})
    return rows


def search_queries(name):
    """把产品名折成几个由长到短的搜索词。

    站内搜索是整串匹配，「中华联合财产保险股份有限公司……」这种前缀会把结果打成 0，
    所以先去掉主体名、括号版本号、末尾「条款」，再退到险种主干。
    """
    variants = []

    def add(value):
        value = re.sub(r'\s+', ' ', (value or '').strip())
        if len(value) >= 4 and value not in variants:
            variants.append(value)

    add(name)
    core = COMPANY_PREFIX.sub('', name).strip()
    add(core)
    add(BRACKETS.sub('', core).strip())
    stripped = BRACKETS.sub('', core).strip()
    stripped = re.sub(r'[-—]?条款$', '', stripped).strip()
    stripped = re.sub(r'^附加(险)?', '', stripped).strip()
    add(stripped)
    return variants[:3]


def canonical(value):
    """去掉主体名、年份版本、末尾「条款」，只留险种主干。"""
    key = _key(value)
    key = COMPANY_PREFIX.sub('', key)
    key = VERSION.sub('', key)
    return TRAIL.sub('', key)


def title_matches(title, name):
    """搜索结果标题和产品名是否指同一个东西。

    标题常是「产品名 +（2026版）+ 条款」，也可能带主体名前缀；这些都要认。
    反过来「X」不能吃掉「X附加Y」——那是另一个产品，只靠前缀相同不算命中。
    """
    left, right = canonical(title), canonical(name)
    if not left or not right:
        return False
    if left == right:
        return True
    if right in left and '附加' not in left.replace(right, '', 1):
        return True
    return left in right and len(left) >= 8


def _kind(title):
    return detect_type(title) or 'clause'


class CicGroupAdapter:
    key = 'cic_group'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _search(self, query):
        """返回 (rows, urls, error)。error 非空表示这条查询没读全。"""
        rows, urls = [], []
        url = SEARCH_URL.format(query=quote(query))
        for number in range(1, SEARCH_PAGE_LIMIT + 1):
            try:
                page = await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS})
            except Exception as error:
                return rows, urls, error
            urls.append(page['url'])
            got = parse_search(page['html'])
            if not got:
                break
            rows.extend(got)
            if f'search_{number + 1}.jspx' not in page['html']:
                break
            url = SEARCH_PAGE_URL.format(page=number + 1, query=quote(query))
        return rows, urls, None

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        found, unsearched, seen = set(), [], set()
        searched_set = set()
        scanned_rows = 0

        for product in products:
            hit, broken = False, False
            for query in search_queries(product['name']):
                rows, urls, error = await self._search(query)
                for url in urls:
                    if url not in searched_set:
                        searched_set.add(url)
                        searched.append(url)
                if error is not None:
                    failures.append({'url': urls[-1] if urls else
                                     SEARCH_URL.format(query=quote(query)),
                                     'message': f'中华财险站内搜索「{query}」读取失败：{error}',
                                     'productIds': [product['id']]})
                    broken = True
                    break
                scanned_rows += len(rows)
                matched = [row for row in rows if title_matches(row['name'], product['name'])]
                if not matched:
                    continue
                hit = True
                rows_html = ''.join(
                    f'<li><a href="{html_module.escape(row["href"])}">'
                    f'{html_module.escape(row["name"])}</a></li>' for row in matched)
                snapshot = ('<html><body><p>中华财险站内搜索：'
                            f'{html_module.escape(query)}</p><ul>{rows_html}</ul></body></html>')
                for row in matched:
                    kind = _kind(row['name'])
                    target = urljoin(BASE + '/', row['href'])
                    if urlsplit(target).scheme not in ('http', 'https'):
                        continue
                    dedupe = (target, kind, product['id'])
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    candidates.append({
                        'productIds': [product['id']],
                        'type': kind,
                        'title': row['name'],
                        'downloadUrl': target,
                        'sourcePageUrl': urls[0] if urls else BASE + '/',
                        'sourceText': f'{row["name"]}（中华财险，站内搜索「{query}」）',
                        'snapshotHtml': snapshot,
                    })
                break
            if hit:
                found.add(product['id'])
            elif broken:
                unsearched.append(product['id'])

        if products and not scanned_rows and not failures:
            failures.append({'url': SEARCH_URL.format(query=''),
                             'message': '中华财险站内搜索未返回任何结果，疑似改版',
                             'productIds': [product['id'] for product in products]})

        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in unsearched]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [],
            'searchedProductIds': [product['id'] for product in products
                                   if product['id'] not in not_found
                                   and product['id'] not in unsearched],
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
