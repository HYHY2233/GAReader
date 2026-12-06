import json,uuid
from django.contrib.auth.models import User
from django.test import TestCase,Client
from django.db import transaction
from .models import Paper,Category,CategoryEvent
from .identity import create_anonymous_reader
from .category_policy import create_category,change_membership,assign_categories,import_categories,update_category,CategoryConflict
from .forms import StandardMetadataForm

class CategoryCollaborationTests(TestCase):
    def setUp(self):
        self.a=User.objects.create_user('category-a',password='test-password')
        self.b=User.objects.create_user('category-b',password='test-password')
        self.g=create_anonymous_reader()
        self.p=Paper.objects.create(title_zh='测试论文',title_en='Test',raw_hash=uuid.uuid4().hex,content_hash='b'*64,submitter=self.a)
        self.cs=[create_category('分类'+str(i),self.a)[0] for i in range(5)]
        self.url=f'/api/papers/{self.p.pk}/categories/'
        self.client.force_login(self.b)
    def put(self,ids,version=None):
        if version is None:version=self.client.get(self.url).json()['version']
        return self.client.put(self.url,json.dumps({'categories':ids,'version':version}),content_type='application/json')
    def test_other_registered_can_assign_five_and_clear_with_true_history(self):
        self.assertEqual(self.put([c.pk for c in self.cs]).status_code,200)
        self.assertEqual(self.p.categories.count(),5)
        self.assertEqual(CategoryEvent.objects.count(),5)
        self.assertEqual(set(CategoryEvent.objects.values_list('actor_id',flat=True)),{self.b.pk})
        self.assertEqual(self.put([]).status_code,200);self.assertEqual(CategoryEvent.objects.filter(action='removed').count(),5)
        self.assertTrue(Paper.objects.filter(pk=self.p.pk).exists())
        self.assertContains(self.client.get('/?category=uncategorized'),self.p.title_zh)
    def test_repeated_operations_dont_duplicate_events(self):
        url=f'/api/categories/{self.cs[0].pk}/papers/{self.p.pk}/'
        for _ in range(2):self.assertEqual(self.client.put(url,'{}',content_type='application/json').status_code,200)
        self.assertEqual(CategoryEvent.objects.count(),1)
        for _ in range(2):self.assertEqual(self.client.delete(url,'{}',content_type='application/json').status_code,200)
        self.assertEqual(CategoryEvent.objects.count(),2)
    def test_stale_full_replace_conflicts_without_losing_other_changes(self):
        old=self.client.get(self.url).json()['version']
        change_membership(self.cs[0],self.p,self.a,True)
        self.assertEqual(self.put([self.cs[1].pk],old).status_code,409)
        self.assertEqual(set(self.p.categories.values_list('pk',flat=True)),{self.cs[0].pk})
        self.assertEqual(self.client.put(self.url,'{"categories":[]}',content_type='application/json').status_code,409)
    def test_invalid_selection_atomic_and_bool_is_not_id(self):
        for ids in [[True],[999999],[self.cs[0].pk,999999]]:self.assertEqual(self.put(ids).status_code,400)
        self.assertFalse(CategoryEvent.objects.exists());self.assertFalse(self.p.categories.exists())
    def test_transaction_failure_rolls_back_history_together(self):
        try:
            with transaction.atomic():change_membership(self.cs[0],self.p,self.a,True);raise RuntimeError()
        except RuntimeError:pass
        self.assertFalse(CategoryEvent.objects.exists());self.assertFalse(self.p.categories.exists())
    def test_duplicate_creation_keeps_true_creator_and_description(self):
        c,new=create_category(' Model   A ',self.a,'original')
        same,new=create_category('ＭＯＤＥＬ A',self.b,'replacement')
        self.assertFalse(new);self.assertEqual(same.pk,c.pk);same.refresh_from_db()
        self.assertEqual(same.creator,self.a);self.assertEqual(same.description,'original')
    def test_guest_and_abnormal_accounts_cannot_modify(self):
        odd=User.objects.create_user('guest_fake',password='test-password')
        inactive=User.objects.create_user('inactive',password='test-password',is_active=False)
        for user in [self.g,odd,inactive]:
            self.client.force_login(user)
            self.assertIn(self.client.put(self.url,json.dumps({'categories':[],'version':1}),content_type='application/json').status_code,[401,403])
            self.assertIn(self.client.post('/api/categories/',json.dumps({'name':'forbidden'}),content_type='application/json').status_code,[401,403])
    def test_guest_initial_five_and_reimport_preserves_manual_membership(self):
        self.p.submitter=self.g;self.p.save(update_fields=['submitter'])
        import_categories(self.p,self.cs,self.g,is_new=True)
        self.assertEqual(self.p.categories.count(),5)
        self.assertEqual(set(CategoryEvent.objects.values_list('actor_id',flat=True)),{self.g.pk})
        import_categories(self.p,[],self.g,is_new=False);self.assertEqual(self.p.categories.count(),5)
        self.assertTrue(StandardMetadataForm({'title_en':'Test','title_zh':'中文','categories':[c.pk for c in self.cs],'tags':[]},user=self.g).is_valid())
    def test_csrf_hidden_article_and_history_visibility(self):
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.a)
        self.assertEqual(strict.put(self.url,'{}',content_type='application/json').status_code,403)
        change_membership(self.cs[0],self.p,self.a,True);self.p.visible=False;self.p.save(update_fields=['visible'])
        self.assertEqual(self.client.get(self.url).status_code,404)
        self.assertNotContains(self.client.get(f'/categories/{self.cs[0].pk}/'),self.p.title_zh)
    def test_creator_and_description_escaped_and_legacy_unknown(self):
        legacy=Category.objects.create(name='历史分类')
        response=self.client.get(f'/categories/{legacy.pk}/');self.assertContains(response,'未知／历史导入');self.assertContains(response,'暂无可见操作记录')
        c,_=create_category('说明测试',self.a,'<img src=x onerror=alert(1)>')
        response=self.client.get(f'/categories/{c.pk}/');self.assertContains(response,'&lt;img');self.assertNotContains(response,'<img src=x')
        self.assertContains(response,self.a.username)
    def test_reverse_relation_and_clear_are_audited(self):
        c=self.cs[0];c.paper_set.add(self.p);c.paper_set.add(self.p);c.paper_set.clear();c.paper_set.clear()
        self.assertEqual(list(CategoryEvent.objects.order_by('id').values_list('action',flat=True)),['added','removed'])
    def test_all_old_categories_retained_no_forced_truncation(self):
        self.p.categories.set(self.cs)
        self.assertEqual(len(self.client.get(self.url).json()['categories']),5)
        self.assertFalse(self.client.get(self.url).json()['historical_over_limit'])
    def test_many_form_selections_use_one_field_without_relaxing_request_limits(self):
        cs=[create_category('更多分类'+str(i),self.a)[0] for i in range(40)]
        data={'title_en':'Test','title_zh':'中文','categories_json':json.dumps([c.pk for c in cs])}
        form=StandardMetadataForm(data,user=self.g)
        self.assertTrue(form.is_valid(),form.errors);self.assertEqual(form.cleaned_data['categories'].count(),40)
        for raw in ['[true]','{}','not-json']:
            self.assertFalse(StandardMetadataForm({**data,'categories_json':raw},user=self.g).is_valid())
    def test_admin_normalizes_names_and_rejects_duplicate_and_invalid_description(self):
        from .admin import CategoryMetadataForm
        c,_=create_category('Model',self.a)
        form=CategoryMetadataForm({'name':'ＭＯＤＥＬ','sort_order':0,'description':''})
        self.assertFalse(form.is_valid());self.assertIn('name',form.errors)
        form=CategoryMetadataForm({'name':'Unique','sort_order':0,'description':'x'*2001})
        self.assertFalse(form.is_valid())
    def test_invalid_paper_on_category_form_is_client_error(self):
        response=self.client.post(f'/categories/{self.cs[0].pk}/',{'action':'add','paper':'broken-uuid'})
        self.assertEqual(response.status_code,400)
    def test_uploader_display_does_not_invent_unknown_identity_or_expand_metadata_permissions(self):
        self.assertContains(self.client.get('/'),self.a.username)
        self.p.submitter=None;self.p.save(update_fields=['submitter'])
        self.assertContains(self.client.get('/'),'未知／历史导入')
        self.assertEqual(self.client.post(f'/papers/{self.p.pk}/metadata/',{'title_zh':'不能改','title_en':'No'}).status_code,404)
    def test_every_registered_user_can_edit_metadata_with_true_history_without_changing_creator(self):
        c=self.cs[0]
        response=self.client.post(f'/categories/{c.pk}/',{'action':'edit','name':'共同维护','description':'<img src=x onerror=alert(1)>','version':c.version})
        self.assertEqual(response.status_code,302);c.refresh_from_db();self.assertEqual(c.creator,self.a)
        event=c.events.get(action='updated');self.assertEqual(event.actor,self.b);self.assertEqual(event.changes['name']['before'],'分类0')
        self.assertIsNone(event.paper_id_snapshot)
        page=self.client.get(f'/categories/{c.pk}/');self.assertContains(page,'共同维护');self.assertContains(page,'&lt;img');self.assertNotContains(page,'<img src=x')
        update_category(c,c.name,c.description,self.b,c.version);self.assertEqual(c.events.count(),1)
    def test_unknown_creator_is_not_claimed_on_registered_edit(self):
        c=Category.objects.create(name='未知旧分类')
        update_category(c,'历史分类新名','新的说明',self.b,c.version);c.refresh_from_db()
        self.assertIsNone(c.creator);self.assertIsNone(c.created_at);self.assertEqual(c.events.get().actor,self.b)
    def test_metadata_stale_duplicate_invalid_and_failure_are_atomic(self):
        c=self.cs[0];old_version=c.version
        update_category(c,'First','说明',self.a,c.version);c.refresh_from_db()
        response=self.client.post(f'/categories/{c.pk}/',{'action':'edit','name':'Stale','description':'覆盖','version':old_version})
        self.assertEqual(response.status_code,409);self.assertContains(response,'Stale',status_code=409)
        for name,description in [(self.cs[1].name,'改'),('<script>x</script>',''),('x','x'*2001)]:
            with self.assertRaises(ValueError):update_category(c,name,description,self.b,c.version)
        from unittest.mock import patch
        with patch('library.category_policy.CategoryEvent.objects.create',side_effect=RuntimeError('test failure')):
            with self.assertRaises(RuntimeError):update_category(c,'Failed','',self.b,c.version)
        c.refresh_from_db();self.assertEqual(c.name,'First');self.assertEqual(c.events.count(),1)
    def test_category_metadata_csrf_guest_inactive_and_missing_version_boundaries(self):
        c=self.cs[0];url=f'/categories/{c.pk}/';data={'action':'edit','name':'Forged','description':'','version':c.version}
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.b);self.assertEqual(strict.post(url,data).status_code,403)
        self.assertEqual(self.client.post(url,{k:v for k,v in data.items() if k!='version'}).status_code,400)
        abnormal=User.objects.create_user('guest_reserved',password='test-password')
        inactive=User.objects.create_user('inactive_edit',password='test-password',is_active=False)
        for user in [self.g,abnormal,inactive]:
            self.client.force_login(user);self.assertIn(self.client.post(url,data).status_code,[302,403])
            with self.assertRaises(PermissionError):update_category(c,'Denied','',user,c.version)
        c.refresh_from_db();self.assertEqual(c.name,'分类0');self.assertFalse(c.events.exists())
    def test_admin_metadata_edit_uses_same_history_and_concurrency_rules(self):
        from .admin import CategoryMetadataForm,CategoryAdmin
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory
        c=self.cs[0];form=CategoryMetadataForm({'name':'管理员编辑','description':'新说明','sort_order':0,'version_token':c.version},instance=c)
        self.assertTrue(form.is_valid(),form.errors);request=RequestFactory().post('/');request.user=self.a
        CategoryAdmin(Category,AdminSite()).save_model(request,form.save(commit=False),form,True)
        c.refresh_from_db();self.assertEqual(c.events.get().actor,self.a);self.assertEqual(c.creator,self.a)
        stale=CategoryMetadataForm({'name':'过期','description':'','sort_order':0,'version_token':1},instance=c)
        self.assertFalse(stale.is_valid())
