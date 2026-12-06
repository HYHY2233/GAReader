import copy
import json
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .batch_views import describe
from .models import BatchJob, BatchItem, Preparation
from .production_kit.tools import gareader_toolkit as kit, reference_integrity as guard
from .result_packages import validate_result


FIXTURES = json.loads((Path(__file__).parent/'testdata/reference-integrity-fixtures.json').read_text('utf-8'))['cases']


def unit(text, uid='ref-1', kind='reference'):
    return {'id': uid, 'kind': kind, 'provenance': 'source',
            'text': {'source': [{'t': 'text', 'value': text}], 'zh': None},
            'source_refs': [{'source_id': 'source-1', 'page_index': 15, 'locator': 'reference', 'precision': 'page'}]}


def bad_files():
    files = kit.load_files(kit.ROOT/'examples/minimal_result')
    article = json.loads(files['article.json'])
    reference = copy.deepcopy(next(u for u in article['units'] if u['kind'] == 'paragraph'))
    reference.update(id='ref-corrupt', kind='reference', text={'source': [{'t': 'text', 'value': FIXTURES[0]['text']}], 'zh': None})
    article['units'].append(reference)
    files['article.json'] = json.dumps(article, ensure_ascii=False).encode('utf-8')
    manifest = json.loads(files['manifest.json'])
    for row in manifest['files']:
        row['bytes'] = len(files[row['path']]); row['sha256'] = kit.sha(files[row['path']])
    files['manifest.json'] = json.dumps(manifest).encode('utf-8')
    return files


class ReferenceIntegrityTests(SimpleTestCase):
    def test_six_independently_supplied_regression_fixtures(self):
        for case in FIXTURES:
            with self.subTest(case=case['name']):
                self.assertEqual(guard.inspect_latin_reference(case['text'])['codes'], case['expected_codes'])

    def test_formula_code_and_symbol_table_are_not_prose(self):
        bad = FIXTURES[0]['text']
        units = [unit(bad, 'equation-1', 'equation'), unit(bad, 'table-1', 'table'), unit(bad, 'paragraph-1', 'paragraph')]
        ref = unit('');ref['text']['source'] = [{'t':'code','value':bad}, {'t':'math','mathml':'<math/>','alt':bad}]
        units.append(ref)
        report = guard.inspect_article({'units':units})
        self.assertEqual(report['references_checked'],1);self.assertEqual(report['flagged_units'],0)

    def test_subscripts_accents_initials_and_numeric_doi_continuation(self):
        clean = FIXTURES[2]['text'];before,after=clean.split('CO2',1)
        ref=unit('');ref['text']['source']=[{'t':'text','value':before+'CO'},{'t':'sub','value':'2'},{'t':'text','value':after}]
        refs=[ref,unit(FIXTURES[3]['text'].replace('/36442','/\n36442'),'ref-2'),unit(FIXTURES[4]['text'],'ref-3'),unit(FIXTURES[5]['text'],'ref-4')]
        self.assertEqual(guard.inspect_article({'units':refs})['flagged_units'],0)

    def test_warning_location_progress_and_no_content_mutation(self):
        article={'units':[unit(FIXTURES[0]['text']),unit(FIXTURES[1]['text'],'ref-2')]};original=copy.deepcopy(article);ticks=[]
        result=guard.inspect_article(article,lambda n,total:ticks.append((n,total)))
        self.assertEqual(result['status'],'review_required');self.assertEqual(result['flagged_units'],2)
        self.assertEqual(result['warnings'][0]['page_numbers'],[16]);self.assertEqual(result['warnings'][0]['path'],'article.json/units/0/text/source')
        self.assertEqual(ticks,[(1,2),(2,2)]);self.assertEqual(article,original)
        self.assertTrue(all(w['severity']=='warning' for w in result['warnings']))

    def test_encoding_and_broken_url_are_warnings_not_repairs(self):
        result=guard.inspect_article({'units':[unit('An article. h t t p s ://example.org/ \ufffd \ue001')]})
        self.assertEqual({w['code'] for w in result['warnings']},{'SOURCE_URL_FRAGMENTATION','SOURCE_REPLACEMENT_CHARACTER','SOURCE_PRIVATE_USE'})

    def test_warning_payload_is_bounded_without_hiding_total(self):
        report=guard.inspect_article({'units':[unit(FIXTURES[0]['text'],f'ref-{i}') for i in range(110)]})
        self.assertEqual(report['flagged_units'],110);self.assertEqual(report['warning_count'],110)
        self.assertEqual(len(report['warnings']),guard.MAX_WARNINGS+1)
        self.assertEqual(report['warnings'][-1]['code'],'SOURCE_REFERENCE_WARNING_LIMIT')

    def test_existing_structural_pass_does_not_suppress_tool_or_server_warning(self):
        files=bad_files();article,_=kit.validate_content(files)
        self.assertEqual(guard.inspect_article(article)['flagged_units'],1)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            for name,data in files.items():
                p=folder/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            # Native media decoding is unchanged and intentionally stubbed in this
            # focused propagation test; real offline old/new E01 checks are separate.
            with patch.object(kit,'validate_native',return_value={'status':'pass','warnings':[]}):
                result=kit.validate(folder)
            self.assertEqual(result['structural_status'],'pass');self.assertEqual(result['status'],'review_required')
            with patch('library.result_packages.inspect_media',return_value={'items':{}}),patch('library.result_packages.source_checks.validate_sources',return_value=[]):
                checked=validate_result(folder,set(files),folder/'parser')
            self.assertEqual(checked['text_integrity']['flagged_units'],1)
            self.assertIn('SOURCE_LATIN_FRAGMENTATION',[w['code'] for w in checked['warnings']])

    def test_explicit_reimport_rechecks_old_receipt_and_keeps_other_warnings(self):
        from .package_storage import refresh_reference_review
        from unittest.mock import Mock
        p=Mock();p.validation={'warnings':[{'code':'EXISTING','message':'keep'}]}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);(folder/'article.json').write_text(json.dumps({'units':[unit(FIXTURES[0]['text'])]}),'utf-8')
            with patch('library.package_storage.verify_snapshot',return_value=folder) as verify:
                refresh_reference_review(p);refresh_reference_review(p)
                verify.assert_called_once_with(p)
        self.assertEqual(p.validation['warnings'][0]['code'],'EXISTING')
        self.assertEqual(p.validation['text_integrity']['flagged_units'],1);p.save.assert_called_once_with(update_fields=['validation'])


