"""Optional article 1.1 reading aids; no OCR, inferred coordinates or rewriting math."""
from html import escape


def entries(notes):
    if notes.get('summary'):
        yield notes['summary']
    for key in ('symbols', 'steps', 'conditions'):
        yield from notes.get(key, [])


def validate(article, fail):
    sources = {s['id']: s for s in article['sources']}
    for unit in article['units']:
        if 'equation_original' in unit:
            if article['version'] not in {'1.1', '1.2'} or unit['kind'] not in {'equation', 'figure'}:
                fail('EQUATION_ORIGINAL', unit['id']+' original image requires article 1.1/1.2 and an equation/image unit')
            for ref in unit['equation_original']['source_refs']:
                source=sources.get(ref['source_id']);page=ref['page_index']
                if source is None or (page is not None and source['page_count'] is not None and page>=source['page_count']) or (ref['precision']=='page' and page is None):
                    fail('EQUATION_ORIGINAL_SOURCE', unit['id']+' invalid source reference for original image')
        if 'equation_notes' not in unit:
            continue
        uid = unit['id']
        if article['version'] not in {'1.1', '1.2'} or unit['kind'] not in {'equation', 'figure'}:
            fail('EQUATION_NOTES', uid+' equation_notes requires article 1.1/1.2 and an equation/image unit')
        for item in entries(unit['equation_notes']):
            if item['basis'] == 'source' and not item['source_refs']:
                fail('EQUATION_NOTE_SOURCE', uid+' a source statement needs an actual source reference')
            if 'symbol' in item:
                if item['basis'] != 'source' and item['unit'] is not None:
                    fail('EQUATION_NOTE_UNIT', uid+' only source-defined units may be supplied')
                if item['basis'] == 'unknown' and item['meaning_zh'] is not None:
                    fail('EQUATION_NOTE_UNKNOWN', uid+' unknown symbols must not contain invented definitions')
            for ref in item['source_refs']:
                source = sources.get(ref['source_id'])
                if source is None:
                    fail('EQUATION_NOTE_SOURCE', uid+' unknown source')
                page = ref['page_index']
                if (page is not None and source['page_count'] is not None and page >= source['page_count']) or (ref['precision']=='page' and page is None):
                    fail('EQUATION_NOTE_SOURCE', uid+' invalid source page')


def citation(item):
    label = {'source':'原文明示', 'explanation':'阅读解释', 'unknown':'原文未定义'}[item['basis']]
    refs = '；'.join(ref['locator']+(f'（文件第 {ref["page_index"]+1} 页）' if ref['page_index'] is not None else '') for ref in item['source_refs'])
    return '<small class="equation-note-basis">'+escape(label+(' · '+refs if refs else ''))+'</small>'


def validate_media(article, media, fail):
    sources={s['id']:s for s in article['sources']}
    for unit in article['units']:
        refs=list(unit.get('equation_original',{}).get('source_refs',[]))
        for item in entries(unit.get('equation_notes',{})):
            refs.extend(item['source_refs'])
        for ref in refs:
            item=media[sources[ref['source_id']]['path']]
            if item['type']=='pdf' and ref['page_index'] is not None and ref['page_index']>=len(item['index']['pages']):
                fail('EQUATION_NOTE_SOURCE',unit['id']+' reference exceeds actual PDF page count')


def render(notes, target):
    if not notes or not any(notes.values()):
        return ''
    content = []
    if notes.get('summary'):
        entry = notes['summary']
        content.append('<h4>这条公式在说什么</h4><p>'+escape(entry['zh'])+'</p>'+citation(entry))
    if notes.get('symbols'):
        rows = []
        for entry in notes['symbols']:
            context = '<small>'+escape(entry['context_zh'])+'</small>' if entry.get('context_zh') else ''
            meaning = entry['meaning_zh'] if entry['meaning_zh'] is not None else '原文未定义'
            unit = entry['unit'] if entry['unit'] is not None else '未提供'
            rows.append('<tr data-equation-symbol="'+escape(entry['symbol'],quote=True)+'"><th scope="row"><code>'+escape(entry['symbol'])+'</code>'+context+'</th><td>'+escape(meaning)+citation(entry)+'</td><td>'+escape(unit)+'</td></tr>')
        content.append('<div class="equation-symbol-scroll" tabindex="0" role="region" aria-label="公式符号表，可横向滚动"><table><caption>符号中文释义</caption><thead><tr><th scope="col">符号</th><th scope="col">含义与依据</th><th scope="col">原文单位</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div>')
    for key, title in [('steps','分项理解'), ('conditions','适用条件')]:
        if notes.get(key):
            content.append('<h4>'+title+'</h4><ul>'+''.join('<li>'+escape(entry['zh'])+citation(entry)+'</li>' for entry in notes[key])+'</ul>')
    return '<details class="equation-help" data-equation-for="'+escape(target,quote=True)+'" data-reader-control><summary>中文释义与符号表</summary><p class="equation-note-disclaimer">制作包提供的阅读辅助；原文明示与解释分别标注，未经网站学术复核。</p>'+''.join(content)+'</details>'


def render_original(original, target, url):
    location='；'.join(ref['locator']+(f'（文件第 {ref["page_index"]+1} 页）' if ref['page_index'] is not None else '') for ref in original['source_refs'])
    return '<details class="equation-original" data-equation-for="'+escape(target,quote=True)+'" data-reader-control><summary>原文公式裁图</summary><img src="'+escape(url,quote=True)+'" alt="原文公式裁图，制作包提供"><small>'+escape(location)+'</small></details>'
