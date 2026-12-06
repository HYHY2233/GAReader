import copy,hashlib,io,json,tempfile,uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile,ZIP_DEFLATED
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,TransactionTestCase,SimpleTestCase,Client,override_settings
from django.utils import timezone
from .models import BatchJob,BatchItem,Preparation,Paper,Category
from .identity import create_anonymous_reader
from .batches import new_job,accept_upload,run_job,recover,retry,TOKEN,job_dir
from .batch_progress import Reporter,BatchCancelled
from .batch_packages import inspect_envelope,extract_child,MAX_BATCH
from .result_packages import PackageError

class BatchApiTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.override=override_settings(DATA_DIR=Path(self.temp.name));self.override.enable();self.addCleanup(self.override.disable)
        self.guest=create_anonymous_reader();self.other=User.objects.create_user('batch-other',password='test-password');self.client.force_login(self.guest)
    def create(self,names=('same.pdf','same.pdf')):
        key=str(uuid.uuid4());data={'kind':'task','files':[{'name':name,'size':4} for name in names],'client_key':key}
        response=self.client.post('/batches/',json.dumps(data),content_type='application/json');self.assertEqual(response.status_code,201,response.content)
        return BatchJob.objects.get(pk=response.json()['id']),data
    def test_two_same_names_have_independent_private_directories_and_idempotency(self):
        job,data=self.create();again=self.client.post('/batches/',json.dumps(data),content_type='application/json')
        self.assertEqual(again.json()['id'],str(job.pk));self.assertEqual(BatchJob.objects.count(),1)
        files=[SimpleUploadedFile('same.pdf',b'AAAA'),SimpleUploadedFile('same.pdf',b'BBBB')]
        with patch('library.batches.submit') as submit:
            response=self.client.post(f'/batches/{job.pk}/upload/',{'files':files});self.assertEqual(response.status_code,202,response.content)
            duplicate=self.client.post(f'/batches/{job.pk}/upload/',{})
            self.assertEqual(duplicate.status_code,202);submit.assert_called_once_with(job.pk)
        items=list(job.items.all());self.assertNotEqual(items[0].input_name,items[1].input_name)
        self.assertEqual((job_dir(job)/items[0].input_name).read_bytes(),b'AAAA')
        self.assertEqual((job_dir(job)/items[1].input_name).read_bytes(),b'BBBB')
    def test_owner_isolation_all_endpoints_and_csrf(self):
        job,_=self.create(('one.pdf',));self.client.force_login(self.other)
        for suffix in ['', 'status/','download/']:
            self.assertEqual(self.client.get(f'/batches/{job.pk}/'+suffix).status_code,404)
        for suffix in ['upload/','retry/','cancel/','publish/']:
            self.assertEqual(self.client.post(f'/batches/{job.pk}/'+suffix,{},content_type='application/json').status_code,404)
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.guest)
        self.assertEqual(strict.post('/batches/','{}',content_type='application/json').status_code,403)
    def test_limits_mismatch_cancel_and_abnormal_inputs(self):
        for specs in [[{'name':'a.pdf','size':1}]*6,[{'name':'bad.zip','size':1}],[{'name':'a.pdf','size':151*1024**2}],[{'name':'x\n.pdf','size':1}]]:
            with self.assertRaises(ValueError):new_job(self.guest,'task',specs,uuid.uuid4())
        job,_=self.create(('one.pdf',));bad=self.client.post(f'/batches/{job.pk}/upload/',{'files':SimpleUploadedFile('one.pdf',b'wrong-size')})
        self.assertEqual(bad.status_code,400);self.assertEqual(Paper.objects.count(),0)
        job,_=self.create(('two.pdf',));self.assertEqual(self.client.post(f'/batches/{job.pk}/cancel/',{}).json()['state'],'cancelled')
        with patch('library.batches.submit') as submit:self.assertEqual(self.client.post(f'/batches/{job.pk}/upload/',{}).status_code,202);submit.assert_not_called()
    def test_measured_progress_never_advances_by_time_or_claims_100_on_failure(self):
        job,_=self.create(('one.pdf',));item=job.items.first();report=Reporter(item,4)
        report.stage('隔离解析 · 处理中');item.refresh_from_db();self.assertEqual(item.percent,0);self.assertIsNone(item.stage_total)
        report.done('解析完成');report.stage('写入文件',4);report.tick('写入文件',2,4)
        item.refresh_from_db();self.assertEqual(item.percent,37)
        self.assertEqual(self.client.get(f'/batches/{job.pk}/status/').json()['items'][0]['percent'],37)
        job.cancel_requested=True;job.save()
        with self.assertRaises(BatchCancelled):report.tick('写入文件',3,4)
        item.refresh_from_db();self.assertEqual(item.percent,37)
    def test_restart_marks_interrupted_and_retry_only_unfinished(self):
        job,_=self.create();items=list(job.items.all())
        for item in items:
            item.input_name='input-'+str(item.pk)+'.pdf';(job_dir(job)/item.input_name).write_bytes(b'pdf!');item.input_sha256=hashlib.sha256(b'pdf!').hexdigest();item.save()
        items[0].state='ready';items[0].percent=100;items[0].save();items[1].state='running';items[1].save()
        job.state='running';job.run_token='previous-process';job.save();recover(job);self.assertEqual(job.state,'interrupted')
        with patch('library.batches.submit') as submit:retry(job);submit.assert_called_once()
        items[0].refresh_from_db();items[1].refresh_from_db();self.assertEqual(items[0].percent,100);self.assertEqual(items[1].state,'pending')
    def test_exact_duplicate_rebinds_receipt_before_deleting_temporary_preparation(self):
        from .package_storage import prepare_result
        from .production_kit.tools.reference_integrity import VERSION
        job,_=self.create(('one.pdf',));job.kind='result';job.save();item=job.items.first()
        raw=b'already-validated-receipt-test';digest=hashlib.sha256(raw).hexdigest()
        existing=Preparation.objects.create(owner=self.guest,kind='result',state='ready',expires_at=timezone.now()+timedelta(days=1),source_sha256='a'*64,package_sha256=digest,validation={'text_integrity':{'version':VERSION}})
        result=prepare_result(self.guest,SimpleUploadedFile('one.zip',raw),progress=Reporter(item,10),expected_source_sha256='a'*64)
        self.assertEqual(result.pk,existing.pk);item.refresh_from_db();self.assertEqual(item.preparation_id,existing.pk);self.assertEqual(Preparation.objects.count(),1)
        failed=prepare_result(self.guest,SimpleUploadedFile('wrong.zip',raw),progress=Reporter(item,10),expected_source_sha256='b'*64)
        self.assertEqual(failed.state,'failed');self.assertEqual(failed.validation['issues'][0]['code'],'BATCH_SOURCE');existing.refresh_from_db();self.assertEqual(existing.state,'ready')
    def test_batch_requires_review_and_links_to_each_preview(self):
        job,_=self.create()
        job.kind='result';job.state='completed';job.save()
        for item in job.items.all():
            item.state='ready'
            item.preparation=Preparation.objects.create(
                owner=self.guest, kind='result', state='ready', expires_at=timezone.now()+timedelta(days=1),
            )
            item.save()
        detail=self.client.get(f'/batches/{job.pk}/status/').json()
        self.assertIsNone(detail['continue_url'])
        self.assertTrue(all(row['url'].endswith(f'?batch={job.pk}') for row in detail['items']))
        response=self.client.post(f'/batches/{job.pk}/publish/',{'items':[{'id':detail['items'][0]['id']}]},
                                  content_type='application/json')
        self.assertEqual(response.status_code,409)
        self.assertEqual(Paper.objects.count(),0)

    def test_failed_result_links_to_repair_without_retrying_invalid_content(self):
        job,_=self.create(('one.pdf',))
        job.kind='result';job.state='failed';job.save()
        item=job.items.get()
        item.state='failed';item.input_sha256='a'*64
        item.preparation=Preparation.objects.create(
            owner=self.guest,kind='result',state='failed',expires_at=timezone.now()+timedelta(days=1),
            validation={'format':'gareader.repair','issues':[{'code':'PKG_REQUIRED','message':'缺少文件'}]},
        )
        item.save()
        detail=self.client.get(f'/batches/{job.pk}/status/').json()
        self.assertFalse(detail['retry_available'])
        self.assertEqual(detail['continue_url'],f'/results/{item.preparation_id}/?batch={job.pk}')
        self.assertEqual(detail['items'][0]['repair_url'],f'/results/{item.preparation_id}/repair/')
        self.assertEqual(self.client.post(f'/batches/{job.pk}/retry/').status_code,400)

    def test_single_task_opens_next_step_without_an_automatic_download(self):
        job,_=self.create(('one.pdf',))
        job.state='completed';job.save()
        item=job.items.get()
        item.state='ready'
        item.preparation=Preparation.objects.create(
            owner=self.guest,kind='task',state='ready',expires_at=timezone.now()+timedelta(days=1),
            metadata={'original_filename':'one.pdf','document_type':'paper'},
        )
        item.save()
        state=self.client.get(f'/batches/{job.pk}/status/').json()
        self.assertEqual(state['continue_url'],f'/tasks/{item.preparation_id}/?batch={job.pk}')
        self.assertTrue(state['items'][0]['download_url'].endswith('/download/'))
        page=self.client.get(state['continue_url']+'&download=1')
        self.assertContains(page,'下一步：上传结果包')
        self.assertNotContains(page,'data-auto-download')

