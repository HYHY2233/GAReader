"""Bounded in-process batch work, persisted receipts and per-item isolation."""
import hashlib,json,os,secrets,shutil,threading,uuid,logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from zipfile import BadZipFile,ZipFile
import portalocker
from django.conf import settings
from django.core.files import File
from django.db import transaction,close_old_connections
from django.utils import timezone
from .models import BatchJob,BatchItem,Preparation
from .batch_packages import MAX_ITEMS,MAX_BATCH,MAX_RESULT,inspect_envelope,extract_child,build_task_batch
from .batch_progress import Reporter,BatchCancelled
from .package_storage import prepare_task,prepare_result
from .result_packages import PackageError,sha_file
from .production_kit.tools import document_profiles

TOKEN=secrets.token_hex(16)
ACTIVE={'uploading','receiving','queued','running','cancelling'}
TERMINAL={'completed','partial','failed','cancelled','interrupted'}
_executor=None
_guard=threading.Lock()

def job_dir(job):
    root=settings.DATA_DIR/'batches';path=root/str(job.owner_id)/str(job.pk)
    if not path.resolve().is_relative_to(root.resolve()) or any(p.is_symlink() or p.is_junction() for p in [root,path.parent,path]):raise PackageError('BATCH_PATH','批次目录不安全。')
    return path

def clean_name(name):
    if not isinstance(name,str):raise ValueError('文件名无效。')
    name=name.replace('\\','/').split('/')[-1]
    if not name or len(name)>240 or any(ord(c)<32 for c in name):raise ValueError('文件名为空、过长或含控制符。')
    return name

def new_job(owner,kind,specs,client_key,retry=None,document_type='paper',material_type=None):
    document_type=document_profiles.document_type(document_type)
    if material_type is not None and (kind != 'result' or not isinstance(material_type, str) or material_type not in document_profiles.LABELS):
        raise ValueError('结果的资料大类无效。')
    if kind=='result' and document_type!='paper':raise ValueError('结果包类型由包内读取，无需手工指定。')
    if kind not in {'task','result'} or not isinstance(specs,list) or not 1<=len(specs)<=MAX_ITEMS:raise ValueError('每批选择 1—5 篇；不超过 400 MiB。')
    normalized=[]
    for spec in specs:
        if not isinstance(spec,dict):raise ValueError('文件清单无效。')
        name=clean_name(spec.get('name'));size=spec.get('size');suffix=Path(name).suffix.lower()
        limit=150*1024**2 if kind=='task' else (MAX_BATCH if len(specs)==1 else MAX_RESULT)
        if type(size)is not int or not 0<size<=limit:raise ValueError('原文单篇最多150 MiB；结果单篇200 MiB，批次包400 MiB。')
        if kind == 'task' and suffix not in {'.pdf', '.docx'}:
            raise ValueError('请选择 PDF 或 DOCX 原件。')
        if kind == 'result' and suffix != '.zip':
            raise ValueError('请选择 Codex 返回的 ZIP 结果包。')
        normalized.append({'name':name,'size':size,**({'document_type':document_type} if document_type!='paper' else {}),
                           **({'material_type':material_type} if material_type else {})})
    if sum(s['size'] for s in normalized)>MAX_BATCH:raise ValueError('每批合计不超过 400 MiB。')
    key=uuid.UUID(str(client_key))
    if retry:retry=uuid.UUID(str(retry))
    with transaction.atomic():
        old=BatchJob.objects.filter(owner=owner,client_key=key).first()
        if old:
            if old.kind!=kind or old.specs!=normalized:raise ValueError('此请求标识已用于另一组文件，请重新选择。')
            return old
        # A restarted process cannot continue a thread from the old instance.
        BatchJob.objects.filter(owner=owner,state__in=['queued','running','cancelling']).exclude(run_token=TOKEN).update(state='interrupted',message='服务已重启，请重试未完成的论文。')
        BatchJob.objects.filter(owner=owner,state__in=['uploading','receiving'],updated_at__lt=timezone.now()-timedelta(minutes=30)).update(state='interrupted',message='上传未完成，请重新选择文件。')
        if BatchJob.objects.filter(owner=owner,state__in=ACTIVE).count()>=2 or BatchJob.objects.filter(state__in=['queued','running','cancelling']).count()>=4:raise ValueError('已有批次处理中，请等待或取消后重试。')
        if shutil.disk_usage(settings.DATA_DIR).free<sum(s['size'] for s in normalized)*3+600*1024**2:raise ValueError('可用磁盘空间不足，未接受上传。')
        job=BatchJob.objects.create(owner=owner,client_key=key,kind=kind,specs=normalized,retry_preparation=retry,expires_at=timezone.now()+timedelta(days=7))
        job_dir(job).mkdir(parents=True,exist_ok=False)
        for index,spec in enumerate(normalized):BatchItem.objects.create(job=job,ordinal=index,original_filename=spec['name'])
        return job

