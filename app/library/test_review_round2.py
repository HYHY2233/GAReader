import json,secrets,uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from .models import Tag,CandidateTagBinding,Paper,PaperTagDecision,Category,Comment
from .vocabulary import resolve_tag,imported_tags,merge_import_tags
from .tag_merge import merge_tags
from .forms import PaperMetadataEditForm

class ReviewRound2Tests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user('r2_owner',password=secrets.token_urlsafe(20))
        self.other=User.objects.create_user('r2_other',password=secrets.token_urlsafe(20))
        self.client.force_login(self.owner)
        self.paper=Paper.objects.create(title_en='P',title_zh='R2 合成样例',submitter=self.owner,raw_hash=uuid.uuid4().hex,content_hash='a'*64,profile='review')
        self.base=f'/api/papers/{self.paper.pk}/'
    def post_tag(self,**data):return self.client.post(self.base+'tags/',json.dumps(data),content_type='application/json')
    def test_R1_01_rename_keeps_binding_and_manual_removal(self):
        tag=resolve_tag('energy');self.paper.tags.add(tag)
        self.assertEqual(self.post_tag(action='remove',tag_id=tag.pk).status_code,200)
        tag.name='管理员改名后的显示';tag.save()
        count=Tag.objects.count();incoming=imported_tags({'tags':['energy'],'tag_vocabulary_version':'2026.10.1'})
        self.assertEqual([t.pk for t in incoming],[tag.pk]);merge_import_tags(self.paper,incoming)
        self.assertFalse(self.paper.tags.filter(pk=tag.pk).exists());self.assertEqual(Tag.objects.count(),count)
        self.assertEqual(resolve_tag('能源').pk,tag.pk)
    def test_merge_preserves_latest_removal_and_redirects_candidate(self):
        source=resolve_tag('energy');target=Tag.objects.create(name='合并目标');self.paper.tags.add(source,target)
        before=timezone.now()-timedelta(days=1)
        old=PaperTagDecision.objects.create(paper=self.paper,tag=target,user=self.owner,removed=False)
        PaperTagDecision.objects.filter(pk=old.pk).update(updated_at=before)
        self.post_tag(action='remove',tag_id=source.pk)
        merge_tags([source.pk],target.pk)
        self.assertEqual(resolve_tag('energy').pk,target.pk)
        self.assertTrue(self.paper.tag_decisions.get(tag=target).removed)
        merge_import_tags(self.paper,imported_tags({'tags':['energy'],'tag_vocabulary_version':'2026.10.1'}))
        self.assertFalse(self.paper.tags.filter(pk=target.pk).exists())
        self.assertTrue(PaperTagDecision.objects.filter(paper=self.paper,tag=source,removed=True).exists())
    def test_merge_preserves_newer_explicit_add(self):
        source=resolve_tag('energy');target=Tag.objects.create(name='最新加入目标')
        removed=PaperTagDecision.objects.create(paper=self.paper,tag=source,user=self.owner,removed=True)
        PaperTagDecision.objects.filter(pk=removed.pk).update(updated_at=timezone.now()-timedelta(days=1))
        PaperTagDecision.objects.create(paper=self.paper,tag=target,user=self.other,removed=False)
        self.paper.tags.add(target);merge_tags([source.pk],target.pk)
        self.assertTrue(self.paper.tags.filter(pk=target.pk).exists());decision=self.paper.tag_decisions.get(tag=target)
        self.assertFalse(decision.removed);self.assertEqual(decision.user_id,self.other.pk)
    def test_failed_merge_rolls_back_associations_decisions_and_binding(self):
        source=resolve_tag('energy');target=Tag.objects.create(name='失败合并目标');self.paper.tags.add(source)
        PaperTagDecision.objects.create(paper=self.paper,tag=source,user=self.owner,removed=True)
        with patch('library.tag_merge.CandidateTagBinding.objects.filter') as query:
            query.return_value.update.side_effect=RuntimeError('injected storage failure')
            with self.assertRaises(RuntimeError):merge_tags([source.pk],target.pk)
        self.assertEqual(list(self.paper.tags.values_list('pk',flat=True)),[source.pk])
        self.assertFalse(self.paper.tag_decisions.filter(tag=target).exists())
        self.assertEqual(CandidateTagBinding.objects.get(candidate_id='energy').tag_id,source.pk)
        source.refresh_from_db();self.assertTrue(source.active)
    def test_R1_04_rejected_sixth_tag_has_no_vocabulary_or_binding_side_effect(self):
        self.paper.tags.set([Tag.objects.create(name=f'容量标签{i}') for i in range(5)])
        for name in ['容量之外的新词','energy']:
            before=(Tag.objects.count(),CandidateTagBinding.objects.count(),PaperTagDecision.objects.count())
            response=self.post_tag(action='add',name=name)
            self.assertEqual(response.status_code,400)
            self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count(),PaperTagDecision.objects.count()),before)
        existing=self.paper.tags.first();self.assertEqual(self.post_tag(action='add',name=existing.name).status_code,200)
        self.assertEqual(self.paper.tags.count(),5)
    def test_invalid_import_batch_rolls_back_earlier_candidate_resolution(self):
        before=(Tag.objects.count(),CandidateTagBinding.objects.count())
        with self.assertRaises(ValueError):imported_tags({'tags':['energy','unknown-id'],'tag_vocabulary_version':'2026.10.1'})
        self.assertEqual((Tag.objects.count(),CandidateTagBinding.objects.count()),before)
    def test_binding_backfill_only_links_existing_terms_and_keeps_inactive_status(self):
        from importlib import import_module
        from django.apps import apps
        tag=Tag.objects.create(name='能源',active=False);before=Tag.objects.count()
        migration=import_module('library.migrations.0007_stable_tag_identity_reactions')
        migration.backfill_candidates(apps,None);migration.backfill_candidates(apps,None)
        self.assertEqual(Tag.objects.count(),before)
        self.assertEqual(CandidateTagBinding.objects.get(candidate_id='energy').tag_id,tag.pk)
        tag.name='停用词改名';tag.save()
        self.assertEqual(resolve_tag('energy').pk,tag.pk);self.assertFalse(resolve_tag('energy').active)
    def test_merge_capacity_failure_rolls_back_every_paper_and_binding(self):
        source=resolve_tag('energy');target=Tag.objects.create(name='容量合并目标')
        self.paper.tags.set([Tag.objects.create(name=f'既有{i}') for i in range(5)])
        PaperTagDecision.objects.create(paper=self.paper,tag=source,user=self.owner,removed=False)
        with self.assertRaises(ValueError):merge_tags([source.pk],target.pk)
        self.assertEqual(self.paper.tags.count(),5);self.assertFalse(self.paper.tags.filter(pk=target.pk).exists())
        self.assertEqual(CandidateTagBinding.objects.get(candidate_id='energy').tag_id,source.pk)
    def test_R1_02_zero_tag_metadata_save_and_inactive_explicit_removal(self):
        url=f'/papers/{self.paper.pk}/metadata/'
        response=self.client.post(url,{'title_zh':'零标签修改成功','title_en':'P','categories_present':'1'})
        self.assertEqual(response.status_code,302);self.paper.refresh_from_db();self.assertEqual(self.paper.title_zh,'零标签修改成功');self.assertEqual(self.paper.tags.count(),0)
        form=PaperMetadataEditForm(paper=self.paper,user=self.owner)
        self.assertFalse(form.fields['tags'].required);self.assertEqual(form.fields['tags'].widget.attrs['data-tag-optional'],'true')
        inactive=Tag.objects.create(name='历史停用词',active=False);self.paper.tags.add(inactive)
        self.assertEqual(self.client.post(url,{'title_zh':'保留停用词','title_en':'P'}).status_code,302)
        self.assertTrue(self.paper.tags.filter(pk=inactive.pk).exists())
        self.assertEqual(self.client.post(url,{'title_zh':'明确移除停用词','title_en':'P','remove_inactive_tags':[inactive.pk]}).status_code,302)
        self.assertEqual(self.paper.tags.count(),0)
    def test_R1_03_unchanged_three_categories_allow_metadata_without_assignment(self):
        cats=[Category.objects.create(name=f'历史分类{i}') for i in range(3)];self.paper.categories.set(cats)
        ids=[c.pk for c in cats];url=f'/papers/{self.paper.pk}/metadata/'
        with patch('library.category_policy.assign_categories') as assign:
            response=self.client.post(url,{'title_zh':'仅改标题','title_en':'P','categories':ids,'categories_present':'1'})
            self.assertEqual(response.status_code,302);assign.assert_not_called()
        self.assertEqual(set(self.paper.categories.values_list('pk',flat=True)),set(ids))
        self.assertEqual(self.client.post(url,{'title_zh':'省略分类字段','title_en':'P'}).status_code,302)
        self.assertEqual(self.paper.categories.count(),3)
        fourth=Category.objects.create(name='新的第四类')
        self.paper.refresh_from_db()
        response=self.client.post(url,{'title_zh':'增加第四类','title_en':'P','categories':ids+[fourth.pk],'categories_present':'1','category_version':self.paper.category_version})
        self.assertEqual(response.status_code,302);self.assertEqual(self.paper.categories.count(),4)
        self.paper.refresh_from_db()
        self.assertEqual(self.client.post(url,{'title_zh':'明确减至两类','title_en':'P','categories':ids[:2],'categories_present':'1','category_version':self.paper.category_version}).status_code,302)
        self.assertEqual(self.paper.categories.count(),2)
        self.paper.refresh_from_db()
        self.assertEqual(self.client.post(url,{'title_zh':'明确未分类','title_en':'P','categories_present':'1','category_version':self.paper.category_version}).status_code,302)
        self.assertEqual(self.paper.categories.count(),0)
    def test_A1_positive_identity_boundary_includes_password_and_casefold(self):
        for username,password in [('internal_no_password',None),('GUEST_legacy',None),('GuEsT_password','test-password')]:
            user=User.objects.create_user(username,password=password);self.client.force_login(user)
            before=Category.objects.count();r=self.client.post('/api/categories/',json.dumps({'name':'不应创建分类'}),content_type='application/json')
            self.assertEqual(r.status_code,403);self.assertEqual(Category.objects.count(),before)
    def comment(self):return Comment.objects.create(paper=self.paper,user=self.owner,body='仅测试',request_key=uuid.uuid4(),request_hash='a'*64)
    def test_reaction_snapshot_counts_mine_versions_and_idempotency(self):
        c=self.comment();path=self.base+f'comments/{c.pk}/reaction/'
        first=self.client.put(path,json.dumps({'emoji':'👍'}),content_type='application/json').json()
        same=self.client.put(path,json.dumps({'emoji':'👍'}),content_type='application/json').json();self.assertEqual(first,same)
        self.client.force_login(self.other);self.client.put(path,json.dumps({'emoji':'👍'}),content_type='application/json')
        r=self.client.get(self.base+'comments/reactions/',{'ids':str(c.pk)}).json()['states'][0]
        self.assertEqual(r['reaction']['counts'],{'👍':2});self.assertEqual(r['reaction']['mine'],'👍');self.assertGreater(r['reaction']['version'],first['version'])
        before=self.client.get(self.base+'activity/').json()['cursor'];self.client.delete(path,'{}',content_type='application/json')
        self.assertEqual(self.client.get(self.base+'activity/',{'since':before}).json()['comments'],0)
    def test_reaction_snapshot_privacy_and_request_bounds(self):
        c=self.comment();other=Paper.objects.create(title_en='other',title_zh='另一篇',raw_hash=uuid.uuid4().hex,content_hash='b'*64)
        cross=Comment.objects.create(paper=other,user=self.other,body='不返回正文',request_key=uuid.uuid4(),request_hash='b'*64)
        c.hidden=True;c.save()
        r=self.client.get(self.base+'comments/reactions/',{'ids':f'{c.pk},{cross.pk}'}).json()
        self.assertTrue(all(not x['available'] for x in r['states']));self.assertNotIn('body',json.dumps(r))
        for ids in ['', '-1', 'x', ','.join(['1']*201), '9223372036854775808']:
            self.assertEqual(self.client.get(self.base+'comments/reactions/',{'ids':ids}).status_code,400)
        self.paper.visible=False;self.paper.save();self.assertEqual(self.client.get(self.base+'comments/reactions/',{'ids':str(c.pk)}).status_code,404)