class BatchContainerStateTests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user('integrity-reader')
        self.job=BatchJob.objects.create(owner=self.owner,client_key=uuid.uuid4(),kind='result',state='completed',specs=[{'name':'outer.zip','size':20}],expires_at=timezone.now()+timedelta(days=1))
        self.container=BatchItem.objects.create(job=self.job,ordinal=0,original_filename='outer.zip',state='container',percent=0)
        self.children=[BatchItem.objects.create(job=self.job,ordinal=i,original_filename=f'{i}.zip',state='ready',percent=100) for i in [1,2]]

    def test_container_is_not_a_paper_or_work_in_progress(self):
        result=describe(self.job)
        self.assertEqual(len(result['items']),2);self.assertEqual(result['percent'],100)
        self.assertNotIn(str(self.container.pk),[i['id'] for i in result['items']])
        self.container.refresh_from_db();self.assertEqual(self.container.percent,0) # no invented completion counter

    def test_status_and_detail_keep_usable_results_when_one_preparation_is_missing(self):
        prepared = Preparation.objects.create(owner=self.owner, kind='result', state='ready',
            expires_at=self.job.expires_at, metadata={'material_type': 'software_manual'})
        self.children[1].preparation = prepared
        self.children[1].save(update_fields=['preparation'])
        self.client.force_login(self.owner)
        url = f'/batches/{self.job.pk}/'
        detail = self.client.get(url)
        self.assertEqual(detail.status_code, 200)
        response = self.client.get(url + 'status/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(detail.context['batch_state'], data)
        missing, ready = data['items']
        self.assertEqual((missing['state'], missing['percent']), ('ready', 100))
        self.assertIsNone(missing['material_type'])
        self.assertIsNone(missing['url'])
        self.assertEqual(ready['material_type'], 'software_manual')
        self.assertEqual(ready['url'], f'/results/{prepared.pk}/?batch={self.job.pk}')

    def test_failure_keeps_measured_percentage_below_success(self):
        child=self.children[1];child.state='failed';child.percent=30;child.save()
        self.job.state='partial';self.job.save()
        result=describe(self.job);self.assertEqual(result['percent'],65);self.assertEqual(result['state'],'partial')

    def test_reference_warning_survives_published_presentation(self):
        p=Preparation.objects.create(owner=self.owner,kind='result',state='ready',expires_at=timezone.now()+timedelta(days=1),validation={'text_integrity':{'flagged_units':2}})
        item=self.children[0];item.preparation=p;item.save()
        self.assertEqual(describe(self.job)['items'][0]['reference_review'],2)
