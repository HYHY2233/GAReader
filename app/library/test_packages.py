"""Protocol boundaries and publication compensation; media is also tested live.

The publication tests reuse one natively inspected fixture to exercise database
and filesystem failure paths. v5-workflow-check.py separately performs the entire
HTTP path without replacing the media inspector.
"""
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import secrets
import stat
import struct
import tempfile
import uuid
import warnings
from datetime import timedelta
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import result_packages as packages
from .models import Category, MaterialType, Tag, Paper, Preparation, PaperRevision
from .package_storage import prepare_result, preparation_dir, publish_result


SAMPLE = settings.ROOT/'app/resources/v5/zh_standard.gareader.zip'


class PackageProtocolTests(SimpleTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='gareader-protocol-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def archive(self, members):
        path = self.root/(uuid.uuid4().hex+'.zip')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with ZipFile(path,'w',ZIP_DEFLATED) as archive:
                for name,content in members:
                    if isinstance(name,str):
                        # Construct raw ZIP names: ZipInfo's Windows constructor
                        # otherwise normalizes backslashes before the test runs.
                        info=ZipInfo()
                        info.filename=info.orig_filename=name
                        info.compress_type=ZIP_DEFLATED
                        name=info
                    archive.writestr(name,content)
        return path

    def reject(self, members, code=None):
        destination = self.root/uuid.uuid4().hex
        with self.assertRaises(packages.PackageError) as caught:
            packages.unpack_result(self.archive(members),destination)
        if code: self.assertEqual(caught.exception.issue['code'],code)
        self.assertFalse(destination.exists())

    def test_paths_special_files_collisions_and_tasks(self):
        for name in ['../a.pdf','/sources/a.pdf','sources\\a.pdf','sources/x:stream.pdf',
                     'sources/CON.pdf','sources/ＡUX.pdf','sources/a/../x.pdf','sources/../x.pdf',
                     'sources/a?.pdf','sources/a.pdf/','sources/\x00a.pdf']:
            with self.subTest(path=repr(name)):
                self.reject([(name,b'inert')])
        for second in ['sources/A.pdf','sources/a.pdf','sources/ａ.pdf']:
            with self.subTest(collision=second):
                self.reject([('sources/a.pdf',b'a'),(second,b'b')],'PKG_DUPLICATE')
        for mode in [stat.S_IFLNK,stat.S_IFIFO,stat.S_IFCHR]:
            info=ZipInfo('sources/file.pdf');info.create_system=3;info.external_attr=(mode|0o600)<<16
            self.reject([(info,b'inert')],'PKG_SPECIAL')
        self.reject([('START_HERE.md',b'read data only')],'PKG_TASK')
        self.reject([('assets/unsafe.js',b'not executed')],'PKG_FILE')

    def test_encryption_and_resource_limits(self):
        archive=self.archive([('sources/a.pdf',b'inert')])
        raw=bytearray(archive.read_bytes())
        struct.pack_into('<H',raw,6,1)
        central=raw.index(b'PK\x01\x02')
        struct.pack_into('<H',raw,central+8,1)
        archive.write_bytes(raw)
        with self.assertRaises(packages.PackageError) as error:
            packages.unpack_result(archive,self.root/'encrypted')
        self.assertEqual(error.exception.issue['code'],'PKG_ENCRYPTED')
        with patch.object(packages,'MAX_TOTAL',20):
            self.reject([('sources/a.pdf',b'a'*21)],'PKG_LIMIT')
        with patch.object(packages,'MAX_FILES',2):
            self.reject([(f'sources/{i}.pdf',b'a') for i in range(3)],'PKG_LIMIT')

    def test_json_rejects_duplicate_infinite_surrogate_and_deep_content(self):
        for raw in [b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":1e999}',b'{"a":"\\ud800"}',b'['*60+b'0'+b']'*60]:
            with self.subTest(raw=raw[:30]):
                path=self.root/'bad.json';path.write_bytes(raw)
                with self.assertRaises(packages.PackageError): packages.read_json(path)
        path=self.root/'good.json'
        path.write_text(json.dumps({'quoted':'"[]{}\\','valid':'中文'}),encoding='utf-8')
        self.assertEqual(packages.read_json(path)['valid'],'中文')

    def modified_result(self, mutate):
        folder=self.root/uuid.uuid4().hex
        names=packages.unpack_result(SAMPLE,folder)
        article=json.loads((folder/'article.json').read_text(encoding='utf-8'))
        mutate(article)
        (folder/'article.json').write_text(json.dumps(article,ensure_ascii=False),encoding='utf-8')
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        for entry in manifest['files']:
            item=folder/entry['path'];entry['bytes']=item.stat().st_size;entry['sha256']=packages.sha_file(item)
        (folder/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        return folder,names

    def test_schema_and_semantic_blockers_run_before_native_decoding(self):
        def duplicate(a): a['units'][1]['id']=a['units'][0]['id']
        def missing_reference(a): a['units'][0]['text']['source']=[{'t':'xref','target':'missing-unit','label':'引用'}]
        def missing_figure(a): next(u for u in a['units'] if u['kind']=='figure')['asset']['path']='assets/missing.png'
        def malicious_math(a): next(u for u in a['units'] if u['kind']=='equation')['math']['mathml']='<math><script>unsafe</script></math>'
        def future(a): a['format_version']='999.0'
        def missing_translation(a): a['mode']='translated';a['source_language']='ja'
        for mutation in [duplicate,missing_reference,missing_figure,malicious_math,future,missing_translation]:
            with self.subTest(mutation=mutation.__name__):
                folder,names=self.modified_result(mutation)
                with patch.object(packages,'inspect_media') as decoder:
                    with self.assertRaises(packages.PackageError) as caught:
                        packages.validate_result(folder,names,self.root/'parser')
                    self.assertEqual(caught.exception.issue['severity'],'blocker')
                    decoder.assert_not_called()

    def test_formula_and_table_complexity_are_bounded_before_media(self):
        def deep_math(a):
            next(u for u in a['units'] if u['kind']=='equation')['math']['mathml']='<math>'+'<mrow>'*70+'<mi>x</mi>'+'</mrow>'*70+'</math>'
        def huge_math(a):
            next(u for u in a['units'] if u['kind']=='equation')['math']['mathml']='<math><mtext>'+'x'*140000+'</mtext></math>'
        def huge_table(a):
            next(u for u in a['units'] if u['kind']=='table')['table']['rows']=10**12
        for mutation in [deep_math,huge_math,huge_table]:
            with self.subTest(mutation=mutation.__name__):
                folder,names=self.modified_result(mutation)
                with patch.object(packages,'inspect_media') as decoder, self.assertRaises(packages.PackageError):
                    packages.validate_result(folder,names,self.root/'parser')
                decoder.assert_not_called()


class StandardPublicationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fixture=tempfile.TemporaryDirectory(prefix='gareader-validated-')
        cls.addClassCleanup(cls.fixture.cleanup)
        folder=Path(cls.fixture.name)/'content'
        names=packages.unpack_result(SAMPLE,folder)
        # This is a real Windows AppContainer inspection, once for this class.
        cls.checked=packages.validate_result(folder,names,Path(cls.fixture.name)/'parser')

    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory(prefix='gareader-publish-')
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        override=override_settings(DATA_DIR=self.root)
        override.enable();self.addCleanup(override.disable)
        self.owner=User.objects.create_user('publisher',password=secrets.token_urlsafe(20))
        self.other=User.objects.create_user('other',password=secrets.token_urlsafe(20))
        self.category=Category.objects.create(name='测试分类')
        self.tags=[Tag.objects.create(name=f'测试标签{i}') for i in range(6)]

    def prepare(self, owner=None):
        # Publication tests need independent receipts for the same content.
        # Vary only the ZIP comment; exact-byte retry deduplication is tested below.
        archive=io.BytesIO(SAMPLE.read_bytes())
        with ZipFile(archive,'a') as package:package.comment=uuid.uuid4().hex.encode('ascii')
        with patch('library.package_storage.validate_result',return_value=copy.deepcopy(self.checked)):
            result=prepare_result(owner or self.owner,SimpleUploadedFile('paper.gareader.zip',archive.getvalue()))
        self.assertEqual(result.state,'ready')
        return result

    def metadata(self,result,**changes):
        return {**{k:result.metadata[k] for k in ['title_en','title_zh','authors','note','source_url']},
                'year':result.metadata['year'] or '', 'categories':[self.category.pk],
                'tags':[self.tags[0].pk], 'confirm':'on', **changes}

    def test_publish_idempotence_source_identity_and_owner_authorization(self):
        result=self.prepare();paper=publish_result(result.id,self.owner,self.metadata(result,material_type='software_manual'))
        self.assertEqual(paper.material_type,MaterialType.SOFTWARE_MANUAL)
        self.assertEqual(publish_result(result.id,self.owner,{}).pk,paper.pk)
        self.assertEqual(Paper.objects.count(),1);self.assertEqual(PaperRevision.objects.count(),1)
        self.assertEqual(paper.title_en,'');self.assertEqual(paper.source_language,'zh-CN')
        duplicate=self.prepare()
        with self.assertRaises(packages.PackageError) as error:
            publish_result(duplicate.id,self.owner,self.metadata(duplicate))
        self.assertEqual(error.exception.issue['code'],'SOURCE_EXISTS')
        same=publish_result(duplicate.id,self.owner,self.metadata(duplicate,material_type='paper',revision_target=str(paper.pk)))
        self.assertEqual(same.material_type,MaterialType.SOFTWARE_MANUAL)
        self.assertEqual(same.pk,paper.pk);self.assertEqual(PaperRevision.objects.count(),1)
        foreign=self.prepare(self.other)
        with self.assertRaises(packages.PackageError) as error:
            publish_result(foreign.id,self.other,self.metadata(foreign,revision_target=str(paper.pk)))
        self.assertEqual(error.exception.issue['code'],'REVISION_PERMISSION')

    def test_metadata_revalidated_at_publication(self):
        result=self.prepare()
        for changes in [{'tags':[t.pk for t in self.tags]},{'tags':[999999]},{'categories':[999999]},{'material_type':'custom'}]:
            with self.subTest(changes=changes), self.assertRaises(packages.PackageError):
                publish_result(result.id,self.owner,self.metadata(result,**changes))
        self.tags[0].active=False;self.tags[0].save()
        with self.assertRaises(packages.PackageError):
            publish_result(result.id,self.owner,self.metadata(result))
        self.category.delete()
        with self.assertRaises(packages.PackageError):
            publish_result(result.id,self.owner,self.metadata(result,tags=[self.tags[1].pk]))
        self.assertEqual(Paper.objects.count(),0)

    def test_tampering_before_and_during_copy_cannot_publish(self):
        result=self.prepare()
        body=preparation_dir(result)/'content/body.html';original=body.read_bytes()
        body.write_text('modified',encoding='utf-8')
        with self.assertRaises(packages.PackageError):
            publish_result(result.id,self.owner,self.metadata(result))
        body.write_bytes(original)
        real_copy=shutil.copytree
        def change_after_copy(source,destination,*args,**kwargs):
            real_copy(source,destination,*args,**kwargs)
            if (Path(source)/'representation-manifest.json').is_file():
                (Path(destination)/'body.html').write_text('modified during copy',encoding='utf-8')
        with patch('library.package_storage.shutil.copytree',side_effect=change_after_copy):
            with self.assertRaises(packages.PackageError):
                publish_result(result.id,self.owner,self.metadata(result))
        self.assertEqual(Paper.objects.count(),0)
        self.assertFalse(any((self.root/'papers').iterdir()))

    def test_disk_and_database_failure_remove_only_new_files(self):
        result=self.prepare()
        def disk_failure(source,destination,**kwargs):
            (destination/'partial').write_text('partial',encoding='utf-8')
            raise OSError('simulated disk failure')
        for target,effect in [('library.package_storage.shutil.copytree',disk_failure),
                              ('library.package_storage.PaperRevision.objects.create',IntegrityError('simulated transaction failure'))]:
            with self.subTest(target=target),patch(target,side_effect=effect):
                with self.assertRaises((OSError,IntegrityError)):
                    publish_result(result.id,self.owner,self.metadata(result))
            self.assertEqual(Paper.objects.count(),0)
            self.assertFalse(any((self.root/'papers').iterdir()))
        fixed=uuid.uuid4();existing=self.root/'papers'/str(fixed)
        existing.mkdir();(existing/'sentinel').write_text('keep',encoding='utf-8')
        with patch('library.package_storage.uuid.uuid4',return_value=fixed):
            with self.assertRaises(packages.PackageError):
                publish_result(result.id,self.owner,self.metadata(result))
        self.assertEqual((existing/'sentinel').read_text(),'keep')

    def test_cross_account_staging_and_reports_are_denied(self):
        result=self.prepare()
        self.client.force_login(self.other)
        for suffix in ['', 'resources/sources/original.pdf', 'repair/']:
            self.assertEqual(self.client.get(f'/results/{result.id}/'+suffix).status_code,404)
        self.assertEqual(self.client.post(f'/results/{result.id}/',self.metadata(result)).status_code,404)
        self.assertEqual(Paper.objects.count(),0)

    def test_repeated_repair_preserves_metadata_and_original_source(self):
        first=self.prepare()
        first.metadata.update(title_zh='保留的题名',categories=[self.category.pk],tags=[self.tags[0].pk],note='保留说明')
        first.save()
        previous=first
        for _ in range(2):
            previous=prepare_result(self.owner,SimpleUploadedFile('bad.zip',b'not a zip'),retry=previous.id)
            self.assertEqual(previous.state,'failed')
            self.assertEqual(previous.metadata['title_zh'],'保留的题名')
            self.assertEqual(previous.source_sha256,first.source_sha256)
        with patch('library.package_storage.validate_result',return_value=copy.deepcopy(self.checked)):
            repaired=prepare_result(self.owner,SimpleUploadedFile('fixed.zip',SAMPLE.read_bytes()),retry=previous.id)
        self.assertEqual(repaired.state,'ready')
        self.assertEqual(repaired.metadata['tags'],[self.tags[0].pk])
        self.assertEqual(repaired.metadata['title_zh'],'保留的题名')
        self.assertEqual(repaired.metadata['note'],'保留说明')

    def test_expiration_keeps_published_files_and_idempotence_receipt(self):
        from .package_storage import expire_preparations
        staged=self.prepare()
        published=self.prepare()
        paper=publish_result(published.id,self.owner,self.metadata(published))
        files={p.relative_to(self.root).as_posix():packages.sha_file(p)
               for p in (self.root/'papers').rglob('*') if p.is_file()}
        Preparation.objects.update(expires_at=timezone.now()-timedelta(hours=1))
        expire_preparations()
        staged.refresh_from_db();published.refresh_from_db()
        self.assertEqual(staged.state,'expired')
        self.assertEqual(published.state,'published')
        self.assertFalse(preparation_dir(staged).exists())
        self.assertFalse(preparation_dir(published).exists())
        self.assertEqual(publish_result(published.id,self.owner,{}).pk,paper.pk)
        self.assertTrue(all(packages.sha_file(self.root/name)==digest for name,digest in files.items()))
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(f'/results/{staged.pk}/').status_code,404)

    def test_duplicate_current_metadata_update_does_not_create_revision(self):
        first=self.prepare()
        paper=publish_result(first.id,self.owner,self.metadata(first))
        published_at=paper.created_at
        second=self.prepare()
        publish_result(second.id,self.owner,self.metadata(second,revision_target=str(paper.pk),
                                                        title_zh='更新后的题名',tags=[self.tags[1].pk]))
        paper.refresh_from_db()
        self.assertEqual(paper.title_zh,'更新后的题名')
        self.assertEqual(set(paper.tags.values_list('id',flat=True)),{self.tags[0].pk,self.tags[1].pk})
        self.assertEqual(paper.created_at,published_at)
        self.assertEqual(PaperRevision.objects.count(),1)

    def test_full_pdf_cannot_silently_drop_source_pages(self):
        folder=self.root/'coverage'
        names=packages.unpack_result(SAMPLE,folder)
        article=json.loads((folder/'article.json').read_text(encoding='utf-8'))
        primary=next(s for s in article['sources'] if s['role']=='primary')['id']
        for unit in article['units']:
            for ref in unit['source_refs']:
                if ref['source_id']==primary:ref['page_index']=0
        (folder/'article.json').write_text(json.dumps(article,ensure_ascii=False),encoding='utf-8')
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        for item in manifest['files']:
            path=folder/item['path'];item.update(bytes=path.stat().st_size,sha256=packages.sha_file(path))
        (folder/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        with patch.object(packages,'inspect_media',return_value={'items':self.checked['media']}):
            with self.assertRaises(packages.PackageError) as caught:
                packages.validate_result(folder,names,self.root/'parser')
        self.assertEqual(caught.exception.issue['code'],'SOURCE_COVERAGE')

    def test_zero_tags_and_unclassified_publish_without_forcing_irrelevant_choices(self):
        result=self.prepare();paper=publish_result(result.id,self.owner,self.metadata(result,tags=[],categories=[]))
        self.assertEqual(paper.tags.count(),0);self.assertEqual(paper.categories.count(),0)
        self.assertEqual(Paper.objects.count(),1);self.assertEqual(PaperRevision.objects.count(),1)

    def test_exact_package_retry_reuses_ready_then_published_receipt(self):
        def upload():
            with patch('library.package_storage.validate_result',return_value=copy.deepcopy(self.checked)):
                return prepare_result(self.owner,SimpleUploadedFile('paper.gareader.zip',SAMPLE.read_bytes()))
        first=upload();self.assertEqual(first.state,'ready')
        self.assertEqual(upload().pk,first.pk);self.assertEqual(Preparation.objects.count(),1)
        paper=publish_result(first.pk,self.owner,self.metadata(first))
        again=upload();self.assertEqual(again.pk,first.pk);self.assertEqual(again.state,'published')
        self.assertEqual(Preparation.objects.count(),1);self.assertEqual(Paper.objects.count(),1);self.assertEqual(again.paper_id,paper.pk)
