"""把 Word 原件转成 PDF，接进原件链路。

一批公司的条款、费率表只挂 `.doc/.docx`，源站不提供 PDF 版本（工银安盛安盛天平
3891 个附件里有 2337 个 docx、392 个 doc；华泰 884 页里 13 行指向 doc/docx）。
原件链路要的是 PDF，所以这里在下载与入库之间插一层转换：

1. 按字节签名认格式：`%PDF-`、ZIP 里的 `word/document.xml`（docx）、OLE 复合
   文档（doc/wps）、`{\\rtf`、Word 存出来的 HTML；
2. 有 LibreOffice 就用它转，版式与表格都保留。可用 `DOC_SOFFICE_PATH` 指定路径，
   找不到就走兜底；
3. 兜底是纯 Python：docx 读段落与表格、doc 读 piece table、rtf 去控制字，抽出的
   正文用 reportlab 排成 PDF（内置 STSong-Light，中文不缺字）。兜底只保正文不保
   版式，回执里 `backend` 会写明，下游据此判断这份 PDF 的可信度。
"""

import os
import re
import shutil
import struct
import subprocess
import tempfile
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from .material_archive import ZIP_SIGNATURES

OLE_SIGNATURE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
OFFICE_KINDS = ('doc', 'docx', 'wps', 'rtf')
CONVERTIBLE_KINDS = ('doc', 'docx', 'wps', 'rtf', 'html')

# LibreOffice 的常见安装位置，Windows/macOS 的包管理器不写 PATH，得自己找。
SOFFICE_CANDIDATES = (
    '/usr/bin/soffice',
    '/usr/lib/libreoffice/program/soffice',
    '/opt/libreoffice/program/soffice',
    '/Applications/LibreOffice.app/Contents/MacOS/soffice',
    r'C:\Program Files\LibreOffice\program\soffice.exe',
    r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
)


def sniff_format(body, content_type='', url=''):
    """按字节签名认原件格式，返回 pdf/docx/doc/wps/rtf/html/zip/ole 或空串。"""
    if not body:
        return ''
    if body.startswith(b'%PDF-'):
        return 'pdf'
    if body.startswith(ZIP_SIGNATURES):
        try:
            with ZipFile(BytesIO(body)) as archive:
                names = {name.casefold() for name in archive.namelist()}
        except (BadZipFile, ValueError, OSError):
            return ''
        if 'word/document.xml' in names:
            return 'docx'
        return 'zip'
    if body.startswith(OLE_SIGNATURE):
        if 'worddocument' in _ole_streams(body):
            return 'doc'
        return 'ole'
    head = body[:4096].lstrip().lower()
    if head.startswith(b'{\\rtf'):
        return 'rtf'
    if head.startswith(b'<') and any(marker in head for marker in (b'<html', b'<?xml', b'<w:worddocument')):
        return 'html'
    if b'html' in (content_type or '').lower():
        return 'html'
    suffix = (url or '').lower().split('?')[0]
    for kind in ('docx', 'doc', 'wps', 'rtf'):
        if suffix.endswith('.' + kind):
            return kind
    return ''


def is_office_body(body, content_type='', url=''):
    return sniff_format(body, content_type, url) in OFFICE_KINDS


def convert_to_pdf(body, kind, *, title='', timeout_seconds=60):
    """把一份 Word 原件转成 PDF。

    返回 `{'ok': True, 'body': pdf, 'backend': ..., 'sourceFormat': ...}`，
    失败返回 `{'ok': False, 'reason': ..., 'message': ...}`。
    """
    if kind == 'pdf':
        return {'ok': True, 'body': body, 'backend': 'none', 'sourceFormat': 'pdf'}
    if kind not in CONVERTIBLE_KINDS:
        return {'ok': False, 'reason': 'format', 'message': f'不支持的原件格式：{kind or "未知"}'}

    executable = soffice_path()
    office_error = None
    if executable:
        result = _convert_with_soffice(executable, body, kind, timeout_seconds)
        if result['ok']:
            return {**result, 'sourceFormat': kind}
        office_error = result

    try:
        text = _extract_text(body, kind)
    except Exception as error:  # 兜底解析失败不该炸整个任务
        return {'ok': False, 'reason': 'convert_failed',
                'message': f'Word 原件解析失败（{type(error).__name__}: {error}）',
                'sourceFormat': kind}
    if not text.strip():
        message = 'Word 原件未抽出正文'
        if executable is None:
            message += '（未找到 LibreOffice，可用 DOC_SOFFICE_PATH 指定）'
        elif office_error:
            message += f"（LibreOffice 转换失败：{office_error['message']}）"
        return {'ok': False, 'reason': 'convert_failed', 'message': message, 'sourceFormat': kind}
    return {'ok': True, 'body': _text_pdf(text, title), 'backend': 'python-text', 'sourceFormat': kind}