def StandardMetadataGuestIsRegistered(user):
    from .category_policy import registered_reader
    return registered_reader(user)

class EnvelopeTests(SimpleTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def envelope(self,entries=None,extra=None):
        key=str(uuid.uuid4());raw=b'not-a-result-zip';entry={'item_id':key,'path':'results/'+key+'.gareader.zip','source_sha256':'a'*64,'sha256':hashlib.sha256(raw).hexdigest(),'original_filename':'same.pdf'}
        entries=entries or [entry];path=self.root/(uuid.uuid4().hex+'.zip')
        with ZipFile(path,'w',ZIP_DEFLATED) as archive:
            archive.writestr('batch-results.json',json.dumps({'format':'gareader.batch-results','version':'1.0','items':entries}))
            for item in entries:archive.writestr(item['path'],raw)
            if extra:archive.writestr(*extra)
        return path,entry
    def test_explicit_envelope_and_per_child_hash(self):
        path,item=self.envelope();self.assertEqual(inspect_envelope(path)[0],item)
        self.assertEqual(extract_child(path,item,self.root/'child.zip'),item['sha256'])
        wrong={**item,'sha256':'f'*64}
        with self.assertRaises(PackageError):extract_child(path,wrong,self.root/'bad.zip')
    def test_reject_task_extra_nested_paths_duplicates_and_unknown_format(self):
        path=self.root/'task.zip'
        with ZipFile(path,'w') as archive:archive.writestr('batch-task.json','{}')
        with self.assertRaises(PackageError):inspect_envelope(path)
        path,item=self.envelope(extra=('other.zip',b'extra'))
        with self.assertRaises(PackageError):inspect_envelope(path)
        for name in ['../escape.zip','results/nested/other.zip']:
            entry={**item,'path':name};path,_=self.envelope([entry])
            with self.assertRaises(PackageError):inspect_envelope(path)
        path=self.root/'legacy.zip'
        with ZipFile(path,'w') as archive:archive.writestr('article.json','{}')
        self.assertIsNone(inspect_envelope(path))
