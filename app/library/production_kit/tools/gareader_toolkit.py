#!/usr/bin/env python3
"""GAReader 1.0 offline reference builder, validator and packer.
Production services must add authenticated staging, streaming budgets and sandboxed
PDF/Office parsing. This program never runs scripts from a result package.
"""
from __future__ import annotations
import argparse, base64, hashlib, html, json, re, stat, sys, unicodedata, zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]
MAX_TOTAL=600*1024*1024
MAX_MEMBER=150*1024*1024
MAX_FILES=2000
RESERVED={'con','prn','aux','nul',*(f'com{i}' for i in range(1,10)),*(f'lpt{i}' for i in range(1,10))}
MATH_TAGS={'math','mrow','mi','mn','mo','ms','mtext','mspace','mfrac','msqrt','mroot','msup','msub','msubsup','mover','munder','munderover','mtable','mtr','mtd','mfenced','menclose','mpadded','mphantom','mmultiscripts','mprescripts','none','semantics','annotation'}
MATH_ATTRS={'display','mathvariant','mathsize','stretchy','fence','separator','form','accent','accentunder','columnalign','rowalign','columnspacing','rowspacing','columnspan','rowspan','linethickness','notation','width','height','depth','lspace','rspace','open','close','separators','encoding'}
class Invalid(ValueError): pass

# Support both package import on the server and the shipped standalone CLI.
if __package__:
    from . import source_checks, offline_sources, reference_integrity, equation_notes, document_profiles
else:
    sys.path.insert(0, str(ROOT))
    from tools import source_checks, offline_sources, reference_integrity, equation_notes, document_profiles

def validate_native(files, article, report):
    try:
        media = offline_sources.inspect_files(files)
    except offline_sources.SourceInspectionError as error:
        raise Invalid(str(error)) from error
    warnings = source_checks.validate_sources(article, report, media)
    equation_notes.validate_media(article, media, fail)
    return {'status': 'pass', 'warnings': warnings,
            'pdf_review_pages': {name: info['ocr_review_pages'] for name, info in media.items() if info['type'] == 'pdf'}}


def sha(data:bytes)->str:return hashlib.sha256(data).hexdigest()
def fail(code:str,message:str)->None:raise Invalid(f'{code}: {message}')
def safe_path(name:str)->str:
    if not isinstance(name,str) or not name or len(name)>240:fail('PKG_PATH','empty or long path')
    if '\\' in name or ':' in name or name.startswith('/') or any(ord(c)<32 or ord(c)==127 for c in name):fail('PKG_PATH',name)
    p=PurePosixPath(name)
    if len(p.parts)>8 or str(p)!=name:fail('PKG_PATH',name)
    for part in p.parts:
        if part in {'.','..'} or part.rstrip(' .')!=part or part.split('.')[0].casefold() in RESERVED:fail('PKG_PATH',name)
    return unicodedata.normalize('NFKC',name).casefold()

def strict_json(data:bytes,name:str):
    if len(data)>50*1024*1024:fail('FMT_LIMIT',name)
    def pairs(values):
        out={}
        for k,v in values:
            if k in out:fail('JSON_DUPLICATE',name+': '+k)
            out[k]=v
        return out
    try:return json.loads(data.decode('utf-8-sig'),object_pairs_hook=pairs,parse_constant=lambda _:fail('JSON_NUMBER',name))
    except (UnicodeError,json.JSONDecodeError,RecursionError) as e:fail('JSON_INVALID',name+': '+str(e))

def schema_check(data,name):
    try:from jsonschema import Draft202012Validator
    except ImportError:fail('DEPENDENCY','Install toolkit/requirements.txt in an isolated Python environment.')
    schema=strict_json((ROOT/'schemas'/name).read_bytes(),name)
    errors=sorted(Draft202012Validator(schema).iter_errors(data),key=lambda e:str(list(e.path)))
    if errors:
        e=errors[0];fail('SCHEMA',f'{name} /'+ '/'.join(map(str,e.path))+': '+e.message)

