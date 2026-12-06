"""原件链接的后缀判定。

官网给的原件不止 PDF：一批公司只挂 `.doc/.docx`（有的还是 `.wps`、`.rtf`），
源站没有 PDF 版本。适配器只判断「这是不是一份原件链接」，具体格式由下载器
按字节签名确认，转换交给 `doc_convert`。

判定只认路径后缀、不认查询串，避免 `x.doc?ver=2` 这类漏判；`javascript:;`
与相对跳转一律不算原件。
"""

from urllib.parse import urlsplit

OFFICE_SUFFIXES = ('.doc', '.docx', '.wps', '.rtf')
DOCUMENT_SUFFIXES = ('.pdf', *OFFICE_SUFFIXES)


def document_suffix(url):
    """返回原件后缀（含点、小写）；不是原件链接返回空串。"""
    path = urlsplit(url or '').path.lower()
    for suffix in DOCUMENT_SUFFIXES:
        if path.endswith(suffix):
            return suffix
    return ''


def is_document_link(url):
    return bool(document_suffix(url))


def is_office_link(url):
    return document_suffix(url) in OFFICE_SUFFIXES