def cancel_check(job_id):
    if BatchJob.objects.filter(pk=job_id,cancel_requested=True).exists():raise BatchCancelled()

def accept_upload(job,uploads):
    with transaction.atomic():
        locked=BatchJob.objects.select_for_update().get(pk=job.pk)
        if locked.state!='uploading':return locked
        if locked.cancel_requested:
            locked.state='cancelled';locked.save(update_fields=['state','updated_at']);return locked
        if len(uploads)!=len(locked.specs):raise ValueError('文件数量与本批清单不符，请重新选择。')
        for upload,spec in zip(uploads,locked.specs):
            if upload.size!=spec['size'] or clean_name(upload.name)!=spec['name']:raise ValueError('上传文件与本批清单不符。')
        locked.state='receiving';locked.save(update_fields=['state','updated_at'])
    try:
        for item,upload in zip(job.items.all(),uploads):
            cancel_check(job.pk)
            name='input-'+str(item.pk)+Path(item.original_filename).suffix.lower();path=job_dir(job)/name
            digest=hashlib.sha256();size=0
            with path.open('xb') as target:
                for part in upload.chunks():
                    size+=len(part)
                    if size>MAX_BATCH:raise ValueError('批次文件超限。')
                    target.write(part);digest.update(part)
            item.input_name=name;item.input_sha256=digest.hexdigest();item.save(update_fields=['input_name','input_sha256','updated_at'])
        cancel_check(job.pk)
        BatchJob.objects.filter(pk=job.pk).update(state='queued',received_bytes=sum(s['size'] for s in job.specs),run_token=TOKEN,updated_at=timezone.now())
        submit(job.pk)
    except BatchCancelled:
        BatchJob.objects.filter(pk=job.pk).update(state='cancelled',message='上传已取消。',updated_at=timezone.now())
    except Exception:
        BatchJob.objects.filter(pk=job.pk).update(state='failed',message='上传未完成，请重新选择文件。',updated_at=timezone.now());raise
    job.refresh_from_db();return job

def submit(job_id):
    global _executor
    with _guard:
        if _executor is None:_executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='gareader-batch')
        _executor.submit(run_job,job_id)

