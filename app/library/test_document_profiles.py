"""Profile contract regression cases. Native E2E remains a separate acceptance step."""
import copy,json,tempfile,uuid
from pathlib import Path
from zipfile import ZipFile
from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase,TestCase,override_settings
from .production_kit.tools import document_profiles as profiles, gareader_toolkit as kit
from .result_packages import build_task,build_empty_kit
from .batches import new_job
from .models import BatchJob
from .identity import create_anonymous_reader
from .standard_articles import render_body


def article():
    units=[];rows=[]
    for page in range(2):
        uid='page-'+str(page)
        units.append({'id':uid,'kind':'paragraph','provenance':'source',
          'source_refs':[{'source_id':'source','page_index':page}],
          'text':{'source':[{'t':'text','value':'Coordinate System is used.'}],
                  'zh':[{'t':'strong','value':'坐标系'},{'t':'text','value':'用于定位。'}]}})
        rows.append({'source_id':'source','page_index':page,'after_unit':uid,'terms':[{'source':'Coordinate System','zh':'坐标系'}]})
    return {'document_type':'specification','version':'1.2','mode':'translated','source_language':'en',
            'sources':[{'id':'source','role':'primary','media_type':'application/pdf','page_count':2}],
            'units':units,'page_keywords':rows}


class SpecificationTermsTests(SimpleTestCase):
    def test_same_term_on_two_pages_is_allowed(self):
        profiles.validate(article(),kit.fail)

    def test_empty_page_terms_do_not_make_empty_table(self):
        a=article();a['page_keywords'][1]['terms']=[];profiles.validate(a,kit.fail)
        self.assertEqual(profiles.render(a['page_keywords'][1]),'')

    def test_three_to_eight_is_recommendation_not_hard_count(self):
        a=article();a['page_keywords'][0]['terms']=[];source=[];target=[]
        for i in range(9):
            src='term'+str(i);zh='术语'+str(i);source.append({'t':'text','value':src+' '});target.append({'t':'strong','value':zh})
            a['page_keywords'][0]['terms'].append({'source':src,'zh':zh})
        a['units'][0]['text']={'source':source,'zh':target};profiles.validate(a,kit.fail)
        self.assertFalse(profiles.profile('specification')['recommendation_is_limit'])

    def test_page_mismatch_missing_duplicate_and_wrong_last_unit_rejected(self):
        for mode in ['source','page','duplicate','missing','anchor']:
            a=article()
            if mode=='source':a['page_keywords'][0]['source_id']='other'
            if mode=='page':a['page_keywords'][0]['page_index']=999
            if mode=='duplicate':a['page_keywords'].append(copy.deepcopy(a['page_keywords'][0]))
            if mode=='missing':a['page_keywords'].pop()
            if mode=='anchor':a['page_keywords'][0]['after_unit']='page-1'
            with self.subTest(mode=mode),self.assertRaises(kit.Invalid):profiles.validate(a,kit.fail)

    def test_duplicate_in_one_page_or_inconsistent_translation_rejected(self):
        a=article();a['page_keywords'][0]['terms']*=2
        with self.assertRaisesRegex(kit.Invalid,'SPEC_TERM'):profiles.validate(a,kit.fail)
        a=article();a['units'][1]['text']['zh'][0]['value']='坐标系统';a['page_keywords'][1]['terms'][0]['zh']='坐标系统'
        with self.assertRaisesRegex(kit.Invalid,'SPEC_TERM_CONSISTENCY'):profiles.validate(a,kit.fail)

    def test_invented_term_and_missing_highlight_rejected(self):
        a=article();a['page_keywords'][0]['terms'][0]['source']='Not in source'
        with self.assertRaisesRegex(kit.Invalid,'SPEC_TERM_TEXT'):profiles.validate(a,kit.fail)
        a=article();a['units'][0]['text']['zh'][0]['t']='text'
        with self.assertRaisesRegex(kit.Invalid,'SPEC_TERM_EMPHASIS'):profiles.validate(a,kit.fail)

    def test_no_guessed_docx_pages(self):
        a=article();a['sources'][0]['media_type']='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        with self.assertRaisesRegex(kit.Invalid,'SPEC_PAGES'):profiles.validate(a,kit.fail)

    def test_no_unpaged_specification(self):
        a=article()
        for unit in a['units']:unit['source_refs'][0]['page_index']=None
        a['page_keywords']=[]
        with self.assertRaisesRegex(kit.Invalid,'SPEC_PAGES'):profiles.validate(a,kit.fail)

    def test_render_escapes_terms_and_does_not_claim_source_unit(self):
        row=article()['page_keywords'][0];row['terms'][0]={'source':'<img src=x onerror=alert(1)>','zh':'<script>bad</script>'}
        text=profiles.render(row,'ar');self.assertNotIn('<script>',text);self.assertNotIn('<img',text)
        self.assertIn('&lt;script&gt;',text);self.assertIn('lang="ar"',text);self.assertNotIn('data-unit=',text)
        self.assertIn('原文第 1 页',text)

    def test_manifest_type_mismatch_is_rejected_and_old_paper_is_valid(self):
        profiles.validate_manifest({}, {}, kit.fail)
        with self.assertRaisesRegex(kit.Invalid,'DOCUMENT_TYPE'):profiles.validate_manifest(article(),{},kit.fail)
        profiles.validate_manifest(article(),{'document_type':'specification'},kit.fail)

    def test_old_article_content_still_valid_without_profile_fields(self):
        with ZipFile(settings.ROOT/'app/resources/v5/zh_standard.gareader.zip') as z:
            files={n:z.read(n) for n in z.namelist()}
        a,_=kit.validate_content(files);self.assertNotIn('document_type',a);self.assertEqual(profiles.by_anchor(a),{})

    def test_new_fields_are_versioned_and_disallowed_on_paper(self):
        with ZipFile(settings.ROOT/'app/resources/v5/zh_standard.gareader.zip') as z:a=json.loads(z.read('article.json'))
        a.update(document_type='specification',page_keywords=[])
        with self.assertRaises(kit.Invalid):kit.schema_check(a,'article.schema.json')
        a['version']='1.2';kit.schema_check(a,'article.schema.json')
        a['document_type']='paper'
        with self.assertRaises(kit.Invalid):kit.schema_check(a,'article.schema.json')

    def test_server_and_offline_render_same_terms_without_new_source_units(self):
        with ZipFile(settings.ROOT/'app/resources/v5/zh_standard.gareader.zip') as z:
            files={n:z.read(n) for n in z.namelist()}
        a=json.loads(files['article.json']);old_body,old_nav=render_body(a)
        uid=a['units'][0]['id'];a.update(document_type='specification',version='1.2',page_keywords=[
            {'source_id':'fixture','page_index':0,'after_unit':uid,'terms':[{'source':'Fixture term','zh':'示例术语'}]}])
        body,nav=render_body(a);old=BeautifulSoup(old_body,'html.parser');new=BeautifulSoup(body,'html.parser')
        self.assertEqual([str(e) for e in old.select('.standard-unit')],[str(e) for e in new.select('.standard-unit')])
        self.assertEqual(nav,old_nav);self.assertIsNone(new.select_one('.page-keywords').find_parent(class_='standard-unit'))
        offline=BeautifulSoup(kit.render(a,files,''),'html.parser')
        self.assertEqual(str(new.select_one('.page-keywords')),str(offline.select_one('.page-keywords')))
        self.assertIn('原创规范格式示例',offline.get_text())

    def test_task_modes_keep_source_bytes_and_separate_kit_profiles(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with ZipFile(settings.ROOT/'app/resources/v5/zh_standard.gareader.zip') as z:
                source=next(n for n in z.namelist() if n.startswith('sources/') and n.endswith('.pdf'));raw=z.read(source)
            path=root/'source.pdf';path.write_bytes(raw)
            for mode in profiles.LABELS:
                task=build_task(path,'source.pdf',root/(mode+'.zip'),document_type=mode)
                self.assertEqual(task['document_type'],mode)
                with ZipFile(root/(mode+'.zip')) as z:
                    self.assertEqual(z.read('input/original.pdf'),raw)
                    self.assertIn(('document_type='+mode).encode(),z.read('START_HERE.md'))
                    self.assertIn('rules/SPECIFICATION_TRANSLATION.md',z.namelist())
                build_empty_kit(root/(mode+'-empty.zip'),document_type=mode)
                with ZipFile(root/(mode+'-empty.zip')) as z:
                    self.assertEqual(json.loads(z.read('document-profile.json'))['document_type'],mode)
                    self.assertFalse(any(n.startswith('input/') for n in z.namelist()))


class DocumentProfileBatchTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings=override_settings(DATA_DIR=Path(self.temp.name));self.settings.enable();self.addCleanup(self.settings.disable)
        self.user=User.objects.create_user('profile-member',password='fixture-only');self.client.force_login(self.user)
    def request_data(self,mode='specification'):
        return {'kind':'task','files':[{'name':'same.pdf','size':100},{'name':'same.pdf','size':200}],
                'client_key':str(uuid.uuid4()),'document_type':mode}

    def test_profile_survives_receipt_and_idempotency_and_cannot_switch_same_request(self):
        data=self.request_data();r=self.client.post('/batches/',json.dumps(data),content_type='application/json')
        self.assertEqual(r.status_code,201);job=BatchJob.objects.get(pk=r.json()['id'])
        self.assertTrue(all(s['document_type']=='specification' for s in job.specs))
        self.assertEqual(r.json()['document_type'],'specification')
        again=self.client.post('/batches/',json.dumps(data),content_type='application/json');self.assertEqual(again.json()['id'],str(job.pk))
        data['document_type']='paper';self.assertEqual(self.client.post('/batches/',json.dumps(data),content_type='application/json').status_code,400)

    def test_legacy_request_defaults_to_paper_without_rewriting_old_specs(self):
        data=self.request_data();data.pop('document_type')
        r=self.client.post('/batches/',json.dumps(data),content_type='application/json');self.assertEqual(r.status_code,201)
        job=BatchJob.objects.get(pk=r.json()['id']);self.assertEqual(job.specs,data['files']);self.assertEqual(r.json()['document_type'],'paper')

    def test_invalid_type_and_result_manual_type_rejected(self):
        for mode in [None,{},'S3D','spec','']:
            data=self.request_data(mode);self.assertEqual(self.client.post('/batches/',json.dumps(data),content_type='application/json').status_code,400)
        data=self.request_data();data.update(kind='result',files=[{'name':'a.zip','size':100}])
        self.assertEqual(self.client.post('/batches/',json.dumps(data),content_type='application/json').status_code,400)

    def test_guest_initial_task_still_allowed_and_other_owner_cannot_read(self):
        guest=create_anonymous_reader();job=new_job(guest,'task',[{'name':'one.pdf','size':100}],uuid.uuid4(),document_type='specification')
        self.assertEqual(self.client.get(f'/batches/{job.pk}/status/').status_code,404)
        self.client.force_login(guest);self.assertEqual(self.client.get(f'/batches/{job.pk}/status/').json()['document_type'],'specification')

    def test_independent_upload_choices_and_typed_workflows(self):
        from .models import MaterialType
        for kind, label in MaterialType.choices:
            home = BeautifulSoup(self.client.get('/', {'material_type': kind}).content, 'html.parser')
            self.assertEqual(home.select_one('.sitebar a.primary')['href'], '/upload/')
        chooser = BeautifulSoup(self.client.get('/upload/').content, 'html.parser')
        paths = chooser.select('.upload-paths > a')
        self.assertEqual([link['href'] for link in paths], ['#choose-type', '/upload/?step=3'])
        cards = chooser.select('.upload-kind')
        self.assertEqual([card['data-kind'] for card in cards], list(MaterialType.values))
        self.assertTrue(all(card.select_one('svg use') for card in cards))
        self.assertIsNone(chooser.select_one('input[type=file]'))
        for card in cards:
            kind = card['data-kind']
            view = BeautifulSoup(self.client.get(card['href']).content, 'html.parser')
            self.assertEqual(view.h1.get_text(strip=True), '上传' + MaterialType(kind).label)
            if kind == 'schematic':
                self.assertIsNone(view.select_one('[data-batch-submit]'))
            else:
                self.assertEqual(view.select_one('[name=document_type]')['value'], kind)
                self.assertIsNone(view.select_one('[name=material_type]'))
                result = BeautifulSoup(self.client.get(card['href'] + '?step=3').content, 'html.parser')
                self.assertEqual(result.select_one('[name=material_type]')['value'], kind)
                self.assertIsNone(result.select_one('[name=source]'))
                handoff = BeautifulSoup(self.client.get(card['href'] + '?step=2').content, 'html.parser')
                self.assertIsNotNone(handoff.select_one(f'a[href="/materials/{kind}-toolkit.zip"]'))
                self.assertEqual(MaterialType.for_package(kind),kind)