def soffice_path():
    configured = os.environ.get('DOC_SOFFICE_PATH')
    if configured and os.path.exists(configured):
        return configured
    found = shutil.which('soffice') or shutil.which('libreoffice')
    if found:
        return found
    for candidate in SOFFICE_CANDIDATES:
        if os.path.exists(candidate):
            return candidate
    return None


def _convert_with_soffice(executable, body, kind, timeout_seconds):
    suffix = '.doc' if kind in ('doc', 'wps') else f'.{kind}'
    with tempfile.TemporaryDirectory() as directory:
        source = os.path.join(directory, f'source{suffix}')
        with open(source, 'wb') as stream:
            stream.write(body)
        try:
            completed = subprocess.run(
                [executable, '--headless', '--norestore', '--convert-to', 'pdf', '--outdir', directory, source],
                capture_output=True, timeout=timeout_seconds, check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return {'ok': False, 'reason': 'convert_failed',
                    'message': f'LibreOffice 调用失败（{type(error).__name__}: {error}）'}
        target = os.path.join(directory, 'source.pdf')
        if not os.path.exists(target):
            detail = (completed.stderr or b'').decode('utf-8', 'replace').strip()[:200]
            return {'ok': False, 'reason': 'convert_failed',
                    'message': f'LibreOffice 未产出 PDF{("：" + detail) if detail else ""}'}
        with open(target, 'rb') as stream:
            pdf = stream.read()
    if not pdf.startswith(b'%PDF-'):
        return {'ok': False, 'reason': 'convert_failed', 'message': 'LibreOffice 产出的文件不是 PDF'}
    return {'ok': True, 'body': pdf, 'backend': 'libreoffice'}


def _ole_streams(body):
    try:
        import olefile
    except ImportError:
        return set()
    try:
        with olefile.OleFileIO(BytesIO(body)) as ole:
            return {path[0].casefold() for path in ole.listdir() if len(path) == 1}
    except Exception:
        return set()


def _extract_text(body, kind):
    if kind == 'docx':
        return _docx_text(body)
    if kind in ('doc', 'wps'):
        return _doc_text(body)
    if kind == 'rtf':
        return _rtf_text(body)
    return _html_text(body)


def _docx_text(body):
    from docx import Document

    document = Document(BytesIO(body))
    lines = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip().replace('\n', ' ') for cell in row.cells]
            line = ' | '.join(cell for cell in cells).strip(' |')
            if line:
                lines.append(line)
    return '\n'.join(lines)


