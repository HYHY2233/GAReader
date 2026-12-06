"""Publication source rules shared verbatim by offline and server checks."""
import re
import unicodedata

class SourceCheckError(ValueError):
    def __init__(self, code, message, *, path='', unit_id=None, source_locator=None, fix=None):
        self.issue = {'code': code, 'severity': 'blocker', 'path': path,
                      'unit_id': unit_id, 'source_locator': source_locator, 'message': message,
                      'suggested_fix': fix or '按标出的文件和内容单元修复，保留原文件及未变单元 ID，重新构建并检查。'}
        super().__init__(code+': '+message)

def page_locator(source, indices):
    return {'source_id': source['id'], 'page_indices': indices,
            'page_numbers': [i+1 for i in indices]}

def page_message(indices):
    return 'PDF 物理页码（从 1 开始，含封面）：'+', '.join(str(i+1) for i in indices)+'。'

def validate_sources(article, report, media):
    if not article['is_demo'] and report['coverage']['status'] != 'checked':
        raise SourceCheckError('COVERAGE', '真实论文尚未完成全文范围核对。', path='quality/report.json/coverage')
    if len(article['units']) > 20_000 or len(article['sources']) > 50:
        raise SourceCheckError('CONTENT_LIMIT', '内容单元或来源文件数量超限。')
    warnings = []
    source_ids = {source['id']: source for source in article['sources']}
    for source in article['sources']:
        details = media[source['path']]
        if details['sha256'] != source['sha256']:
            raise SourceCheckError('SOURCE_HASH', '原文件身份校验失败。', path=source['path'])
        if details['type'] == 'pdf':
            if source['page_count'] != details['page_count']:
                raise SourceCheckError('SOURCE_PAGE', '声明的 PDF 页数与实际文件不符。', path=source['path'])
            if source['role'] == 'primary' and article['scope']['kind'] == 'full':
                used = {ref['page_index'] for unit in article['units'] for ref in unit['source_refs']
                        if ref['source_id'] == source['id']}
                missing = [page['page_index'] for page in details['index']['pages']
                           if (page['text'].strip() or page.get('image_count', page.get('large_image_count', 0)))
                           and page['page_index'] not in used]
                if missing:
                    raise SourceCheckError('SOURCE_COVERAGE', '全文结果仍有原 PDF 页面未对应任何正文内容。'+page_message(missing),
                                       path='article.json/units', source_locator=page_locator(source, missing),
                                       fix='逐页核对并恢复缺失章节／对象及正确来源。全文任务不能通过勾选确认跳过未处理页。')
            if details['ocr_review_pages'] and source['role'] == 'primary':
                if not article['is_demo'] and report['production']['ocr_status'] != 'performed':
                    raise SourceCheckError('OCR_REQUIRED', '原文存在扫描页或大幅图像区域，制作记录尚未完成 OCR／区域复核。'+page_message(details['ocr_review_pages']),
                                           path=source['path'], source_locator=page_locator(source, details['ocr_review_pages']),
                                           fix='对照列出的 PDF 物理页完成必要 OCR 或区域复核，恢复正文、数字、公式和图表，并如实更新制作记录；不能仅改状态以跳过检查。')
                warnings.append({'code': 'OCR_REVIEW', 'message': '原文含需检查的图像区域；请对照这些页确认正文、数字、图表已完整恢复。',
                                 'pages': details['ocr_review_pages'], 'page_numbers': [i+1 for i in details['ocr_review_pages']],
                                 'source_locator': page_locator(source, details['ocr_review_pages'])})
        else:
            if details['tracked_changes']:
                warnings.append({'code': 'DOCX_REVISIONS', 'message': '原 DOCX 含修订记录，请确认成品采用的正文范围。'})
            # Native OOXML inventory is independent of the producer's PASS flags.
            # Full primary DOCX cannot silently discard recoverable key objects.
            if source['role'] == 'primary' and article['scope']['kind'] == 'full':
                counts = {kind: sum(u['kind'] == kind for u in article['units'])
                          for kind in ('table', 'figure', 'equation')}
                expected = {'table': details['table_count'], 'figure': details.get('image_count', 0),
                            'equation': details.get('numbered_equation_count', 0)}
                for kind, minimum in expected.items():
                    if counts[kind] < minimum:
                        raise SourceCheckError('SOURCE_OBJECT_MISSING', '原 DOCX 中的表格、图片或编号公式尚未完整恢复。',
                                           path='article.json/units', source_locator={'source_id': source['id'], 'kind': kind, 'expected': minimum},
                                           fix='对照原 DOCX 恢复缺失对象；不能以勾选确认或制作方 PASS 代替正文内容。')
                canonical = ''.join(run.get('value', run.get('label', run.get('alt', '')))
                                    for unit in article['units'] for run in unit['text']['source'])
                normalized = re.sub(r'\s+', '', unicodedata.normalize('NFKC', canonical))
                missing_headings = [heading for heading in details.get('headings', [])
                                    if re.sub(r'\s+', '', unicodedata.normalize('NFKC', heading)) not in normalized]
                if missing_headings:
                    raise SourceCheckError('SOURCE_HEADING_MISSING', '原 DOCX 的章节标题未完整恢复。',
                                       path='article.json/units', source_locator={'source_id':source['id'], 'headings':missing_headings},
                                       fix='恢复该章节的完整正文和标题，保留稳定单元标识后重新检查。')
    for unit in article['units']:
        for location in unit['source_refs']:
            source = source_ids[location['source_id']]
            details = media[source['path']]
            page = location['page_index']
            if page is not None and (details['type'] != 'pdf' or page >= details['page_count']):
                raise SourceCheckError('SOURCE_PAGE', '内容单元指向不存在的实际来源页。', path='article.json',
                                   unit_id=unit['id'], source_locator=location)
    return warnings