def allowed(name):
    if name in {'manifest.json','article.json','preview.html','preview.css','quality/report.json'}:return True
    if name.startswith('assets/') and Path(name).suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:return True
    if name.startswith('sources/') and Path(name).suffix.lower() in {'.pdf','.docx'}:return True
    return False

def load_files(path:Path):
    files={};seen=set();total=0
    if path.is_dir():
        items=sorted(path.rglob('*'))
        for p in items:
            if p.is_symlink():fail('PKG_SYMLINK',str(p))
            if p.is_dir():continue
            n=p.relative_to(path).as_posix();key=safe_path(n)
            if key in seen:fail('PKG_DUPLICATE',n)
            seen.add(key)
            if not allowed(n):fail('PKG_FILE',n)
            size=p.stat().st_size;total+=size
            if size>MAX_MEMBER or total>MAX_TOTAL or len(files)>=MAX_FILES:fail('PKG_LIMIT',n)
            files[n]=p.read_bytes()
    else:
        if path.stat().st_size>200*1024*1024:fail('PKG_LIMIT','compressed package exceeds 200 MiB')
        try:
            with zipfile.ZipFile(path) as z:
                if len(z.infolist())>MAX_FILES:fail('PKG_LIMIT','too many entries')
                for info in z.infolist():
                    if info.is_dir():fail('PKG_DIRECTORY','omit explicit directory entries: '+info.filename)
                    n=info.filename;key=safe_path(n)
                    if key in seen:fail('PKG_DUPLICATE',n)
                    seen.add(key)
                    mode=(info.external_attr>>16)&0xFFFF;kind=stat.S_IFMT(mode)
                    if kind not in {0,stat.S_IFREG}:fail('PKG_SYMLINK',n)
                    if info.flag_bits&1:fail('PKG_ENCRYPTED',n)
                    if info.compress_type not in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED}:fail('PKG_COMPRESSION',n)
                    if not allowed(n):fail('PKG_FILE',n)
                    total+=info.file_size
                    if info.file_size>MAX_MEMBER or total>MAX_TOTAL:fail('PKG_LIMIT',n)
                    with z.open(info) as f:
                        chunks=[];read=0
                        while True:
                            chunk=f.read(1024*1024)
                            if not chunk:break
                            read+=len(chunk)
                            if read>info.file_size or read>MAX_MEMBER:fail('PKG_LIMIT',n)
                            chunks.append(chunk)
                    files[n]=b''.join(chunks)
                    if len(files[n])!=info.file_size:fail('PKG_SIZE',n)
        except (zipfile.BadZipFile,NotImplementedError,RuntimeError) as e:fail('PKG_ZIP',str(e))
    return files

def mathml(value):
    if len(value.encode('utf-8'))>128*1024:fail('MATH_LIMIT','one formula exceeds 128 KiB')
    if re.search(r'<!|<\?',value):fail('MATH_UNSAFE','DTD, entity declarations and processing instructions prohibited')
    try:root=ET.fromstring(value)
    except ET.ParseError as e:fail('MATH_PARSE',str(e))
    if root.tag.split('}')[-1]!='math':fail('MATH_ROOT','math root required')
    stack=[(root,1)];count=0
    while stack:
        element,depth=stack.pop();count+=1
        if count>5000 or depth>64:fail('MATH_LIMIT','formula structure exceeds safe limits')
        stack.extend((child,depth+1) for child in element)
    for el in root.iter():
        if el.tag.startswith('{') and not el.tag.startswith('{http://www.w3.org/1998/Math/MathML}'):fail('MATH_UNSAFE',el.tag)
        if el.tag.split('}')[-1] not in MATH_TAGS:fail('MATH_UNSAFE',el.tag)
        for key,val in el.attrib.items():
            if key not in MATH_ATTRS or re.search(r'url\s*\(|javascript:|data:',val,re.I):fail('MATH_UNSAFE',key)
    return value

def all_texts(u):
    yield u['text']
    if 'table' in u:
        for c in u['table']['cells']:yield c['text']

