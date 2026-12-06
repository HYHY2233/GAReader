"""Real server workflow with the Windows media sandbox and an isolated restore.

This uses the shipped standard example, not an OCR result. Use a new test-runs
directory for each run. Credentials and evidence stay in ignored directories.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import secrets
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launcher


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--data-dir', type=Path, required=True)
    args = parser.parse_args()
    data = args.data_dir.resolve()
    if not data.is_relative_to((ROOT/'test-runs').resolve()) or data.exists():
        raise RuntimeError('Provide a new directory beneath test-runs; existing data is never overwritten.')
    launcher.restore_data(args.archive.resolve(), data)
    launcher.init_django(data)
    from django.core.management import call_command
    from django.test import Client
    from django.contrib.auth.models import User
    from django.core.files.uploadedfile import SimpleUploadedFile
    from library.models import Paper, Preparation, PaperRevision, Category, Tag
    from library.revisions import revision_dir, manifest_for
    call_command('migrate', interactive=False, verbosity=0)
    call_command('collectstatic', interactive=False, verbosity=0)
    password = secrets.token_urlsafe(24)
    owner = User.objects.create_user('v5_workflow', password=password)
    outsider = User.objects.create_user('v5_other', password=secrets.token_urlsafe(24))
    client = Client(HTTP_HOST='localhost')
    other = Client(HTTP_HOST='localhost')
    client.force_login(owner)
    other.force_login(outsider)
    old_files = {p.relative_to(data).as_posix(): launcher.sha(p)
                 for p in (data/'papers').rglob('*') if p.is_file()}
    before = {'papers':Paper.objects.count(), 'revisions':PaperRevision.objects.count()}
    evidence = {'time':datetime.now(timezone.utc).isoformat(), 'checks':[], 'counts_before':before}

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        evidence['checks'].append(label)
        print('PASS '+label, flush=True)

    upload = client.get('/upload/')
    check(upload.status_code == 200 and '准备原论文'.encode() in upload.content
          and '上传处理后的论文'.encode() in upload.content, 'two upload areas rendered')
    check(client.post('/upload/task/').status_code == 400 and Preparation.objects.count() == 0,
          'no file does not create a task')
    for original in Paper.objects.all():
        check(client.get(f'/papers/{original.id}/').status_code == 200, 'legacy reader '+original.profile)
    kit = client.get('/materials/toolkit.zip')
    with ZipFile(io.BytesIO(b''.join(kit.streaming_content))) as archive:
        check('START_HERE.md' in archive.namelist()
              and not any(name.startswith('input/') for name in archive.namelist()),
              'general kit separate from task input')
    sample = ROOT/'app/resources/v5/zh_standard.gareader.zip'
    with ZipFile(sample) as archive:
        pdf = archive.read('sources/original.pdf')
    response = client.post('/upload/task/', {'source':SimpleUploadedFile('原论文.pdf',pdf)})
    check(response.status_code == 302, 'source upload redirects to task')
    task = Preparation.objects.get(kind='task')
    check(task.state == 'ready', 'real PDF parsing and task generation: '+task.state+' '+str(task.validation.get('issues','')))
    check(client.get(response.url).status_code == 200, 'task detail rendered')
    download = client.get(f'/tasks/{task.id}/download/')
    task_bytes = b''.join(download.streaming_content)
    with ZipFile(io.BytesIO(task_bytes)) as archive:
        task_json = json.loads(archive.read('task.json'))
        source_path = task_json['inputs'][0]['path']
        check(archive.read(source_path) == pdf, 'task preserves exact input bytes')
        check(task_json['inputs'][0]['sha256'] == hashlib.sha256(pdf).hexdigest(), 'task source hash')
        check(all(any(n.startswith(prefix) for n in archive.namelist())
                  for prefix in ['rules/','schemas/','templates/','tools/']), 'task contains all production materials')
    check(other.get(f'/tasks/{task.id}/download/').status_code == 404, 'another account cannot download task')
    wrong = client.post('/upload/result/', {'result':SimpleUploadedFile('task.zip',task_bytes)})
    failed = Preparation.objects.filter(kind='result').latest('created_at')
    check(failed.state == 'failed' and failed.validation['issues'][0]['code'] == 'PKG_TASK', 'task/result mixup explained')
    check(client.get(wrong.url).status_code == 200, 'failure page rendered')
    repair = client.get(f'/results/{failed.id}/repair/?format=json')
    check(repair.status_code == 200 and repair.json()['format'] == 'gareader.repair', 'structured repair report')
    check(other.get(f'/results/{failed.id}/repair/').status_code == 404, 'repair report owner isolation')
    response = client.post('/upload/result/', {'result':SimpleUploadedFile('中文.gareader.zip',sample.read_bytes()), 'note':'隔离流程测试'})
    result = Preparation.objects.filter(kind='result').latest('created_at')
    check(result.state == 'ready', 'standard result real media checks: '+result.state+' '+str(result.validation.get('issues','')))
    preview = client.get(response.url)
    check(preview.status_code == 200 and preview.content.count(b'<math') >= 2
          and preview.content.count(b'<table') == 2, 'trusted preview with equations and tables')
    check(other.get(response.url).status_code == 404, 'preview owner isolation')
    source_url = f'/results/{result.id}/resources/sources/original.pdf'
    check(other.get(source_url).status_code == 404, 'staged source owner isolation')
    inline = client.get(source_url)
    evidence['pdf_headers'] = {'content_type':inline['Content-Type'],'disposition':inline['Content-Disposition']}
    check(inline['Content-Disposition'].startswith('inline'), 'PDF read is inline')
    inline.close()
    attachment = client.get(source_url+'?download=1')
    check(attachment['Content-Disposition'].startswith('attachment'), 'PDF download is explicit')
    attachment.close()
    category = Category.objects.first()
    tag = Tag.objects.filter(active=True).first()
    metadata = {**{key:result.metadata[key] for key in ['title_en','title_zh','authors','note','source_url']},
                'year':result.metadata.get('year') or '', 'categories':[category.pk], 'tags':[tag.pk], 'confirm':'on'}
    invalid = client.post(response.url, {**metadata,'tags':[]})
    check(invalid.status_code == 200 and Paper.objects.count() == before['papers'], 'zero tags cannot publish')
    published = client.post(response.url, metadata)
    check(published.status_code == 302, 'publication redirects to reader')
    result.refresh_from_db()
    check(result.state == 'published', 'publication recorded')
    paper = result.paper
    check(paper.title_en == '' and paper.source_language == 'zh-CN', 'native Chinese has no fabricated English title')
    check(client.post(response.url,metadata).url == published.url and Paper.objects.count() == before['papers']+1,
          'publish retry is idempotent')
    reader = client.get(published.url)
    check(reader.status_code == 200 and b'data-view="en"' not in reader.content
          and 'Word 版式预览'.encode() in reader.content, 'native reader and derived PDF label')
    folder = revision_dir(paper.current_revision)
    manifest = manifest_for(paper.current_revision)
    check((folder/'sources/original.pdf').read_bytes() == pdf, 'published source bytes unchanged')
    check(len(manifest['units']) == 25 and manifest['view_languages'] == {'zh':'zh-CN'}, '25 canonical Chinese units')
    check(all((data/name).is_file() and launcher.sha(data/name) == digest for name,digest in old_files.items()),
          'all existing paper and revision files unchanged')
    launcher.verify_data(data)
    check(True, 'maintenance verifies new and legacy formats')
    backup = launcher.backup_data(data, ROOT/'test-runs/v5/workflow-backups')
    restored = data.with_name(data.name+'-restored')
    launcher.restore_data(backup, restored)
    check(all(launcher.sha(restored/p.relative_to(data)) == launcher.sha(p)
              for p in (data/'papers').rglob('*') if p.is_file()), 'backup restore preserves all published file bytes')
    evidence['counts_after'] = {'papers':Paper.objects.count(),'revisions':PaperRevision.objects.count()}
    evidence['paper'] = str(paper.id)
    evidence['revision'] = str(paper.current_revision_id)
    evidence['data_dir'] = str(data.relative_to(ROOT))
    evidence['backup'] = str(backup.relative_to(ROOT))
    out = ROOT/'evidence/v5'
    out.mkdir(parents=True,exist_ok=True)
    (out/'workflow.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    (data/'browser-credentials.json').write_text(json.dumps({'username':owner.username,'password':password,
        'instance':json.loads((data/'local.json').read_text(encoding='utf-8'))['instance_id'],
        'paper':str(paper.id),'revision':str(paper.current_revision_id)}),encoding='utf-8')
    print('Server workflow complete; browser and OCR acceptance remain separate.',flush=True)


if __name__ == '__main__':
    main()
