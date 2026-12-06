"""Trusted article-1.0 rendering and immutable, language-aware representations."""
from __future__ import annotations

from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import shutil

from bs4 import BeautifulSoup
from .logical_text import NORMALIZATION, normalize, normalized_map, occurrences, text_hash
from .pdf_index import quads_for
from .production_kit.tools.gareader_toolkit import mathml
from .production_kit.tools import equation_notes, document_profiles
from .result_packages import sha_file
from .revisions import element_text


def dump(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


def language_label(language):
    primary = language.lower().split('-')[0]
    return {'zh': '中文', 'en': '英文', 'ja': '日文', 'de': '德文', 'fr': '法文',
            'es': '西班牙文', 'ar': '阿拉伯文', 'ru': '俄文', 'ko': '韩文',
            'pt': '葡萄牙文', 'he': '希伯来文'}.get(primary, f'原文（{language}）')


def source_details(sources):
    """Presentation names derive from source relationships, never a guessed role."""
    index = {source['id']:source for source in sources}
    items = []
    for source in sources:
        parent = index.get(source['derived_from'])
        label = '原版 PDF'
        if source['media_type'] != 'application/pdf':
            label = '原始 DOCX'
        elif parent and parent['media_type'].endswith('wordprocessingml.document'):
            label = 'Word 版式预览'
        elif source['role'] == 'ocr_derivative':
            label = 'OCR 派生 PDF'
        elif source['derived_from']:
            label = '派生 PDF'
        items.append({**source, 'display_name':Path(source['path']).name, 'display_label':label})
    return items


def inline(runs):
    parts = []
    for run in runs:
        kind = run['t']
        if kind == 'text':
            parts.append(html.escape(run['value']))
        elif kind in {'strong', 'em', 'sup', 'sub', 'code'}:
            parts.append(f'<{kind}>{html.escape(run["value"])}</{kind}>')
        elif kind == 'math':
            parts.append(mathml(run['mathml']))
        elif kind == 'xref':
            parts.append(f'<a href="#u-{run["target"]}">{html.escape(run["label"])}</a>')
        elif kind == 'link':
            parts.append(f'<a href="{html.escape(run["url"], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(run["label"])}</a>')
    return ''.join(parts)


def render_body(article):
    translated = article['mode'] == 'translated'
    source_language = article['source_language']
    navigation = {'sections': [], 'figures': [], 'tables': [], 'equations': []}

    def paired(text, tag='p', cell=False):
        def side(runs, view, language):
            return f'<div class="{view}" lang="{html.escape(language, quote=True)}" dir="auto" data-view-language="{view}"><{tag}>{inline(runs)}</{tag}></div>'
        source = side(text['source'], 'en' if translated else 'zh', source_language)
        target = side(text['zh'], 'zh', 'zh') if translated and text['zh'] is not None else ''
        return f'<div class="pair{" cell-pair" if cell else ""}">{source}{target}</div>'

    title = article['title']['zh'] or article['title']['source']
    pieces = ['<main class="standard-paper">']
    if article.get('document_type') == 'specification':
        pieces.append('<p class="standard-notice">规范译文 · 关键词对照不替代原文条款</p>')
    if article['is_demo']:
        pieces.append('<p class="standard-notice">原创格式示例 · 非已发表论文 · 数值为演示定义</p>')
    if article['scope']['kind'] == 'explicit_partial':
        pieces.append('<p class="standard-notice">仅包含指定范围：'+html.escape(article['scope']['description'])+'</p>')
    pieces.append('<header class="standard-title"><h1>'+html.escape(title)+'</h1>')
    if translated:
        pieces.append(f'<p lang="{html.escape(source_language, quote=True)}" dir="auto">'+html.escape(article['title']['source'])+'</p>')
    pieces.append('<p class="muted">'+html.escape('、'.join(article['authors']))+'</p></header>')
    classes = {
        'heading': 'heading', 'paragraph': 'paragraph', 'list_item': 'item',
        'figure': 'shared-figure', 'table': 'shared-table', 'equation': 'equation',
        'note': 'standard-note', 'reference': 'reference', 'footnote': 'standard-footnote',
    }
    page_terms = document_profiles.by_anchor(article)
    for unit in article['units']:
        kind, uid = unit['kind'], 'u-'+unit['id']
        content = ''
        if kind == 'heading':
            content = paired(unit['text'], 'h'+str(min(unit['level']+1, 6)))
            text = BeautifulSoup(inline(unit['text']['zh'] or unit['text']['source']), 'html.parser').get_text()
            navigation['sections'].append({'id': uid, 'label': text, 'level': unit['level']})
        elif kind == 'figure':
            path = unit['asset']['path']
            content = f'<figure><img src="@@FILE:{html.escape(path, quote=True)}@@" alt="{html.escape(unit["asset"]["alt"], quote=True)}"><figcaption>{paired(unit["text"])}</figcaption></figure>'
        elif kind == 'equation':
            content = '<div class="standard-equation">'+mathml(unit['math']['mathml'])+'<span>'+html.escape(unit.get('label', ''))+'</span></div>'+paired(unit['text'])
        elif kind == 'table':
            rows = []
            by_row = {}
            for cell in unit['table']['cells']:
                by_row.setdefault(cell['row'], []).append(cell)
            for row in range(unit['table']['rows']):
                cells = []
                for cell in sorted(by_row.get(row, []), key=lambda c: c['col']):
                    tag = 'th' if cell['header'] else 'td'
                    cells.append(f'<{tag} rowspan="{cell["rowspan"]}" colspan="{cell["colspan"]}">'+paired(cell['text'], cell=True)+f'</{tag}>')
                rows.append('<tr>'+''.join(cells)+'</tr>')
            content = paired(unit['text'])+'<div class="table-viewport"><table>'+''.join(rows)+'</table></div>'
        else:
            content = paired(unit['text'])
        if kind in {'figure', 'table', 'equation'}:
            label = BeautifulSoup(inline(unit['text']['zh'] or unit['text']['source']), 'html.parser').get_text()
            navigation[{'figure':'figures', 'table':'tables', 'equation':'equations'}[kind]].append({'id':uid, 'label':label})
        editorial = '<p class="standard-notice">编者说明</p>' if unit['provenance'] == 'editorial' else ''
        source = html.escape('；'.join(ref['locator'] for ref in unit['source_refs']))
        pieces.append(f'<section id="{uid}" class="standard-unit {classes[kind]}" data-standard-id="{unit["id"]}">{editorial}{content}<small class="source">{source}</small></section>')
        if unit.get('equation_notes'):
            pieces.append(equation_notes.render(unit['equation_notes'], uid))
        if unit.get('equation_original'):
            pieces.append(equation_notes.render_original(unit['equation_original'],uid,'@@FILE:'+unit['equation_original']['path']+'@@'))
        pieces.extend(document_profiles.render(row, source_language) for row in page_terms.get(unit['id'], []))
    pieces.append('</main>')
    return ''.join(pieces), navigation


def choose_pdf(article):
    primary = next(source for source in article['sources'] if source['role'] == 'primary')
    selected = primary if primary['media_type'] == 'application/pdf' else next(
        (source for source in article['sources'] if source['role'] == 'derived_preview'
         and source['media_type'] == 'application/pdf' and source['derived_from'] == primary['id']), None)
    if selected is None:
        return None, '原版 PDF'
    parents = {source['id']: source for source in article['sources']}
    parent = parents.get(selected['derived_from'])
    if parent and parent['media_type'].endswith('wordprocessingml.document'):
        return selected, 'Word 版式预览'
    if selected['role'] == 'ocr_derivative':
        return selected, 'OCR 派生 PDF'
    return selected, '原版 PDF'


def build_snapshot(folder, checked, revision_id):
    """Use only validated JSON/media and the fixed renderer, never supplied HTML."""
    folder = Path(folder)
    article = checked['article']
    body, nav = render_body(article)
    (folder/'body.html').write_text(body, encoding='utf-8')
    dump(folder/'nav.json', nav)
    pdf_source, pdf_label = choose_pdf(article)
    pdf = {'schema_version': 1, 'pages': [], 'status': 'absent', 'pdf_sha256': ''}
    if pdf_source:
        pdf = checked['media'][pdf_source['path']]['index']
        shutil.copyfile(folder/pdf_source['path'], folder/'original.pdf')
        dump(folder/'pdf-index.json', pdf)
    soup = BeautifulSoup(body, 'html.parser')
    units, representations = {}, {}
    original = {u['id']: u for u in article['units']}
    for order, element in enumerate(soup.select('.standard-unit')):
        uid = element['id']
        item = original[element['data-standard-id']]
        kind = {'equation': 'formula', 'list_item': 'paragraph', 'footnote': 'note'}.get(item['kind'], item['kind'])
        element['data-unit'], element['data-kind'] = uid, kind
        fingerprint = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if 'asset' in item:
            fingerprint += sha_file(folder/item['asset']['path'])
        unit = {
            'id': uid, 'article_unit_id': item['id'], 'alignment_group_id': uid, 'kind': kind,
            'label': normalize(element_text(element))[:100], 'order': order,
            'representations': [], 'origin': 'validated-article-'+article['version'],
            'fingerprint': text_hash(fingerprint), 'source_hint': item['source_refs'],
            'pdf': {'precision': 'unmapped', 'method': 'none', 'reason': '未确认当前载体的来源位置。'},
        }
        for side in element.select('.pair > [data-view-language]'):
            language, view = side['lang'], side['data-view-language']
            count = sum(representations[r]['language'] == language for r in unit['representations'])
            rid = f'{uid}::{language}::{count}'
            raw = element_text(side)
            text, reverse = normalized_map(raw)
            if not text:
                continue
            offset, math_intervals = 0, []
            for string in side.strings:
                if any(parent.name in {'annotation', 'script', 'style'} for parent in string.parents):
                    continue
                length = len(str(string))
                if any(parent.name == 'math' for parent in string.parents):
                    math_intervals.append((offset, offset+length))
                offset += length
            ranges = []
            for index, (start, end) in enumerate(reverse):
                if any(start < right and end > left for left, right in math_intervals):
                    if ranges and ranges[-1][1] == index:
                        ranges[-1][1] += 1
                    else:
                        ranges.append([index, index+1])
            side['data-representation'], side['data-rep-language'] = rid, language
            side['data-rep-view'] = view
            representations[rid] = {
                'id': rid, 'unit_id': uid, 'language': language, 'view': view,
                'raw_text': raw, 'text': text, 'text_hash': text_hash(text),
                'normalization_version': NORMALIZATION, 'contains_math': bool(math_intervals),
                'math_ranges': ranges,
            }
            unit['representations'].append(rid)
        units[uid] = unit

    pages = pdf['pages']
    offsets, combined = [], ''
    for page in pages:
        offsets.append(len(combined))
        combined += page['text']+' '
    for unit in units.values():
        matched = []
        item = original[unit['article_unit_id']]
        if item['provenance'] == 'editorial':
            continue
        for rid in unit['representations']:
            rep = representations[rid]
            if rep['language'] != article['source_language'] or len(rep['text']) < 12:
                continue
            hits = occurrences(combined, rep['text'])
            if len(hits) != 1:
                continue
            start, end = hits[0], hits[0]+len(rep['text'])
            fragments = []
            for page, offset in zip(pages, offsets):
                lo, hi = max(start, offset)-offset, min(end, offset+len(page['text']))-offset
                if lo < hi:
                    fragments.append({'page_index': page['page_index'], 'start': lo, 'end': hi,
                                      'quads': quads_for(page, lo, hi)})
            rep['pdf'] = {'precision': 'exact', 'method': 'unique-source-text', 'fragments': fragments,
                          'global_start': start}
            matched.extend(fragments)
        if matched:
            unit['pdf'] = {'precision': 'block', 'method': 'unique-source-representation',
                           'fragments': matched, 'reason': '原文文字与该 PDF 唯一匹配；译文仅按内容单元对应。'}
        elif pdf_source:
            hints = sorted({ref['page_index'] for ref in item['source_refs']
                            if ref['source_id'] == pdf_source['id'] and ref['page_index'] is not None})
            if hints:
                unit['pdf'] = {'precision': 'page', 'method': 'declared-source-page',
                               'pages': hints, 'reason': '制作记录注明的来源页，未确认词语位置。'}
    mode = article['mode']
    view_languages = {'en': article['source_language'], 'zh': 'zh'} if mode == 'translated' else {'zh': article['source_language']}
    manifest = {
        'schema_version': 1, 'normalization_version': NORMALIZATION, 'offset_unit': 'unicode_code_point',
        'revision_id': str(revision_id), 'content_format': 'gareader.article-1.0',
        'content_mode': mode, 'source_language': article['source_language'],
        'document_type': article.get('document_type', 'paper'),
        'view_languages': view_languages, 'source_label': language_label(article['source_language']),
        'pdf_label': pdf_label, 'pdf_source': pdf_source, 'sources': article['sources'],
        'is_demo': article['is_demo'], 'scope': article['scope'],
        'content_hash': sha_file(folder/'body.html'), 'raw_hash': sha_file(folder/'article.json'),
        'pdf_sha256': pdf.get('pdf_sha256', ''), 'units': units, 'representations': representations,
        'map_validation': [], 'download_files': sorted(checked['package_hashes']),
        'pdf': {'status': pdf['status'], 'extractor_version': pdf.get('extractor_version', ''),
                'coordinate_system': 'pdf-user-space', 'pages': [
                    {k: p[k] for k in ['page_index', 'page_label', 'view_box', 'rotation', 'text_hash']}
                    for p in pages]},
        'coverage': dict(Counter(unit['pdf']['precision'] for unit in units.values())),
    }
    manifest['coverage']['total_units'] = len(units)
    manifest['coverage']['exact_representations'] = sum(rep.get('pdf', {}).get('precision') == 'exact' for rep in representations.values())
    (folder/'reader.html').write_text(str(soup), encoding='utf-8')
    manifest['reader_sha256'] = sha_file(folder/'reader.html')
    manifest['pdf_index_sha256'] = sha_file(folder/'pdf-index.json') if pdf_source else ''
    dump(folder/'alignment.json', {'schema_version': 1, 'revision_id': str(revision_id),
                                  'pdf_sha256': manifest['pdf_sha256'], 'coverage': manifest['coverage'],
                                  'units': {key: unit['pdf'] for key, unit in units.items()}})
    dump(folder/'validation.json', {'format': 'gareader.server-check', 'version': '1.0',
                                   'content_identity': checked['content_identity'],
                                   'document_type': article.get('document_type', 'paper'),
                                   'warnings': checked['warnings'], 'scope': '结构与来源文件检查，不代表人工学术审核',
                                   'counts': dict(Counter(u['kind'] for u in article['units']))})
    manifest['assets'] = {p.relative_to(folder).as_posix(): sha_file(p)
                          for p in sorted(folder.rglob('*')) if p.is_file() and p.name != 'representation-manifest.json'}
    dump(folder/'representation-manifest.json', manifest)
    return manifest


def render_snapshot_body(folder, resource_url):
    body = (Path(folder)/'reader.html').read_text(encoding='utf-8')
    import re
    return re.sub(r'@@FILE:([^@]+)@@', lambda match: html.escape(resource_url(html.unescape(match[1])), quote=True), body)
