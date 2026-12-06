"""Shared source policy and current-paper discussion activity regressions."""
import copy
import uuid
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from .models import Paper, PaperRevision, Comment, AnnotationAnchor
from .production_kit.tools.source_checks import validate_sources, SourceCheckError

class SourcePolicyTests(SimpleTestCase):
    def setUp(self):
        self.source={'id':'source','path':'sources/original.pdf','role':'primary','sha256':'hash','page_count':2}
        self.article={'sources':[self.source],'units':[{'id':f'u{i}','source_refs':[{'source_id':'source','page_index':i}]} for i in range(2)],
                      'scope':{'kind':'full'},'is_demo':False}
        self.report={'coverage':{'status':'checked'},'production':{'ocr_status':'not_required'}}
        self.media={self.source['path']:{'type':'pdf','sha256':'hash','page_count':2,'ocr_review_pages':[1],
                    'index':{'pages':[{'page_index':i,'text':'text','image_count':1} for i in range(2)]}}}
    def test_ocr_blocks_with_machine_indices_and_physical_pages(self):
        with self.assertRaises(SourceCheckError) as caught:
            validate_sources(self.article,self.report,self.media)
        issue=caught.exception.issue
        self.assertEqual(issue['code'],'OCR_REQUIRED')
        self.assertEqual(issue['source_locator'],{'source_id':'source','page_indices':[1],'page_numbers':[2]})
        self.assertIn('2。',issue['message'])
        self.assertIn('不能仅改状态',issue['suggested_fix'])
    def test_recorded_review_retains_warning_and_page_locator(self):
        self.report['production']['ocr_status']='performed'
        warning=validate_sources(self.article,self.report,self.media)[0]
        self.assertEqual(warning['code'],'OCR_REVIEW')
        self.assertEqual(warning['pages'],[1]);self.assertEqual(warning['page_numbers'],[2])
    def test_review_record_cannot_bypass_missing_page(self):
        self.report['production']['ocr_status']='performed';self.article['units'].pop()
        with self.assertRaises(SourceCheckError) as caught:
            validate_sources(self.article,self.report,self.media)
        self.assertEqual(caught.exception.issue['code'],'SOURCE_COVERAGE')
        self.assertEqual(caught.exception.issue['source_locator']['page_numbers'],[2])
    def test_page_count_hash_and_coverage_still_block(self):
        for change,code in [('page_count','SOURCE_PAGE'),('sha256','SOURCE_HASH'),('coverage','COVERAGE')]:
            with self.subTest(change=change),self.assertRaises(SourceCheckError) as caught:
                article=copy.deepcopy(self.article);report=copy.deepcopy(self.report)
                if change=='coverage':report['coverage']['status']='not_checked'
                else:article['sources'][0][change]=9
                validate_sources(article,report,self.media)
            self.assertEqual(caught.exception.issue['code'],code)

class ActivityTests(TestCase):
    def setUp(self):
        self.a=User.objects.create_user('reader-a');self.b=User.objects.create_user('reader-b')
        self.paper=Paper.objects.create(title_zh='当前文章',title_en='Current',raw_hash='a'*64)
        self.other=Paper.objects.create(title_zh='另一文章',title_en='Other',raw_hash='b'*64)
        self.revision=PaperRevision.objects.create(paper=self.paper,identity='r',content_hash='h',manifest_sha256='m')
        self.base=f'/api/papers/{self.paper.pk}/activity/'
        self.client.force_login(self.a)
    def comment(self,**kw):
        return Comment.objects.create(paper=kw.pop('paper',self.paper),user=kw.pop('user',self.b),body='测试',
                                      request_key=uuid.uuid4(),request_hash='test',**kw)
    def note(self,**kw):
        note=self.comment(**kw)
        AnnotationAnchor.objects.create(comment=note,revision=self.revision,source={})
        return note
    def test_initial_history_is_baseline_and_own_or_other_paper_is_silent(self):
        self.comment();baseline=self.client.get(self.base).json()
        self.assertEqual(baseline['comments'],0)
        self.comment(user=self.a);self.comment(paper=self.other);self.note(user=self.a)
        self.assertEqual(self.client.get(self.base,{'since':baseline['cursor']}).json()['comments'],0)
        self.assertEqual(self.client.get(self.base,{'since':baseline['cursor']}).json()['annotations'],0)
    def test_current_comments_annotations_and_both_reply_types_once(self):
        baseline=self.client.get(self.base).json()['cursor']
        root=self.comment();note=self.note()
        self.comment(parent=root);self.comment(parent=note)
        result=self.client.get(self.base,{'since':baseline}).json()
        self.assertEqual((result['comments'],result['annotations']),(2,2))
        next_result=self.client.get(self.base,{'since':result['cursor']}).json()
        self.assertEqual((next_result['comments'],next_result['annotations']),(0,0))
        root.body='edited';root.save()
        self.assertEqual(self.client.get(self.base,{'since':result['cursor']}).json(),next_result)
    def test_hidden_deleted_and_hidden_parent_do_not_announce(self):
        baseline=self.client.get(self.base).json()['cursor']
        self.comment(hidden=True);self.comment(deleted=True)
        hidden=self.note(hidden=True);self.comment(parent=hidden)
        result=self.client.get(self.base,{'since':baseline}).json()
        self.assertEqual((result['comments'],result['annotations']),(0,0))
    def test_visible_reply_to_deleted_root_is_announced(self):
        root=self.note(deleted=True)
        baseline=self.client.get(self.base).json()['cursor'];self.comment(parent=root)
        self.assertEqual(self.client.get(self.base,{'since':baseline}).json()['annotations'],1)
    def test_auth_visibility_cursor_and_read_only_boundary(self):
        for cursor in ['-1','x','1.5','9'*100,'９','9223372036854775808']:
            self.assertEqual(self.client.get(self.base,{'since':cursor}).status_code,400)
        self.assertEqual(self.client.post(self.base).status_code,405)
        self.paper.visible=False;self.paper.save()
        self.assertEqual(self.client.get(self.base).status_code,404)
        self.client.logout();self.assertEqual(self.client.get(self.base).status_code,401)
