"""Bounded reference-text heuristics; warnings are not proof of transcription quality.

Shared by the website and the distributed offline toolkit. No native parsing,
network requests, automatic correction, or trusting producer-reported PASS.
"""
import re

VERSION = '2026.10.23.1'
MAX_WARNINGS = 100
LATIN_WORD = re.compile(r'[A-Za-zÀ-ÖØ-öø-ÿ]+')
INITIALS = re.compile(r'\b(?:[A-Z]\.){1,6}')
BROKEN_URL = re.compile(r'\bh\s+t\s+t\s+p(?:\s+s)?\s*:', re.I)
PRIVATE_USE = re.compile('[\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]')
MESSAGES = {
    'SOURCE_LATIN_FRAGMENTATION': '参考文献出现大量连续短字母片段，可能存在跨行交错。请用独立抽取路径并对照原页逐条核对。',
    'SOURCE_URL_FRAGMENTATION': '参考文献中的网址疑似被拆成字母片段，请对照原页核对完整条目和 DOI。',
    'SOURCE_REPLACEMENT_CHARACTER': '参考文献含替换字符，可能存在缺字；请对照原页核对。',
    'SOURCE_PRIVATE_USE': '参考文献含私用区字符，可能缺少字体映射；请对照原页核对。',
}


def inspect_latin_reference(text):
    body = INITIALS.sub(' ', text)
    count = short = longest = run = 0
    for match in LATIN_WORD.finditer(body):
        count += 1
        if len(match.group()) <= 2:
            short += 1
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    rate = short / count if count else 0
    codes = []
    if count >= 25 and rate >= .55 and longest >= 12:
        codes.append('SOURCE_LATIN_FRAGMENTATION')
    if BROKEN_URL.search(text):
        codes.append('SOURCE_URL_FRAGMENTATION')
    if '\ufffd' in text:
        codes.append('SOURCE_REPLACEMENT_CHARACTER')
    if PRIVATE_USE.search(text):
        codes.append('SOURCE_PRIVATE_USE')
    return {'codes': codes, 'latin_tokens': count,
            'short_token_ratio': round(rate, 4), 'longest_short_token_run': longest}


def prose_segments(runs):
    """Keep subscripts and labels, but never score math/code as natural language."""
    parts = []
    for run in runs:
        if run['t'] in {'math', 'code'}:
            if parts:
                yield ''.join(parts)
                parts = []
        else:
            parts.append(run.get('value', run.get('label', '')))
    if parts:
        yield ''.join(parts)


def inspect_article(article, progress=None):
    references = [(index, unit) for index, unit in enumerate(article['units'])
                  if unit['kind'] == 'reference' and unit['provenance'] == 'source']
    warnings = []
    flagged = count = 0
    for done, (index, unit) in enumerate(references, 1):
        codes = set()
        for text in prose_segments(unit['text']['source']):
            codes.update(inspect_latin_reference(text)['codes'])
        if codes:
            flagged += 1
        pages = sorted({loc['page_index'] + 1 for loc in unit['source_refs']
                        if type(loc.get('page_index')) is int and loc['page_index'] >= 0})
        for code in sorted(codes):
            count += 1
            if len(warnings) < MAX_WARNINGS:
                warnings.append({'code': code, 'severity': 'warning', 'unit_id': unit['id'],
                                 'path': f'article.json/units/{index}/text/source',
                                 'source_locator': unit['source_refs'], 'page_numbers': pages,
                                 'message': MESSAGES[code],
                                 'suggested_fix': '以完整条目核对有序文本，保留上下标、数字 DOI 续行和跨页内容；不要自动拼接散字。'})
        if progress:
            progress(done, len(references))
    if count > len(warnings):
        warnings.append({'code': 'SOURCE_REFERENCE_WARNING_LIMIT', 'severity': 'warning',
                         'unit_id': None, 'message': f'参考文献共有 {count} 条告警，仅展开前 {MAX_WARNINGS} 条；请核对全部疑点。'})
    return {'version': VERSION, 'status': 'review_required' if flagged else ('no_flags' if references else 'not_applicable'),
            'references_checked': len(references), 'flagged_units': flagged,
            'warning_count': count, 'warnings': warnings,
            'scope': 'reference prose heuristics only; no_flags is not source accuracy or academic review'}
