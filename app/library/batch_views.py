import json
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse,FileResponse,Http404
from django.shortcuts import get_object_or_404,render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET,require_POST
from .models import BatchJob, MaterialType
from .batches import new_job,accept_upload,job_dir,recover,retry,retryable_item,ACTIVE
from .result_packages import sha_file,PackageError
from .production_kit.tools import document_profiles

def owned(request,pk):
    job=get_object_or_404(BatchJob,pk=pk,owner=request.user,expires_at__gt=timezone.now())
    return recover(job)

def payload(request):
    if len(request.body)>24000:raise ValueError('请求过大。')
    value=json.loads(request.body or '{}')
    if not isinstance(value,dict):raise ValueError('请求格式不正确。')
    return value

def describe(job):
    items=[];revisions=[job.updated_at]
    retry_available = False
    now = timezone.now()
    type_key = job.specs[0].get('document_type', 'paper')
    material_type = job.specs[0].get('material_type')
    batch_url = reverse('batch-detail', args=[job.pk])
    if job.kind == 'task':
        reupload_url = reverse('upload-document', args=[type_key])
    else:
        reupload_url = (reverse('upload-document', args=[material_type]) if material_type
                        else reverse('upload')) + '?step=3'
    for item in job.items.exclude(state='container').select_related('preparation'):
        revisions.append(item.updated_at)
        p=item.preparation;published=p and p.state=='published'
        state='published' if published else item.state
        title=p.metadata.get('title_zh','') if p else ''
        document_type = p.metadata.get('document_type','paper') if p else (
            job.specs[item.ordinal].get('document_type','paper') if job.kind=='task' else None)
        retry_available = retryable_item(job, item) or retry_available
        detail_url = None
        repair_url = None
        error = item.error
        if published:
            detail_url = reverse('reader', args=[p.paper_id])
        elif p and p.expires_at > now and p.state in {'ready', 'failed'}:
            detail_url = reverse('task-detail' if job.kind=='task' else 'result-preview', args=[p.pk]) + '?batch=' + str(job.pk)
            report = p.validation.get('repair') or p.validation
            if job.kind == 'result' and p.state == 'failed' and report.get('format') == 'gareader.repair':
                repair_url = reverse('result-repair', args=[p.pk])
                issues = report.get('issues') or []
                if issues and not error:
                    error = issues[0]['message']
        items.append({'id':str(item.pk),'number':len(items)+1,'name':item.original_filename,'state':state,'percent':item.percent,
            'stage':item.stage or '等待处理','stage_done':item.stage_done,'stage_total':item.stage_total,
            'checks_done':item.checks_done,'checks_total':item.checks_total,'error':error,'publish_error':item.publish_error,
            'title':title,'document_type':document_type,'categories':p.metadata.get('categories',[]) if p else [],
            'material_type':p.metadata.get('material_type', MaterialType.for_package(document_type))
                if job.kind=='result' and state=='ready' and p and p.state=='ready' else None,
            'reference_review':p.validation.get('text_integrity',{}).get('flagged_units',0) if p else 0,
            'url':detail_url, 'repair_url':repair_url,
            'download_url':reverse('task-download',args=[p.pk]) if detail_url and job.kind=='task' and p.state=='ready' else None})
    total=sum(s['size'] for s in job.specs)
    percent=sum(i['percent'] for i in items)//len(items) if items else 0
    if job.state!='completed':percent=min(99,percent)
    continue_url = None
    if len(job.specs) == len(items) == 1 and job.state in {'completed', 'failed'} and not job.items.filter(state='container').exists():
        item = items[0]
        if item['state'] in {'ready', 'failed'}:
            continue_url = item['url']
    return {'id':str(job.pk),'kind':job.kind,'document_type':type_key if job.kind=='task' else None,'state':job.state,'percent':percent,'message':job.message,'revision':max(revisions).isoformat(timespec='microseconds'),
        'received_bytes':job.received_bytes,'upload_total':total,'upload_percent':min(99,int(100*job.received_bytes/total)) if total else 0,
        'cancel_requested':job.cancel_requested,'items':items,'url':batch_url,'continue_url':continue_url,
        'reupload_url':reupload_url,'retry_available':retry_available,
        'download_url':reverse('batch-download',args=[job.pk]) if job.archive_sha256 and not job.cancel_requested else None}

@login_required
@require_POST
def create(request):
    try:
        data=payload(request)
        if set(data)-{'kind','files','client_key','retry','document_type','material_type'}:raise ValueError('请求字段不支持。')
        job=new_job(request.user,data.get('kind'),data.get('files'),data.get('client_key'),data.get('retry'),document_type=data.get('document_type','paper'),material_type=data.get('material_type'))
        return JsonResponse(describe(job),status=201)
    except (ValueError,TypeError,AttributeError,json.JSONDecodeError) as error:return JsonResponse({'error':str(error) or '文件清单无效。'},status=400)

@login_required
@require_POST
def upload(request,pk):
    job=owned(request,pk)
    try:
        if job.state!='uploading':return JsonResponse(describe(job),status=202)
        if getattr(request,'upload_limit_error',False):raise ValueError('每批最多5个文件，总计400 MiB；原文单篇150 MiB、结果单篇200 MiB。')
        if set(request.FILES)-{'files'}:raise ValueError('上传字段不支持。')
        job=accept_upload(job,request.FILES.getlist('files'))
        return JsonResponse(describe(job),status=202)
    except (ValueError,PackageError,OSError) as error:
        if job.state=='uploading':BatchJob.objects.filter(pk=job.pk).update(state='failed',message='上传未完成，请重新选择文件。')
        return JsonResponse({'error':str(error) if isinstance(error,(ValueError,PackageError)) else '上传写入失败，请重试。','url':reverse('batch-detail',args=[job.pk])},status=400)

@login_required
@require_GET
def status(request,pk):return JsonResponse(describe(owned(request,pk)))

@login_required
@require_GET
def detail(request,pk):
    job=owned(request,pk)
    return render(request,'library/batch_detail.html',{'job':job,'batch_state':describe(job),
        'task_label':document_profiles.LABELS.get(job.specs[0].get('document_type','paper'))})

@login_required
@require_POST
def cancel(request,pk):
    job=owned(request,pk)
    if job.state in ACTIVE:
        BatchJob.objects.filter(pk=job.pk).update(cancel_requested=True,state='cancelled' if job.state=='uploading' else 'cancelling',updated_at=timezone.now())
        job.refresh_from_db()
    return JsonResponse(describe(job))

@login_required
@require_POST
def retry_job(request,pk):
    job=owned(request,pk)
    try:return JsonResponse(describe(retry(job)),status=202)
    except (ValueError,PackageError) as error:return JsonResponse({'error':str(error)},status=400)

@login_required
@require_GET
def download(request,pk):
    job=owned(request,pk);path=job_dir(job)/'batch-task.zip'
    if job.kind!='task' or not job.archive_sha256 or not path.is_file() or sha_file(path)!=job.archive_sha256:raise Http404()
    response=FileResponse(path.open('rb'),as_attachment=True,filename='GAReader-批量'+document_profiles.LABELS[job.specs[0].get('document_type','paper')]+'翻译任务-'+str(job.pk)[:8]+'.zip')
    response['X-Content-SHA256']=job.archive_sha256
    return response

@login_required
@require_POST
def publish(request,pk):
    job=owned(request,pk)
    return JsonResponse({'error':'请返回批次，逐份打开正文预览，核对后确认发布。',
                         'url':reverse('batch-detail', args=[job.pk])},status=409)