def expand(job):
    inputs=list(job.items.exclude(state='container'))
    if job.kind!='result' or len(inputs)!=1 or inputs[0].state!='pending':return
    container=inputs[0];path=job_dir(job)/container.input_name
    entries=inspect_envelope(path)
    if entries is None:return
    # Keep the uploaded container receipt and private bytes; child IDs remain distinct.
    container.state='container';container.save(update_fields=['state','updated_at'])
    for index,entry in enumerate(entries,1):
        cancel_check(job.pk)
        item=BatchItem.objects.create(job=job,ordinal=index,original_filename=clean_name(entry.get('original_filename') or entry['item_id']+'.gareader.zip'),
            expected_source_sha256=entry['source_sha256'],source_item=entry['item_id'])
        item.input_name='input-'+str(item.pk)+'.zip'
        try:
            own_task=BatchItem.objects.filter(pk=entry['item_id'],job__owner=job.owner,job__kind='task').select_related('preparation').first()
            if own_task and (not own_task.preparation or own_task.preparation.source_sha256!=entry['source_sha256']):raise PackageError('BATCH_SOURCE','结果与该篇原始任务的来源哈希不符。')
            item.input_sha256=extract_child(path,entry,job_dir(job)/item.input_name,lambda:cancel_check(job.pk))
        except BatchCancelled:raise
        except (PackageError,BadZipFile,RuntimeError,EOFError,OSError) as error:
            item.state='failed';item.error=str(error)[:900] if isinstance(error,PackageError) else '该篇结果损坏，其他论文继续检查。'
        item.save()

def run_job(job_id):
    close_old_connections()
    job=None;temporary=None
    try:
        job=BatchJob.objects.select_related('owner').get(pk=job_id)
        with portalocker.Lock(str(job_dir(job)/'.worker.lock'),timeout=1):
            job.refresh_from_db()
            if job.state not in {'queued','running','cancelling'}:return
            if job.run_token!=TOKEN:return
            BatchJob.objects.filter(pk=job.pk).update(state='running',updated_at=timezone.now())
            cancel_check(job.pk)
            expand(job)
            if job.kind=='result':
                # Preserve the existing 600 MiB expansion budget across the whole
                # batch, rather than multiplying it by the number of papers.
                expanded=0
                for candidate in job.items.exclude(state='container'):
                    if candidate.state in {'failed','cancelled'}:continue
                    try:
                        with ZipFile(job_dir(job)/candidate.input_name) as archive:
                            infos=archive.infolist();size=sum(i.file_size for i in infos)
                            if len(infos)>2000 or expanded+size>600*1024**2:raise PackageError('BATCH_EXPANSION','本批展开大小超过600 MiB，或单篇资源数量超过2000。')
                            expanded+=size
                    except (BadZipFile,PackageError,OSError) as error:
                        BatchItem.objects.filter(pk=candidate.pk).update(state='failed',error=str(error) if isinstance(error,PackageError) else '该篇结果不是完整 ZIP，其他篇继续。')
            for item in job.items.exclude(state__in=['container','ready','published','failed','cancelled']):
                cancel_check(job.pk)
                path=job_dir(job)/item.input_name
                if not path.is_file() or sha_file(path)!=item.input_sha256:
                    BatchItem.objects.filter(pk=item.pk).update(state='failed',error='上传文件缺失或已改变，请重新选择。');continue
                BatchItem.objects.filter(pk=item.pk).update(state='running',error='',percent=0,updated_at=timezone.now())
                reporter=Reporter(item,6 if job.kind=='task' else 10)
                try:
                    with path.open('rb') as stream:
                        upload=File(stream,name=item.original_filename if job.kind=='task' else str(item.pk)+'.gareader.zip')
                        if job.kind=='task':preparation=prepare_task(job.owner,upload,progress=reporter,document_type=job.specs[item.ordinal].get('document_type','paper'))
                        else:
                            own_task=BatchItem.objects.filter(pk=item.source_item,job__owner=job.owner,job__kind='task').select_related('preparation').first() if item.source_item else None
                            expected_type=own_task.preparation.metadata.get('document_type','paper') if own_task and own_task.preparation else None
                            preparation=prepare_result(job.owner,upload,retry=job.retry_preparation if len(job.specs)==1 else None,progress=reporter,expected_source_sha256=item.expected_source_sha256,expected_document_type=expected_type,material_type=job.specs[0].get('material_type'))
                    ready=preparation.state in {'ready','published'}
                    issue=preparation.validation.get('issues',[{}])[0] if not ready else {}
                    state='ready' if ready else ('cancelled' if issue.get('code')=='CANCELLED' else 'failed')
                    BatchItem.objects.filter(pk=item.pk).update(preparation=preparation,state=state,percent=100 if ready else min(99,BatchItem.objects.get(pk=item.pk).percent),stage='已完成' if ready else '已停止',error=issue.get('message','检查未完成。') if not ready else '',updated_at=timezone.now())
                except BatchCancelled:raise
                except Exception:
                    logging.getLogger(__name__).exception('Batch item %s failed',item.pk)
                    from .package_storage import mark_failed
                    bound=BatchItem.objects.select_related('preparation').get(pk=item.pk).preparation
                    if bound and bound.state=='processing':mark_failed(bound,PackageError('BATCH_ITEM','本篇处理未完成，请重试。'))
                    BatchItem.objects.filter(pk=item.pk).update(state='failed',error='本篇处理未完成，请重试；其他论文继续。',updated_at=timezone.now())
            job.refresh_from_db();cancel_check(job.pk)
            items=list(job.items.exclude(state='container').select_related('preparation'))
            good=[item for item in items if item.state in {'ready','published'}]
            if job.kind=='task' and good:
                temporary=job_dir(job)/('task-'+uuid.uuid4().hex+'.zip')
                digest=build_task_batch(job,good,temporary,lambda:cancel_check(job.pk));temporary.replace(job_dir(job)/'batch-task.zip')
                BatchJob.objects.filter(pk=job.pk).update(archive_sha256=digest)
            BatchJob.objects.filter(pk=job.pk).update(state='completed' if len(good)==len(items) else ('partial' if good else 'failed'),message='',updated_at=timezone.now())
    except portalocker.exceptions.LockException:pass
    except BatchCancelled:
        if job:
            job.items.filter(state__in=['pending','running']).update(state='cancelled',stage='已取消')
            BatchJob.objects.filter(pk=job.pk).update(state='cancelled',message='已取消，已完成的论文仍可使用。',updated_at=timezone.now())
    except Exception as error:
        logging.getLogger(__name__).exception('Batch job %s failed',job_id)
        if job:
            message=str(error)[:900] if isinstance(error,PackageError) else '批次处理未完成，请重试或重新上传。'
            BatchJob.objects.filter(pk=job.pk).update(state='failed',message=message,updated_at=timezone.now())
            job.items.filter(state='running').update(state='failed',error=message)
    finally:
        if temporary and temporary.is_file():temporary.unlink()
        close_old_connections()

