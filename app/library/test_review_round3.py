import copy,json,secrets,uuid
from zipfile import ZipFile
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from .models import Tag,CandidateTagBinding,Paper,PaperTagDecision,Comment,CommentReaction
from .vocabulary import catalog,imported_tags,merge_import_tags,resolve_tag
from .result_packages import check_schema,PackageError

class ReviewRound3Tests(TestCase):
    def setUp(self):
        self.version=catalog()['version']
    def test_R2_01_explicit_empty_array_wins_without_creating_legacy_candidates(self):
        before=(Tag.objects.count(),CandidateTagBinding.objects.count())
        self.assertEqual(imported_tags({'tags':[],'tag_vocabulary_version':self.version,'suggested_tags':['能源']}),[])
        self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_R2_01_nonempty_new_ids_win_conflicting_legacy_suggestions(self):
        tags=imported_tags({'tags':['cfd'],'tag_vocabulary_version':self.version,'suggested_tags':['能源']})
        self.assertEqual([t.pk for t in tags],[resolve_tag('cfd').pk]);self.assertFalse(CandidateTagBinding.objects.filter(candidate_id='energy').exists())
    def test_R2_01_missing_fields_keep_old_aliases_and_missing_suggestions_compatible(self):
        self.assertEqual(imported_tags({}),[])
        tags=imported_tags({'suggested_tags':['能源','energy']})
        self.assertEqual([t.pk for t in tags],[resolve_tag('energy').pk])
        self.assertEqual(imported_tags({'suggested_tags':[]}),[])
    def test_R2_01_invalid_new_version_type_or_ids_never_fall_back_and_are_atomic(self):
        cases=[{'tags':[]},{'tags':[],'tag_vocabulary_version':'future'}, {'tag_vocabulary_version':self.version},
            {'tags':None,'tag_vocabulary_version':self.version},{'tags':'energy','tag_vocabulary_version':self.version},
            {'tags':['energy','bad-id'],'tag_vocabulary_version':self.version},{'tags':['energy','energy'],'tag_vocabulary_version':self.version},
            {'tags':['energy']*6,'tag_vocabulary_version':self.version},{'suggested_tags':'能源'}]
        for data in cases:
            with self.subTest(data=data):
                before=(Tag.objects.count(),CandidateTagBinding.objects.count())
                with self.assertRaises(ValueError):imported_tags({**data,'suggested_tags':data.get('suggested_tags',['能源'])})
                self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_R2_01_empty_import_preserves_manual_tags_and_removed_decisions(self):
        owner=User.objects.create_user('r3_reader',password=secrets.token_urlsafe(20))
        paper=Paper.objects.create(title_en='P',title_zh='人工标签测试',submitter=owner,raw_hash=uuid.uuid4().hex,content_hash='c'*64)
        manual=Tag.objects.create(name='人工自定义');energy=resolve_tag('energy');paper.tags.add(manual)
        PaperTagDecision.objects.create(paper=paper,tag=energy,user=owner,removed=True)
        merge_import_tags(paper,imported_tags({'tags':[],'tag_vocabulary_version':self.version,'suggested_tags':['能源']}))
        self.assertEqual(list(paper.tags.values_list('pk',flat=True)),[manual.pk]);self.assertTrue(paper.tag_decisions.get(tag=energy).removed)
    def test_R2_01_real_old_article_and_new_empty_nonempty_follow_server_schema(self):
        with ZipFile(settings.BASE_DIR/'resources/v5/zh_standard.gareader.zip') as package:old=json.loads(package.read('article.json'))
        self.assertNotIn('tags',old);check_schema(old,'article.schema.json','article.json')
        for ids in [[],['energy']]:
            article={**copy.deepcopy(old),'tags':ids,'tag_vocabulary_version':self.version,'suggested_tags':['能源']}
            check_schema(article,'article.schema.json','article.json');self.assertEqual(len(imported_tags(article)),len(ids))
        for fields in [{'tags':[]},{'tag_vocabulary_version':self.version},{'tags':[],'tag_vocabulary_version':'future'}]:
            with self.assertRaises(PackageError):check_schema({**old,**fields},'article.schema.json','article.json')
    def test_R2_02_hide_restore_and_deleted_snapshot_keep_server_permissions(self):
        owner=User.objects.create_user('r3_owner',password=secrets.token_urlsafe(20))
        staff=User.objects.create_user('r3_staff',password=secrets.token_urlsafe(20),is_staff=True)
        paper=Paper.objects.create(title_en='P',title_zh='反应权限测试',submitter=owner,raw_hash=uuid.uuid4().hex,content_hash='c'*64)
        comment=Comment.objects.create(paper=paper,user=owner,body='合成评论',request_key=uuid.uuid4(),request_hash='c'*64)
        base=f'/api/papers/{paper.pk}/comments/';action=base+f'{comment.pk}/reaction/'
        self.client.force_login(owner);self.assertEqual(self.client.put(action,json.dumps({'emoji':'👍'}),content_type='application/json').status_code,200)
        self.assertEqual(self.client.post(base+f'{comment.pk}/hide/',json.dumps({'hidden':True,'version':comment.version}),content_type='application/json').status_code,403)
        self.client.force_login(staff);self.assertEqual(self.client.post(base+f'{comment.pk}/hide/',json.dumps({'hidden':True,'version':comment.version}),content_type='application/json').status_code,200)
        self.client.force_login(owner);self.assertEqual(self.client.put(action,json.dumps({'emoji':'❤️'}),content_type='application/json').status_code,404)
        state=self.client.get(base+'reactions/',{'ids':str(comment.pk)}).json()['states'][0];self.assertFalse(state['available']);self.assertEqual(state['reaction']['counts'],{})
        comment.refresh_from_db();self.client.force_login(staff);self.assertEqual(self.client.post(base+f'{comment.pk}/hide/',json.dumps({'hidden':False,'version':comment.version}),content_type='application/json').status_code,200)
        self.client.force_login(owner);state=self.client.get(base+'reactions/',{'ids':str(comment.pk)}).json()['states'][0];self.assertTrue(state['available']);self.assertEqual(state['reaction']['counts'],{'👍':1})
        comment.deleted=True;comment.save();self.assertEqual(self.client.delete(action,'{}',content_type='application/json').status_code,404)
        self.assertFalse(self.client.get(base+'reactions/',{'ids':str(comment.pk)}).json()['states'][0]['available']);self.assertEqual(CommentReaction.objects.filter(comment=comment,emoji='👍').count(),1)