def _doc_text(body):
    """Word 97 二进制（OLE）正文提取。

    走 FIB → CLX → piece table：每段记着字符数与文件偏移，压缩段按 ANSI 代码页
    单字节存、非压缩段按 UTF-16LE 存。中文文档的 ANSI 代码页是 GBK，所以压缩段
    先按 GBK 解，失败再退回 cp1252。只取正文，不还原表格与样式。
    """
    import olefile

    with olefile.OleFileIO(BytesIO(body)) as ole:
        if not ole.exists('WordDocument'):
            raise ValueError('缺少 WordDocument 流')
        word = ole.openstream('WordDocument').read()
        nfib = struct.unpack_from('<H', word, 2)[0]
        flags = struct.unpack_from('<H', word, 0x0A)[0]
        table_name = '1Table' if flags & 0x0200 else '0Table'
        if nfib < 101 or not ole.exists(table_name):
            # Word 6/95：正文是一段连续区间，直接按代码页解。
            start, end = struct.unpack_from('<II', word, 0x18)
            return _clean(_decode_ansi(word[start:end]))
        table = ole.openstream(table_name).read()
        fc_clx, lcb_clx = struct.unpack_from('<II', word, 0x01A2)
        pieces = _piece_table(table[fc_clx:fc_clx + lcb_clx])
        parts = []
        for start, end, offset, compressed in pieces:
            length = end - start
            if length <= 0:
                continue
            if compressed:
                parts.append(_decode_ansi(word[offset // 2: offset // 2 + length]))
            else:
                parts.append(word[offset: offset + 2 * length].decode('utf-16-le', 'replace'))
    return _clean(''.join(parts))


def _piece_table(clx):
    position = 0
    while position < len(clx):
        if clx[position] == 0x01:  # Prc：属性组，跳过
            size = struct.unpack_from('<H', clx, position + 1)[0]
            position += 3 + size
        elif clx[position] == 0x02:  # Pcdt：piece table
            size = struct.unpack_from('<I', clx, position + 1)[0]
            table = clx[position + 5: position + 5 + size]
            break
        else:
            raise ValueError('CLX 结构异常')
    else:
        return ()
    count = (len(table) - 4) // 12
    limits = [struct.unpack_from('<I', table, 4 * index)[0] for index in range(count + 1)]
    base = 4 * (count + 1)
    pieces = []
    for index in range(count):
        descriptor = table[base + 8 * index: base + 8 * index + 8]
        if len(descriptor) < 8:
            break
        raw = struct.unpack_from('<I', descriptor, 2)[0]
        compressed = bool(raw & 0x40000000)
        offset = raw & 0x3FFFFFFF
        pieces.append((limits[index], limits[index + 1], offset, compressed))
    return tuple(pieces)


def _decode_ansi(raw):
    for encoding in ('gbk', 'cp1252'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('gbk', 'replace')


def _clean(text):
    text = text.replace('\r', '\n').replace('\x07', '\n').replace('\x0c', '\n')
    text = ''.join(char for char in text if char in '\n\t' or ord(char) >= 0x20)
    return '\n'.join(line.strip() for line in text.splitlines() if line.strip())


def _rtf_text(body):
    raw = body.decode('latin-1')
    raw = re.sub(r'\{\\\*[^{}]*\}', '', raw)
    raw = raw.replace('\\par', '\n').replace('\\line', '\n').replace('\\tab', '\t')
    raw = re.sub(r"\\'([0-9a-fA-F]{2})", lambda match: bytes([int(match.group(1), 16)]).decode('latin-1'), raw)
    raw = re.sub(r'\\u(-?\d+)\??', lambda match: chr(int(match.group(1)) % 65536), raw)
    raw = re.sub(r'\\[a-zA-Z]+-?\d* ?', '', raw)
    raw = raw.replace('{', '').replace('}', '')
    try:
        raw = raw.encode('latin-1').decode('gbk')
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return _clean(raw)


def _html_text(body):
    from bs4 import BeautifulSoup

    for encoding in ('utf-8', 'gbk', 'cp1252'):
        try:
            page = body.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        page = body.decode('utf-8', 'replace')
    soup = BeautifulSoup(page, 'html.parser')
    for node in soup(['script', 'style']):
        node.decompose()
    text = soup.get_text('\n')
    return _clean(text)


def _text_pdf(text, title=''):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    font = 'STSong-Light'
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(font))
    style = ParagraphStyle('body', fontName=font, fontSize=10.5, leading=16, wordWrap='CJK')
    story = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        escaped = (line.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                   .replace('\t', '    '))
        story.append(Paragraph(escaped, style))
    if not story:
        story.append(Paragraph('（原件无可抽取的正文）', style))
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, title=(title or '官网原件')[:200],
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
    )
    document.build(story)
    return buffer.getvalue()
