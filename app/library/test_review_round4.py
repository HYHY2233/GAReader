import copy,json,secrets,uuid
from types import SimpleNamespace
from zipfile import ZipFile
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.template.loader import render_to_string
from django.test import TestCase,RequestFactory
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from .forms import StandardMetadataForm
from .models import Tag,CandidateTagBinding,Paper,PaperTagDecision
from .package_views import legacy_tag_suggestions
from .result_packages import check_schema,PackageError
from .vocabulary import catalog,imported_tags,resolve_tag,merge_import_tags

class ReviewRound4Tests(TestCase):
    def setUp(self):self.version=catalog()['version']
    def test_old_schema_cases_duplicate_six_long_remain_valid_without_new_tags(self):
        with ZipFile(settings.BASE_DIR/'resources/v5/zh_standard.gareader.zip') as archive:article=json.loads(archive.read('article.json'))
        for values in [['能源','能源'],['绿氨','成本模型','敏感性分析','动态仿真','稳态仿真','NMPC'],['x'*61],['x'*5000]]:
            current={**copy.deepcopy(article),'suggested_tags':values}
            self.assertNotIn('tags',current);check_schema(current,'article.schema.json','article.json')
        with self.assertRaises(PackageError):check_schema({**article,'suggested_tags':['']},'article.schema.json','article.json')
    def test_legacy_duplicates_and_aliases_collapse_to_one_without_raw_count_limit(self):
        values=['能源','能源','energy','ＥＮＥＲＧＹ',' 能源 ','energy'];original=copy.deepcopy(values);diagnostics={}
        selected=imported_tags({'suggested_tags':values},diagnostics=diagnostics)
        self.assertEqual([tag.pk for tag in selected],[resolve_tag('energy').pk]);self.assertEqual(values,original)
        self.assertEqual(diagnostics,{'mode':'legacy','original_count':6,'matched_count':1,'auto_selected_count':1,'review_required':False})
    def test_more_than_five_matches_preserve_suggestions_without_arbitrary_selection_or_side_effects(self):
        values=[f'旧建议{i}' for i in range(6)]
        for name in values:Tag.objects.create(name=name)
        before=(Tag.objects.count(),CandidateTagBinding.objects.count());diagnostics={}
        self.assertEqual(imported_tags({'suggested_tags':values},diagnostics=diagnostics),[])
        self.assertTrue(diagnostics['review_required']);self.assertEqual(diagnostics['matched_count'],6)
        self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_legacy_long_unmatched_and_unsafe_strings_are_preserved_advice_not_global_terms(self):
        values=['x'*61,'<script>alert(1)</script>','方向\u202e控制','能源','未匹配的旧建议'];original=copy.deepcopy(values)
        selected=imported_tags({'suggested_tags':values})
        self.assertEqual([tag.pk for tag in selected],[resolve_tag('energy').pk]);self.assertEqual(values,original)
        self.assertFalse(Tag.objects.filter(name__in=values[:3]+values[4:]).exists())
    def test_legacy_binding_rename_and_manual_removal_survive_import(self):
        owner=User.objects.create_user('r4-owner',password=secrets.token_urlsafe(20))
        paper=Paper.objects.create(title_en='P',title_zh='旧建议人工决定',submitter=owner,raw_hash=uuid.uuid4().hex,content_hash='a'*64)
        tag=resolve_tag('energy');tag.name='显示名已改';tag.save()
        PaperTagDecision.objects.create(paper=paper,tag=tag,user=owner,removed=True)
        manual=Tag.objects.create(name='手工保留词');paper.tags.add(manual)
        merge_import_tags(paper,imported_tags({'suggested_tags':['能源','energy','能源']}))
        self.assertEqual(list(paper.tags.values_list('pk',flat=True)),[manual.pk]);self.assertEqual(resolve_tag('energy').pk,tag.pk)
    def test_new_explicit_array_limits_and_empty_priority_are_unchanged(self):
        suggestions=['能源']*6
        self.assertEqual(imported_tags({'tags':[],'tag_vocabulary_version':self.version,'suggested_tags':suggestions}),[])
        for tags,version in [(['energy']*6,self.version),(['energy','energy'],self.version),(['energy','bad-id'],self.version),([], 'future')]:
            before=(Tag.objects.count(),CandidateTagBinding.objects.count())
            with self.assertRaises(ValueError):imported_tags({'tags':tags,'tag_vocabulary_version':version,'suggested_tags':suggestions})
            self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_malformed_legacy_arrays_fail_atomically_before_candidate_creation(self):
        for values in [None,'能源',['能源',''],['能源',1]]:
            before=(Tag.objects.count(),CandidateTagBinding.objects.count())
            with self.assertRaises(ValueError):imported_tags({'suggested_tags':values})
            self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_large_legacy_list_matches_in_bulk_without_per_advice_queries(self):
        tag=resolve_tag('energy');diagnostics={};values=[f'旧包未匹配建议{i}' for i in range(4096)]+['energy']*64
        with CaptureQueriesContext(connection) as queries:selected=imported_tags({'suggested_tags':values},diagnostics=diagnostics)
        self.assertEqual([item.pk for item in selected],[tag.pk]);self.assertLess(len(queries),20)
        self.assertEqual(diagnostics['original_count'],4160);self.assertEqual(diagnostics['matched_count'],1)
    def test_actual_preview_template_escapes_and_bounds_display_without_mutating_advice(self):
        values=['<img src=x onerror=alert(1)>','方向\u202e控制','x'*5000]+[f'保留建议{i}' for i in range(22)]
        original=copy.deepcopy(values)
        preparation=SimpleNamespace(id=uuid.uuid4(),expires_at=timezone.now(),metadata={'content_mode':'zh_original'},
            validation={'warnings':[],'suggested_tags':values,'tag_import':{'mode':'legacy','original_count':25,'matched_count':6,'auto_selected_count':0,'review_required':True}})
        display=legacy_tag_suggestions(preparation);self.assertEqual(len(display['items']),20);self.assertTrue(display['has_more'])
        owner=User.objects.create_user('r4-template',password=secrets.token_urlsafe(20));request=RequestFactory().get('/');request.user=owner
        html=render_to_string('library/result_preview.html',{'preparation':preparation,'form':StandardMetadataForm(user=owner,mode='zh_original'),
            'legacy_tag_suggestions':display,'sources':[],'production_records':[],'body':'<p>可信合成正文</p>'},request=request)
        # Raw legacy advice stays in validation/package data, outside the simplified UI.
        self.assertNotIn('<img src=x onerror',html);self.assertNotIn('&lt;img src=x onerror',html)
        self.assertNotIn('\\u202e',html);self.assertNotIn('x'*121,html)
        self.assertIn('包内标签建议超过 5 项',html)
        self.assertEqual(values,original)