def validate_content(files):
    if 'article.json' not in files or 'quality/report.json' not in files:fail('PKG_REQUIRED','article.json and quality/report.json are required')
    a=strict_json(files['article.json'],'article.json');q=strict_json(files['quality/report.json'],'quality/report.json')
    schema_check(a,'article.schema.json');schema_check(q,'report.schema.json')
    if q['document_key']!=a['document_key']:fail('REPORT_ID','document_key mismatch')
    if q['coverage']['scope']!=a['scope']['kind']:fail('SCOPE_MISMATCH','report scope does not match article')
    if q['production']['human_review']=='performed_with_record' and not q['production']['review_record']:fail('REVIEW_RECORD','missing review record')
    if any(c['status']=='fail' for c in q['checks']) or any(i['severity']=='blocker' for i in q['issues']):fail('QUALITY_BLOCKER','failed check or unresolved blocker')
    zh=a['source_language'].lower().split('-')[0]=='zh'
    if a['mode']=='zh_original' and not zh:fail('LANGUAGE','zh_original must have Chinese source')
    if a['mode']=='translated' and (not a['title']['zh'] or zh):fail('LANGUAGE','translated requires non-Chinese source and Chinese title')
    if a['mode']=='zh_original' and a['title']['zh'] is not None:fail('LANGUAGE','do not duplicate Chinese title as a translation')
    if a['mode']=='translated' and q['production']['translation_status']!='performed':fail('TRANSLATION','translation not completed')
    srcs={s['id']:s for s in a['sources']}
    if len(srcs)!=len(a['sources']) or sum(s['role']=='primary' for s in a['sources'])!=1:fail('SOURCE_ID','source ids unique; exactly one primary')
    for s in srcs.values():
        safe_path(s['path'])
        data=files.get(s['path'])
        if data is None or sha(data)!=s['sha256']:fail('SOURCE_HASH',s['path'])
        if s['derived_from'] is not None and (s['derived_from'] not in srcs or s['derived_from']==s['id']):fail('SOURCE_PARENT',s['id'])
        if s['media_type']=='application/pdf' and (not s['path'].endswith('.pdf') or not data.startswith(b'%PDF-')):fail('SOURCE_TYPE',s['path'])
        if s['media_type'].endswith('wordprocessingml.document') and (not s['path'].endswith('.docx') or not data.startswith(b'PK')):fail('SOURCE_TYPE',s['path'])
    for s in srcs.values():
        seen=set();cursor=s
        while cursor['derived_from'] is not None:
            if cursor['id'] in seen:fail('SOURCE_CYCLE',s['id'])
            seen.add(cursor['id']);cursor=srcs[cursor['derived_from']]
    ids={u['id'] for u in a['units']}
    if len(ids)!=len(a['units']):fail('UNIT_DUPLICATE','unit id repeated')
    referenced={s['path'] for s in srcs.values()}
    for u in a['units']:
        uid=u['id'];kind=u['kind']
        if u['provenance']=='source' and not u['source_refs']:fail('SOURCE_REF',uid)
        if kind=='heading' and 'level' not in u:fail('HEADING_LEVEL',uid)
        needed={'figure':'asset','table':'table','equation':'math'}.get(kind)
        if needed and needed not in u:fail('UNIT_OBJECT',uid)
        for key,expected in [('asset','figure'),('table','table'),('math','equation')]:
            if key in u and kind!=expected:fail('UNIT_OBJECT',uid+': '+key)
        for loc in u['source_refs']:
            src=srcs.get(loc['source_id'])
            if src is None:fail('SOURCE_REF',uid)
            pi=loc['page_index']
            if pi is not None and src['page_count'] is not None and pi>=src['page_count']:fail('SOURCE_PAGE',uid)
            if loc['precision']=='page' and pi is None:fail('SOURCE_PAGE',uid)
        for t in all_texts(u):
            if a['mode']=='zh_original' and t['zh'] is not None:fail('LANGUAGE_DUPLICATE',uid)
            if a['mode']=='translated' and t['zh'] is None and kind!='reference':fail('MISSING_TRANSLATION',uid)
            for runs in [t['source'],t['zh'] or []]:
                for r in runs:
                    if r['t']=='xref' and r['target'] not in ids:fail('XREF',uid+' -> '+r['target'])
                    if r['t']=='link' and (urlsplit(r['url']).scheme not in {'http','https'} or not urlsplit(r['url']).netloc):fail('LINK',uid)
                    if r['t']=='math':mathml(r['mathml'])
                    if r['t'] in {'text','strong','em','sup','sub','code'} and ('【待替换】' in r['value'] or '{{TODO}}' in r['value']):fail('TEMPLATE',uid)
        if 'asset' in u:
            p=u['asset']['path'];safe_path(p)
            if not p.startswith('assets/') or p not in files:fail('ASSET',uid)
            referenced.add(p)
        if 'equation_original' in u:
            p=u['equation_original']['path'];safe_path(p)
            if not p.startswith('assets/') or p not in files or Path(p).suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}:fail('EQUATION_ORIGINAL',uid)
            referenced.add(p)
        if 'math' in u:mathml(u['math']['mathml'])
        if 'table' in u:
            t=u['table'];slots=set()
            if t['rows']*t['cols']>100000:fail('TABLE_LIMIT',uid)
            for c in t['cells']:
                for rr in range(c['row'],c['row']+c['rowspan']):
                    for cc in range(c['col'],c['col']+c['colspan']):
                        if rr>=t['rows'] or cc>=t['cols'] or (rr,cc) in slots:fail('TABLE_GRID',uid)
                        slots.add((rr,cc))
            if len(slots)!=t['rows']*t['cols']:fail('TABLE_GAP',uid)
    for p in files:
        if p.startswith(('assets/','sources/')) and p not in referenced:fail('UNDECLARED_RESOURCE',p)
    for issue in q['issues']:
        if issue['unit_id'] is not None and issue['unit_id'] not in ids:fail('ISSUE_UNIT',issue['unit_id'])
    equation_notes.validate(a, fail)
    document_profiles.validate(a, fail)
    return a,q

