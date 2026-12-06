"""Native source inventory shared by the offline maker and sandboxed server.

This module never executes document macros, fields, links or embedded scripts.
The server calls it only from its existing AppContainer worker.
"""
import hashlib
from pathlib import Path
import re
import stat
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile

MAX_PIXELS = 40_000_000
MAX_XML = 20 * 1024**2
MAX_DOCX_TOTAL = 300 * 1024**2


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def image_info(path):
    from PIL import Image
    expected = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP'}
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(path) as image:
        if image.format != expected[path.suffix.lower()]:
            raise ValueError('图像的真实格式与扩展名不符。')
        if image.width * image.height > MAX_PIXELS or image.width < 1 or image.height < 1:
            raise ValueError('图像超过 4000 万像素限制。')
        image.load()
        return {'type': 'image', 'format': image.format, 'width': image.width,
                'height': image.height, 'sha256': sha(path)}


def pdf_info(path):
    """Identical native page inventory for the offline kit and the server worker."""
    import pypdfium2 as pdfium
    if not path.read_bytes()[:8].startswith(b'%PDF-'):
        raise ValueError('文件不是有效 PDF。')
    pages, total = [], 0
    whitespace = '\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'
    with pdfium.PdfDocument(path) as document:
        if not 0 < len(document) <= 500:
            raise ValueError('PDF 没有可读取页面或超过 500 页上限。')
        for page_index in range(len(document)):
            page = document[page_index]
            try:
                textpage = page.get_textpage()
                try:
                    count = textpage.count_chars()
                    total += count
                    if total > 2_000_000:
                        raise ValueError('PDF 文字索引超过 200 万字符。')
                    chars = []
                    for i in range(count):
                        code = pdfium.raw.FPDFText_GetUnicode(textpage.raw, i)
                        char = chr(code) if code and code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else '\ufffd'
                        chars.append(' ' if char in '\x00\ufffe\uffff' else char)
                    text = re.sub('['+whitespace+']+', ' ', unicodedata.normalize('NFC', ''.join(chars))).strip(' ')
                finally:
                    textpage.close()
                bounds = list(page.get_bbox())
                area = abs((bounds[2]-bounds[0])*(bounds[3]-bounds[1]))
                image_count = large_images = 0
                for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
                    image_count += 1
                    left, bottom, right, top = obj.get_bounds()
                    if area and abs((right-left)*(top-bottom)) > area * .35:
                        large_images += 1
                pages.append({'page_index': page_index, 'text': text,
                              'image_count': image_count, 'large_image_count': large_images,
                              'needs_ocr_review': len(text.strip()) < 40 or bool(large_images)})
            finally:
                page.close()
    return {'type': 'pdf', 'sha256': sha(path), 'page_count': len(pages),
            'ocr_review_pages': [p['page_index'] for p in pages if p['needs_ocr_review']],
            'index': {'pages': pages}}


def docx_info(path):
    """Parse OOXML as inert XML. Never invoke Word, macros, fields, or links."""
    from .gareader_toolkit import safe_path
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    content_ns = '{http://schemas.openxmlformats.org/package/2006/content-types}'
    documents = {}
    names, total, external_links = set(), 0, 0
    with ZipFile(path) as archive:
        if len(archive.infolist()) > 2000:
            raise ValueError('DOCX 内部文件过多。')
        for info in archive.infolist():
            name = info.filename.rstrip('/') if info.is_dir() else info.filename
            normalized = safe_path(name)
            if normalized in names:
                raise ValueError('DOCX 包含重复或冲突的内部路径。')
            names.add(normalized)
            kind = stat.S_IFMT(info.external_attr >> 16)
            if kind not in {0, stat.S_IFREG, stat.S_IFDIR} or info.flag_bits & 1:
                raise ValueError('DOCX 包含加密或特殊文件。')
            if info.is_dir():
                continue
            total += info.file_size
            if total > MAX_DOCX_TOTAL or info.file_size > 150*1024**2:
                raise ValueError('DOCX 展开大小超限。')
            lowered = name.casefold()
            if any(part in lowered for part in ['vbaproject', 'activex/', 'embeddings/', 'macros/']):
                raise ValueError('请移除 DOCX 中的宏、ActiveX 和嵌入式 OLE 对象后重试。')
            if not (lowered.endswith('.xml') or lowered.endswith('.rels')):
                continue
            if info.file_size > MAX_XML:
                raise ValueError('DOCX XML 超过检查上限。')
            with archive.open(info) as stream:
                data = stream.read(MAX_XML+1)
            if len(data) > MAX_XML or b'<!' in data:
                raise ValueError('DOCX XML 包含不允许的声明或超过大小限制。')
            root = ET.fromstring(data)
            if lowered.endswith('.rels'):
                for relation in root:
                    if relation.get('TargetMode', '').casefold() == 'external':
                        target = relation.get('Target', '')
                        if not relation.get('Type', '').endswith('/hyperlink') or not re.match(r'^https?://', target, re.I):
                            raise ValueError('DOCX 包含外部模板、外链资源或不安全的文件关系。')
                        external_links += 1
            documents[name] = root
    if '[Content_Types].xml' not in documents or 'word/document.xml' not in documents:
        raise ValueError('文件不是有效的 DOCX 文档。')
    types = documents['[Content_Types].xml']
    if not any(item.get('PartName') == '/word/document.xml' and item.get('ContentType') ==
               'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
               for item in types.findall(content_ns+'Override')):
        raise ValueError('仅支持普通 DOCX，不接受宏文档或伪装的 Office 文件。')
    root = documents['word/document.xml']
    instructions = ' '.join((element.text or '') for element in root.findall('.//w:instrText', ns))
    if re.search(r'\b(DDE|DDEAUTO|INCLUDETEXT|INCLUDEPICTURE|LINK)\b', instructions, re.I):
        raise ValueError('DOCX 包含外部字段指令，请先转换为无外部字段的文档。')
    paragraphs = [''.join(node.itertext()) for node in root.findall('.//w:p', ns)]
    text = '\n'.join(paragraphs)
    if not text.strip():
        raise ValueError('DOCX 未包含可检查的正文。')
    if root.findall('.//w:altChunk', ns) or root.findall('.//w:object', ns):
        raise ValueError('DOCX 含尚不能恢复的外部内容块或嵌入对象，请先导出为完整 PDF。')
    drawings = root.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip')
    image_ids = {node.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                 for node in drawings}
    image_ids.discard(None)
    equation_texts = [value for value in paragraphs
                     if re.search(r'[=∑]', value) and re.search(r'[（(]\d+[)）]\s*$', value)]
    headings = []
    for paragraph in root.findall('.//w:body/w:p', ns):
        style = paragraph.find('w:pPr/w:pStyle', ns)
        if style is not None and re.fullmatch(r'Heading[1-6]', style.get('{'+ns['w']+'}val', ''), re.I):
            headings.append(''.join(paragraph.itertext()))
    return {
        'type': 'docx', 'sha256': sha(path), 'paragraph_count': len(paragraphs),
        'table_count': len(root.findall('.//w:tbl', ns)),
        'math_count': len(root.findall('.//{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath')),
        'numbered_equation_count': len(equation_texts),
        'image_count': len(image_ids),
        'headings': headings,
        'tracked_changes': bool(root.findall('.//w:ins', ns) or root.findall('.//w:del', ns)),
        'external_hyperlinks': external_links, 'text': text[:2_000_000],
    }