def recover(job):
    if job.state in {'queued','running','cancelling'} and job.run_token!=TOKEN:
        BatchJob.objects.filter(pk=job.pk).update(state='interrupted',message='服务已重启，请重试未完成的论文。',updated_at=timezone.now())
        job.items.filter(state='running').update(state='pending')
        job.refresh_from_db()
    return job

def retryable_item(job, item):
    if job.state not in {'failed', 'partial', 'cancelled', 'interrupted'} or not item.input_sha256:
        return False
    if item.state in {'pending', 'running', 'cancelled'}:
        return job.state != 'failed' or not job.message
    if item.state != 'failed' or not item.preparation:
        return False
    return any(issue.get('code') in {'STORAGE', 'BATCH_ITEM'}
               for issue in item.preparation.validation.get('issues', []))


def retry(job):
    with transaction.atomic():
        job=BatchJob.objects.select_for_update().get(pk=job.pk)
        if job.state not in TERMINAL:return job
        items = [item for item in job.items.select_related('preparation') if retryable_item(job, item)]
        if not items:
            raise ValueError('请查看失败原因，修复或重新选择文件后上传。')
        if not all((job_dir(job)/item.input_name).is_file() for item in items):
            raise ValueError('原上传文件已失效，请重新选择。')
        job.items.filter(pk__in=[item.pk for item in items]).update(
            state='pending', error='', percent=0, checks_done=0, stage='等待重试')
        job.state='queued';job.run_token=TOKEN;job.cancel_requested=False;job.message='';job.save()
    submit(job.pk);return job
