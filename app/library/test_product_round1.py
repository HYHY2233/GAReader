import json, uuid
from datetime import timedelta
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, Client, SimpleTestCase
from django.utils import timezone
from .models import Paper, Tag, Comment, CommentReaction, PaperTagDecision, Preparation
from .vocabulary import imported_tags, resolve_tag, merge_import_tags, clean_tag, catalog
from .result_packages import build_task, KIT_ROOT, check_schema, PackageError

class ProductActionsTests(TestCase):
    def setUp(self):
        Tag.objects.filter(name='绿氨').update(active=True)
        self.a=User.objects.create_user('reader-a');self.b=User.objects.create_user('reader-b')
        self.paper=Paper.objects.create(title_en='Paper',title_zh='论文',raw_hash='a'*64,content_hash='b'*64,submitter=self.a)
        self.root=Comment.objects.create(paper=self.paper,user=self.a,body='<script>unsafe</script>',request_key=uuid.uuid4(),request_hash='c'*64)
        self.client.force_login(self.a);self.base=f'/api/papers/{self.paper.pk}/'
    def send(self,path,data,method='post'):
        return getattr(self.client,method)(self.base+path,json.dumps(data),content_type='application/json')
    def test_reactions_are_idempotent_per_user_and_switch_withdraw(self):
        path=f'comments/{self.root.pk}/reaction/'
        for _ in range(2):self.assertEqual(self.send(path,{'emoji':'👍'},'put').json()['counts'],{'👍':1})
        self.client.force_login(self.b);self.send(path,{'emoji':'👍'},'put')
        self.assertEqual(self.send(path,{'emoji':'❤️'},'put').json()['counts'],{'👍':1,'❤️':1})
        self.assertEqual(self.send(path,{},'delete').json()['counts'],{'👍':1})
        self.assertEqual(self.send(path,{},'delete').json()['counts'],{'👍':1})
        self.assertEqual(CommentReaction.objects.count(),1)
    def test_reaction_security_scope_csrf_and_validation(self):
        path=f'comments/{self.root.pk}/reaction/'
        self.assertEqual(self.send(path,{'emoji':'<img src=x>'},'put').status_code,400)
        self.root.hidden=True;self.root.save()
        self.assertEqual(self.send(path,{'emoji':'👍'},'put').status_code,404)
        self.root.hidden=False;self.root.save();self.paper.visible=False;self.paper.save()
        self.assertEqual(self.send(path,{'emoji':'👍'},'put').status_code,404)
        self.paper.visible=True;self.paper.save();self.client.logout()
        self.assertEqual(self.send(path,{'emoji':'👍'},'put').status_code,401)
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.a)
        self.assertEqual(strict.put(self.base+path,'{"emoji":"👍"}',content_type='application/json').status_code,403)
    def test_original_reactions_can_replace_and_withdraw_a_legacy_reaction(self):
        path = f'comments/{self.root.pk}/reaction/'
        CommentReaction.objects.create(comment=self.root, user=self.a, emoji='💡')
        snapshot = self.client.get(f'{self.base}comments/reactions/?ids={self.root.pk}').json()['states'][0]['reaction']
        self.assertEqual((snapshot['counts'], snapshot['mine']), ({'💡': 1}, '💡'))
        for emoji in ['💩', 'tieba-huaji']:
            saved = self.send(path, {'emoji': emoji}, 'put')
            self.assertEqual(saved.status_code, 200)
            self.assertEqual((saved.json()['counts'], saved.json()['mine']), ({emoji: 1}, emoji))
        self.assertEqual(self.send(path, {}, 'delete').json()['counts'], {})
        self.assertEqual(self.send(path, {'emoji': ['💩']}, 'put').status_code, 400)
    def test_reply_targets_keep_flat_container_and_idempotency(self):
        data={'body':'reply','parent':self.root.pk,'request_key':str(uuid.uuid4())}
        old=self.send('comments/',data).json()
        new={**data,'body':'specific','reply_to':old['id'],'request_key':str(uuid.uuid4())}
        result=self.send('comments/',new);self.assertEqual(result.status_code,201)
        self.assertEqual(result.json()['parent'],self.root.pk);self.assertEqual(result.json()['reply_to'],old['id'])
        self.assertEqual(self.send('comments/',new).json()['id'],result.json()['id'])
        wrong=Comment.objects.create(paper=self.paper,user=self.a,body='other thread',request_key=uuid.uuid4(),request_hash='d'*64)
        self.assertEqual(self.send('comments/',{**new,'reply_to':wrong.pk,'request_key':str(uuid.uuid4())}).status_code,400)
    def test_reply_to_hidden_target_rejected(self):
        self.root.deleted=True;self.root.save()
        data={'body':'reply','parent':self.root.pk,'reply_to':self.root.pk,'request_key':str(uuid.uuid4())}
        self.assertEqual(self.send('comments/',data).status_code,404)
    def test_manual_tag_edits_survive_import_and_aliases_deduplicate(self):
        tag=resolve_tag('ammonia');self.assertEqual(resolve_tag('ammonia synthesis').pk,tag.pk)
        self.assertEqual(self.send('tags/',{'action':'add','name':'ammonia'}).status_code,200)
        self.assertEqual(self.send('tags/',{'action':'add','name':'自定义方法'}).status_code,200)
        self.send('tags/',{'action':'remove','tag_id':tag.pk})
        merge_import_tags(self.paper,[tag,resolve_tag('energy')])
        self.assertFalse(self.paper.tags.filter(pk=tag.pk).exists());self.assertTrue(self.paper.tags.filter(name='自定义方法').exists())
        self.assertTrue(PaperTagDecision.objects.get(paper=self.paper,tag=tag).removed)
    def test_tags_safe_limits_permissions_and_zero_allowed(self):
        for value in ['<script>x</script>','x'*61,'a\nb','']:
            self.assertEqual(self.send('tags/',{'action':'add','name':value}).status_code,400)
        for i in range(5):self.assertEqual(self.send('tags/',{'action':'add','name':f'标签{i}'}).status_code,200)
        self.assertEqual(self.send('tags/',{'action':'add','name':'第六个'}).status_code,400)
        self.assertEqual(self.send('tags/',{'action':'add','name':'标签0'}).status_code,200)
        for tag in list(self.paper.tags.all()):self.send('tags/',{'action':'remove','tag_id':tag.pk})
        self.assertEqual(self.paper.tags.count(),0)
        self.paper.visible=False;self.paper.save();self.assertEqual(self.client.get(self.base+'tags/').status_code,404)
    def test_import_missing_tags_and_versioned_aliases(self):
        self.assertEqual(imported_tags({}),[])
        tags=imported_tags({'suggested_tags':['ammonia synthesis','合成氨','unknown']});self.assertEqual(len(tags),1)
        self.assertEqual(imported_tags({'tags':['ammonia'],'tag_vocabulary_version':'2026.10.1'}),tags)
        for article in [{'tags':['ammonia'],'tag_vocabulary_version':'unknown'},{'tags':['not-real'],'tag_vocabulary_version':'2026.10.1'}]:
            with self.assertRaises(ValueError):imported_tags(article)
    def test_upload_progress_is_owner_bound_and_direct_result_access(self):
        own=Preparation.objects.create(owner=self.a,kind='task',state='ready',expires_at=timezone.now()+timedelta(days=1),metadata={'original_filename':'own.pdf'})
        other=Preparation.objects.create(owner=self.b,kind='task',state='ready',expires_at=timezone.now()+timedelta(days=1),metadata={'original_filename':'private.pdf'})
        direct=self.client.get('/upload/?step=3', follow=True)
        self.assertContains(direct, '上传并检查结果')
        self.assertNotContains(direct, 'name="material_type"')
        page=self.client.get('/upload/')
        self.assertContains(page, 'href="/upload/?step=3"')
        self.assertContains(page,'own.pdf');self.assertNotContains(page,'private.pdf')
        self.assertEqual(self.client.get(f'/tasks/{other.pk}/').status_code,404)
    def test_reactions_do_not_become_new_discussion_notifications(self):
        cursor=self.client.get(self.base+'activity/').json()['cursor'];self.client.force_login(self.b)
        self.send(f'comments/{self.root.pk}/reaction/',{'emoji':'👍'},'put')
        self.client.force_login(self.a);state=self.client.get(self.base+'activity/?since='+cursor).json()
        self.assertEqual((state['comments'],state['annotations']),(0,0))

class ProductProtocolTests(SimpleTestCase):
    def test_candidate_catalog_has_unique_ids_aliases_and_limit(self):
        data=catalog();self.assertEqual(data['max_tags'],5);self.assertEqual(len(data['tags']),13)
        self.assertEqual(len({x['id'] for x in data['tags']}),13)
        self.assertEqual({x['kind'] for x in data['tags']},{'object','method','theme'})
    def test_benchmark_chart_matches_all_sealed_rows(self):
        data=json.loads((settings.BASE_DIR/'static/model-benchmark.json').read_text(encoding='utf-8'))
        self.assertEqual(len(data['runs']),18)
        self.assertEqual(len({(r['sample'],r['model'],r['effort']) for r in data['runs']}),18)
        self.assertEqual([int(r['blind_score']) for r in data['runs'] if r['model']=='gpt-6.1-sol' and r['effort']=='high'],[100,100,99])
