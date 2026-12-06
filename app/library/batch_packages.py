"""Explicit one-level batch envelopes; individual result validation is unchanged."""
import hashlib,json,re,stat,uuid
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, BadZipFile, ZIP_STORED
from .result_packages import PackageError,sha_file,read_json,safe_name

MAX_ITEMS=5
MAX_BATCH=400*1024**2
MAX_RESULT=200*1024**2
MANIFEST='batch-results.json'

def inspect_envelope(path):
    """None means a legacy single-paper result, never an implicit batch."""
    try:
        with ZipFile(path) as archive:
            infos=archive.infolist();names=[i.filename for i in infos]
            if 'batch-task.json' in names:raise PackageError('BATCH_TASK','这是批量制作任务包，请上传 Codex 返回的结果包。')
            if MANIFEST not in names:return None
            if len(infos)>MAX_ITEMS+1 or len(names)!=len(set(names)):raise PackageError('BATCH_FORMAT','批次文件数量或文件名不合法。')
            manifest_info=archive.getinfo(MANIFEST)
            if manifest_info.file_size>1024**2:raise PackageError('BATCH_LIMIT','批次清单过大。')
            from .production_kit.tools import gareader_toolkit as kit
            try:value=kit.strict_json(archive.read(manifest_info),MANIFEST)
            except (kit.Invalid,RecursionError):raise PackageError('BATCH_FORMAT','批次清单不是合法 JSON。')
            if not isinstance(value,dict) or value.get('format')!='gareader.batch-results' or value.get('version')!='1.0':raise PackageError('BATCH_FORMAT','批次结果格式或版本不支持。')
            items=value.get('items')
            if not isinstance(items,list) or not 1<=len(items)<=MAX_ITEMS:raise PackageError('BATCH_LIMIT','每批最多 5 篇论文。')
            expected={MANIFEST};ids=set();total=0
            for entry in items:
                if not isinstance(entry,dict):raise PackageError('BATCH_FORMAT','批次论文条目不合法。')
                try:key=str(uuid.UUID(entry['item_id']))
                except (KeyError,ValueError,TypeError,AttributeError):raise PackageError('BATCH_FORMAT','批次论文标识不合法。')
                name='results/'+key+'.gareader.zip'
                if key in ids or entry.get('path')!=name:raise PackageError('BATCH_FORMAT','批次论文标识重复或目录不对应。')
                ids.add(key);expected.add(name)
                if any(not isinstance(entry.get(k),str) or not re.fullmatch('[a-f0-9]{64}',entry[k]) for k in ['source_sha256','sha256']):raise PackageError('BATCH_FORMAT','批次来源/结果哈希缺失或无效。')
                if not isinstance(entry.get('original_filename',''),str) or len(entry.get('original_filename',''))>240:raise PackageError('BATCH_FORMAT','批次文件名过长。')
            if set(names)!=expected:raise PackageError('BATCH_FORMAT','批次清单与实际文件不一致，不接受额外文件或多层嵌套。')
            for info in infos:
                safe_name(info.filename)
                if info.orig_filename!=info.filename or info.is_dir() or stat.S_IFMT(info.external_attr>>16) not in {0,stat.S_IFREG} or info.flag_bits&1 or info.compress_type not in {ZIP_STORED,ZIP_DEFLATED}:raise PackageError('BATCH_UNSAFE','批次含不安全路径、特殊文件或加密项。')
                total+=info.file_size
                if info.file_size>(1024**2 if info.filename==MANIFEST else MAX_RESULT) or total>MAX_BATCH+1024**2:raise PackageError('BATCH_LIMIT','批次结果展开大小超过 400 MiB 或单篇超过 200 MiB。')
            return items
    except (BadZipFile,RuntimeError,EOFError,NotImplementedError) as error:raise PackageError('BATCH_ZIP','批次 ZIP 损坏或无法读取。') from error

def extract_child(archive_path,entry,destination,check=None):
    digest=hashlib.sha256();size=0
    with ZipFile(archive_path) as archive,archive.open(entry['path']) as source,Path(destination).open('xb') as target:
        while part:=source.read(1024**2):
            if check:check()
            size+=len(part)
            if size>MAX_RESULT:raise PackageError('BATCH_LIMIT','单篇结果超过 200 MiB。')
            target.write(part);digest.update(part)
    if digest.hexdigest()!=entry['sha256']:raise PackageError('BATCH_HASH','该篇结果与批次清单哈希不同，其他论文仍会继续检查。')
    return digest.hexdigest()

def build_task_batch(job,items,destination,check=None):
    from .package_storage import preparation_dir
    manifest={'format':'gareader.batch-task','version':'1.0','batch_id':str(job.pk),'items':[],
        'failures':[{'item_id':str(i.pk),'original_filename':i.original_filename,'error':i.error} for i in job.items.filter(state__in=['failed','cancelled'])]}
    for item in items:
        preparation=item.preparation
        manifest['items'].append({'item_id':str(item.pk),'original_filename':item.original_filename,
            'source_sha256':preparation.source_sha256,'path':'tasks/'+str(item.pk)+'.zip','sha256':preparation.package_sha256,'document_type':preparation.metadata.get('document_type','paper')})
    instructions='''# GAReader 批量资料制作任务

读取 batch-task.json，逐篇解压 tasks/<item_id>.zip 到独立工作目录，按各自 START_HERE.md 和 document_type 执行。规范类型 specification 另读 rules/SPECIFICATION_TRANSLATION.md；论文类型 paper 保留原流程。
每个 item_id 对应一份资料。同名文件通过 item_id 区分；软件手册保留命令、参数及操作顺序，其它文章保留原文结构。
保留各篇原文件、译文、图片、标签与来源身份，分别校验并输出 <item_id>.gareader.zip。
一篇失败应记录具体原因，继续其他篇，不捏造翻译或 PASS。翻译使用当前用户授权的外部 Codex 流程，不自行调用付费 API。

可以交付各篇独立结果 ZIP，网站支持一次选择多份。也可以生成一个批次结果 ZIP：
根目录 batch-results.json，format= gareader.batch-results、version=1.0、items 数组。
每项含 item_id（原批次标识）、source_sha256（原文原始哈希）、path（results/<item_id>.gareader.zip）、sha256（结果 ZIP 哈希）、original_filename。
只放清单及该层 results 文件，不含脚本、其他目录或额外 ZIP 层。请以本批 batch-task.json 的来源哈希核对对应关系。
每篇仍遵循原单篇协议；不是把几个结果硬合成一个 article.json。
'''
    with ZipFile(destination,'x',ZIP_DEFLATED) as archive:
        archive.writestr('BATCH_START.md',instructions)
        archive.writestr('batch-task.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        for item in items:
            if check:check()
            path=preparation_dir(item.preparation)/'task.zip'
            if sha_file(path)!=item.preparation.package_sha256:raise PackageError('BATCH_CHANGED','单篇任务包已改变，未生成整批下载。')
            archive.write(path,'tasks/'+str(item.pk)+'.zip')
    return sha_file(Path(destination))
