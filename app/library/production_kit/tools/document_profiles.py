"""Content profiles and optional page terminology, shared by site and offline kit.

Terms are editorial reading aids, never source units or PDF alignment text.
"""
from html import escape
import re
import unicodedata

VERSION = '1.5.0-material-profiles'
LABELS = {'paper': '论文', 'specification': '规范', 'software_manual': '软件说明手册', 'other': '其它文章'}
INSTRUCTIONS = {
    'paper': '保留原文、图表、公式和参考文献，逐段核对来源。',
    'specification': '保留条款编号和约束语义，按原文页整理关键词。',
    'software_manual': '保留软件版本、菜单路径、命令、参数和操作顺序，将截图放在对应步骤旁。',
    'other': '按原有标题和段落整理正文，保留署名、配图及来源链接。',
}


def document_type(value='paper'):
    if not isinstance(value, str) or value not in LABELS:
        raise ValueError('请选择有效的文档任务包类型。')
    return value


def profile(value='paper'):
    value = document_type(value)
    return {'document_type': value, 'label': LABELS[value],
            'instructions': INSTRUCTIONS[value],
            'rules': 'rules/SPECIFICATION_TRANSLATION.md' if value == 'specification' else 'rules/OCR_TRANSLATION.md',
            'page_terms_recommended': [3, 8] if value == 'specification' else None,
            'recommendation_is_limit': False}


def normalized(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()


def page_source(article):
    primary = next(s for s in article['sources'] if s['role'] == 'primary')
    if primary['media_type'] == 'application/pdf':
        return primary
    return next((s for s in article['sources'] if s['media_type'] == 'application/pdf'
                 and s['role'] == 'derived_preview' and s['derived_from'] == primary['id']), None)


def text_fields(unit):
    yield unit['text']
    for cell in unit.get('table', {}).get('cells', []):
        yield cell['text']


def validate(article, fail):
    kind = article.get('document_type', 'paper')
    if kind != 'specification':
        return
    source = page_source(article)
    if source is None:
        fail('SPEC_PAGES', '规范逐页关键词需要原 PDF，或可核对页码的 DOCX 派生预览 PDF。')
    page_units = {}
    for unit in article['units']:
        if unit['provenance'] != 'source':
            continue
        pages = {ref['page_index'] for ref in unit['source_refs']
                 if ref['source_id'] == source['id'] and ref['page_index'] is not None}
        for page in pages:
            page_units.setdefault(page, []).append(unit)
    if not page_units:
        fail('SPEC_PAGES', '规范正文需要可核对的 PDF 来源页，不能用无页码的来源替代逐页术语。')
    cached = {}
    for units in page_units.values():
        for unit in units:
            if unit['id'] in cached:
                continue
            fields = list(text_fields(unit))
            src = normalized(' '.join(r.get('value', r.get('label', '')) for t in fields for r in t['source']))
            runs = [r for t in fields for r in (t['zh'] if article['mode'] == 'translated' else t['source']) or []]
            target = normalized(' '.join(r.get('value', r.get('label', '')) for r in runs))
            strong = [normalized(r['value']) for r in runs if r['t'] == 'strong']
            cached[unit['id']] = (src, target, strong)
    seen, terminology, work = set(), {}, 0
    for row in article['page_keywords']:
        page = row['page_index']
        if row['source_id'] != source['id'] or page in seen or page not in page_units:
            fail('SPEC_PAGE_REF', '逐页关键词须指向实际正文的原文页，且每页只有一份记录。')
        seen.add(page)
        units = page_units[page]
        if row['after_unit'] != units[-1]['id']:
            fail('SPEC_PAGE_ANCHOR', '第 '+str(page+1)+' 页关键词须放在该页最后一个来源内容单元之后。')
        contexts = [cached[u['id']] for u in units]
        work += sum(len(src)+len(zh)+sum(map(len, strong)) for src, zh, strong in contexts)
        if work > 64*1024**2:
            fail('SPEC_LIMIT', '关键词来源核对工作量超限，请修正过度重复的跨页来源。')
        source_text = ''.join(c[0] for c in contexts)
        target_text = ''.join(c[1] for c in contexts)
        strong_text = [text for c in contexts for text in c[2]]
        local = set()
        for term in row['terms']:
            src, zh = normalized(term['source']), normalized(term['zh'])
            if not src or not zh or src in local:
                fail('SPEC_TERM', '逐页关键词不能为空或在同一页重复；不同页允许重复。')
            local.add(src)
            if src not in source_text or zh not in target_text:
                fail('SPEC_TERM_TEXT', '第 '+str(page+1)+' 页关键词应来自该页原文，译名应在该页中文正文出现。')
            if not any(zh in value for value in strong_text):
                fail('SPEC_TERM_EMPHASIS', '第 '+str(page+1)+' 页选中的中文关键词须至少一处使用 strong 行内标记突出。')
            if src in terminology and terminology[src] != zh:
                fail('SPEC_TERM_CONSISTENCY', '同一原文关键词的中文译名不一致；请核对并统一术语。')
            terminology[src] = zh
    if seen != set(page_units):
        fail('SPEC_PAGE_COVERAGE', '每个已恢复的原文页须有关键词记录；没有重要词可用 terms=[]，不要凑词。')


def validate_manifest(article, manifest, fail):
    if manifest.get('document_type', 'paper') != article.get('document_type', 'paper'):
        fail('DOCUMENT_TYPE', 'manifest.json 与 article.json 的包类型不一致。')


def by_anchor(article):
    result = {}
    for row in article.get('page_keywords', []):
        result.setdefault(row['after_unit'], []).append(row)
    for rows in result.values():
        rows.sort(key=lambda row: row['page_index'])
    return result


def render(row, source_language='en'):
    if not row['terms']:
        return ''
    # Intentionally outside data-unit/data-standard-id: these are editorial aids,
    # not new paragraphs to count as source coverage or attach PDF text offsets to.
    title = '原文第 '+str(row['page_index']+1)+' 页 · 关键词'
    cells = ''.join('<tr><td lang="'+escape(source_language, quote=True)+'" dir="auto">'+escape(t['source'])+
                    '</td><td lang="zh">'+escape(t['zh'])+'</td></tr>' for t in row['terms'])
    return ('<aside class="page-keywords" data-reading-aid="page-keywords" aria-label="'+escape(title, quote=True)+'">'
            '<table><caption>'+escape(title)+' · 中文术语对照</caption>'
            '<thead><tr><th scope="col">原文关键词</th><th scope="col">中文译名</th></tr></thead>'
            '<tbody>'+cells+'</tbody></table></aside>')