def check_preview(data):
    class PreviewParser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag in {'script','iframe','object','embed','base','form','svg'}:
                fail('PREVIEW_UNSAFE',tag)
            for key,value in attrs:
                value=value or ''
                if key.lower().startswith('on') or key in {'srcdoc','http-equiv'}:
                    fail('PREVIEW_UNSAFE',key)
                if key in {'href','src'} and value.strip().lower().startswith(('javascript:','file:','vbscript:')):
                    fail('PREVIEW_UNSAFE',key)
                if key=='src' and not value.startswith('data:image/'):
                    fail('PREVIEW_UNSAFE','automatic external/local loading is not allowed in preview')
        handle_startendtag=handle_starttag
    PreviewParser().feed(data.decode('utf-8'))

def validate(path):
    files=load_files(path)
    if 'manifest.json' not in files:fail('PKG_REQUIRED','manifest.json missing; this may be a task ZIP, not a result')
    m=strict_json(files['manifest.json'],'manifest.json');schema_check(m,'manifest.schema.json')
    listed={}
    for item in m['files']:
        p=item['path'];safe_path(p)
        if p=='manifest.json' or p in listed:fail('MANIFEST_FILES',p)
        listed[p]=item
    if set(listed)!=(set(files)-{'manifest.json'}):fail('MANIFEST_FILES','declared files differ from actual files')
    for p,item in listed.items():
        if sha(files[p])!=item['sha256'] or len(files[p])!=item['bytes']:fail('MANIFEST_HASH',p)
    for p in ['preview.html','preview.css']:
        if p not in files:fail('PKG_REQUIRED',p)
    check_preview(files['preview.html'])
    if re.search(rb'@import|url\s*\(',files['preview.css'],re.I):fail('PREVIEW_UNSAFE','external CSS resource')
    a,q=validate_content(files)
    document_profiles.validate_manifest(a,m,fail)
    source_check=validate_native(files,a,q)
    text_integrity=reference_integrity.inspect_article(a)
    return {'status':'review_required' if text_integrity['status']=='review_required' else 'pass','structural_status':'pass','source_check':source_check,'text_integrity':text_integrity,'scope':'structure, native source checks and reference heuristics; not source accuracy or academic review','document_key':a['document_key'],'mode':a['mode'],'units':len(a['units']),'counts':{k:sum(u['kind']==k for u in a['units']) for k in sorted({u['kind'] for u in a['units']})},'files':len(files),'warning_count':sum(i['severity']=='warning' for i in q['issues'])+text_integrity['warning_count']}

def esc(v):return html.escape(str(v),quote=True)
def runs_html(runs):
    parts=[]
    for r in runs:
        t=r['t']
        if t=='text':parts.append(esc(r['value']))
        elif t in {'strong','em','sup','sub','code'}:parts.append(f'<{t}>{esc(r["value"])}</{t}>')
        elif t=='xref':parts.append(f'<a href="#{esc(r["target"])}">{esc(r["label"])}</a>')
        elif t=='link':parts.append(f'<a href="{esc(r["url"])}" rel="noopener noreferrer" target="_blank">{esc(r["label"])}</a>')
        elif t=='math':parts.append(mathml(r['mathml']))
    return ''.join(parts)

def render(a,files,css):
    translated=a['mode']=='translated';lang=a['source_language'];title=a['title']['zh'] or a['title']['source']
    def paired(t,tag='p',rep=None):
        def side(r,l,cls):
            rid=f' data-representation="{esc(rep+":"+cls)}"' if rep else ''
            return f'<div class="{cls}" lang="{esc(l)}" dir="auto"{rid}><{tag}>{runs_html(r)}</{tag}></div>'
        if translated and t['zh'] is not None:return '<div class="pair">'+side(t['source'],lang,'source')+side(t['zh'],'zh-CN','zh')+'</div>'
        return side(t['source'],lang,'source' if translated else 'zh')
    blocks=[];toc=[];page_terms=document_profiles.by_anchor(a)
    for u in a['units']:
        k=u['kind'];uid=u['id'];inner=''
        if k=='heading':
            lv=min(6,u['level']+1);inner=paired(u['text'],'h'+str(lv),uid);toc.append(f'<a href="#{uid}">{runs_html(u["text"]["zh"] or u["text"]["source"])}</a>')
        elif k=='figure':
            p=u['asset']['path'];mime={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp'}[Path(p).suffix.lower()]
            b64=base64.b64encode(files[p]).decode();inner=f'<figure><img src="data:{mime};base64,{b64}" alt="{esc(u["asset"]["alt"])}"><figcaption>'+paired(u['text'],rep=uid)+'</figcaption></figure>'
        elif k=='equation':inner=f'<div class="equation-line">{mathml(u["math"]["mathml"])}<span class="equation-number">{esc(u.get("label",""))}</span></div>'+paired(u['text'],rep=uid)
        elif k=='table':
            t=u['table'];rows=[]
            for r in range(t['rows']):
                cells=[]
                for c in sorted((c for c in t['cells'] if c['row']==r),key=lambda c:c['col']):
                    tag='th' if c['header'] else 'td';cells.append(f'<{tag} rowspan="{c["rowspan"]}" colspan="{c["colspan"]}">'+paired(c['text'])+f'</{tag}>')
                rows.append('<tr>'+''.join(cells)+'</tr>')
            inner=paired(u['text'],rep=uid)+'<div class="table-viewport"><table>'+''.join(rows)+'</table></div>'
        else:inner=paired(u['text'],rep=uid)
        loc='；'.join(r['locator'] for r in u['source_refs']);label='编者说明' if u['provenance']=='editorial' else ''
        blocks.append(f'<section id="{uid}" class="unit {k}" data-unit="{uid}">'+(f'<div class="note-label">{label}</div>' if label else '')+inner+f'<small class="source-location">{esc(loc)}</small></section>')
        if u.get('equation_notes'):
            blocks.append(equation_notes.render(u['equation_notes'], uid))
        if u.get('equation_original'):
            p=u['equation_original']['path'];mime={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp'}[Path(p).suffix.lower()]
            blocks.append(equation_notes.render_original(u['equation_original'],uid,'data:'+mime+';base64,'+base64.b64encode(files[p]).decode()))
        blocks.extend(document_profiles.render(row, lang) for row in page_terms.get(uid, []))
    primary=next(s for s in a['sources'] if s['role']=='primary')
    context_label=('原文与中文对照示例' if translated else '中文标准文件示例') if a['is_demo'] else '标准化阅读预览'
    badge='原创格式示例 · 非已发表论文' if a['is_demo'] else '结构化论文 · 制作记录非人工审稿'
    if a.get('document_type')=='specification':badge=('原创规范格式示例 · ' if a['is_demo'] else '')+'规范译文 · 关键词对照不替代原文条款'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="gareader-format" content="article-{a['version']}"><title>{esc(title)} · GAReader</title><style>{css}</style></head><body>
<header class="readerbar"><a href="#top" class="brand">GA<span>Reader</span></a><span class="context">{context_label}</span><div class="controls"><label><input id="dark" type="checkbox"> 深色</label><label>字号 <select aria-label="示例字号" disabled><option>18 px</option></select></label><span class="muted">静态预览 · 无服务器批注</span></div></header>
<div class="shell"><aside class="outline"><div class="eyebrow">CONTENTS / 目录</div>{''.join(toc)}<a class="source-link" href="{esc(primary['path'])}" target="_blank" rel="noopener">查看原文件 ↗</a><p class="hint">示例只展示标准排版；12—40 px 和协作批注由正式网站提供。</p></aside><main id="top" class="article {'translated' if translated else 'chinese-only'}"><div class="paper-header"><span class="badge">{badge}</span><h1>{esc(title)}</h1><p class="byline">{esc('、'.join(a['authors']))} · {a['year'] or '年份未提供'}</p><p class="scope">{esc(a['scope']['description'])}</p></div>{''.join(blocks)}<footer class="endnote">GAReader 标准结果 1.0 · 格式演示不代表OCR或翻译准确性验收。</footer></main></div></body></html>'''

def build(folder:Path):
    files=load_files(folder);a,_=validate_content(files)
    css=(ROOT/'templates'/'reader.css').read_text('utf8')
    (folder/'preview.css').write_text(css,encoding='utf8')
    (folder/'preview.html').write_text(render(a,files,css),encoding='utf8')
    files=load_files(folder)
    manifest={'package_type':'gareader.result','package_version':'1.0','toolkit_version':document_profiles.VERSION,'document_type':a.get('document_type','paper'),'article_file':'article.json','report_file':'quality/report.json','preview_file':'preview.html','files':[{'path':p,'bytes':len(data),'sha256':sha(data)} for p,data in sorted(files.items()) if p!='manifest.json']}
    (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return validate(folder)

def pack(folder:Path,out:Path):
    validate(folder)
    if out.exists():fail('OUTPUT_EXISTS',str(out))
    if folder.resolve() in out.resolve().parents:fail('OUTPUT_PATH','write output outside source folder')
    files=load_files(folder);out.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=(stat.S_IFREG|0o644)<<16
            z.writestr(info,data)
    return validate(out)

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    for name in ['validate','build']:
        cmd=sub.add_parser(name);cmd.add_argument('path',type=Path)
    cmd=sub.add_parser('pack');cmd.add_argument('path',type=Path);cmd.add_argument('output',type=Path)
    args=p.parse_args()
    try:
        result={'validate':lambda:validate(args.path),'build':lambda:build(args.path),'pack':lambda:pack(args.path,args.output)}[args.cmd]()
        print(json.dumps(result,ensure_ascii=False,indent=2));return 3 if result['status']=='review_required' else 0
    except (Invalid,OSError,source_checks.SourceCheckError) as e:
        result={'status':'fail','error':str(e)}
        if isinstance(e,source_checks.SourceCheckError):result['issues']=[e.issue]
        print(json.dumps(result,ensure_ascii=False,indent=2));return 2
if __name__=='__main__':sys.exit(main())
