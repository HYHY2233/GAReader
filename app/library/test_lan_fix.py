import json
from django.contrib.auth.models import User
from django.test import TestCase, SimpleTestCase, Client, override_settings
from .models import Paper, Category
from .identity import create_anonymous_reader
from .forms import StandardMetadataForm, PaperMetadataEditForm
from .category_policy import import_categories, can_select_initial_categories
from config.network import lan_address

class CategoryUploadFixTests(TestCase):
    def setUp(self):
        self.guest=create_anonymous_reader()
        self.owner=User.objects.create_user('registered_owner',password='test-password')
        self.other=User.objects.create_user('another_reader',password='test-password')
        self.cats=[Category.objects.create(name='Category '+str(i)) for i in range(3)]
        self.paper=Paper.objects.create(title_en='P',title_zh='无分类论文',raw_hash='a'*64,content_hash='b'*64,submitter=self.guest)
        self.client.force_login(self.guest)
    def data(self,**extra):
        return {'title_en':'P','title_zh':'论文','tags':[], 'categories':[],**extra}
    def test_first_publication_allows_existing_categories_but_later_api_cannot_change(self):
        ids=[self.cats[0].pk,self.cats[0].pk,self.cats[1].pk]
        form=StandardMetadataForm(self.data(categories=ids),user=self.guest)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertFalse(form.fields['categories'].disabled)
        import_categories(self.paper,form.cleaned_data['categories'],self.guest,is_new=True)
        self.assertEqual(self.paper.categories.count(),2)
        url=f'/api/papers/{self.paper.pk}/categories/'
        self.assertFalse(self.client.get(url).json()['can_edit'])
        self.assertEqual(self.client.put(url,json.dumps({'categories':[]}),content_type='application/json').status_code,403)
        with self.assertRaises(PermissionError):import_categories(self.paper,[],self.guest,is_new=True)
        self.assertEqual(self.paper.categories.count(),2)
    def test_invalid_and_account_boundaries_fail_atomically(self):
        for ids in [[999999],[True]]:
            with self.subTest(ids=ids), self.assertRaises(ValueError):import_categories(self.paper,ids,self.guest,is_new=True)
            self.assertEqual(self.paper.categories.count(),0)
        self.guest.is_active=False;self.guest.save()
        self.assertFalse(can_select_initial_categories(self.guest))
        with self.assertRaises(PermissionError):import_categories(self.paper,[self.cats[0]],self.guest,is_new=True)
        abnormal=User.objects.create_user('guest_bad',password='test-password')
        self.assertFalse(can_select_initial_categories(abnormal))
    def test_guest_metadata_forgery_and_category_creation_rejected(self):
        self.paper.categories.add(self.cats[0])
        form=PaperMetadataEditForm(self.data(categories=[self.cats[1].pk],categories_present='1'),paper=self.paper,user=self.guest)
        self.assertFalse(form.is_valid());self.assertIn('categories',form.errors)
        self.assertEqual(self.client.post('/api/categories/',json.dumps({'name':'Guest forbidden'}),content_type='application/json').status_code,403)
        import_categories(self.paper,[self.cats[1]],self.guest,is_new=False)
        self.assertEqual(list(self.paper.categories.all()),[self.cats[0]])
    def test_registered_collaboration_does_not_require_paper_ownership(self):
        self.paper.submitter=self.owner;self.paper.save()
        url=f'/api/papers/{self.paper.pk}/categories/'
        self.client.force_login(self.other)
        self.assertEqual(self.client.put(url,json.dumps({'categories':[],'version':self.paper.category_version}),content_type='application/json').status_code,200)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.put(url,json.dumps({'categories':[self.cats[1].pk],'version':self.paper.category_version}),content_type='application/json').status_code,200)
    def test_home_topics_include_visible_uncategorized_and_exclude_hidden_only_topics(self):
        categorized=Paper.objects.create(title_en='Category P',title_zh='分类论文',raw_hash='c'*64,content_hash='d'*64,submitter=self.owner)
        categorized.categories.set(self.cats[:2])
        hidden=Paper.objects.create(title_en='Hidden',raw_hash='e'*64,content_hash='f'*64,visible=False)
        hidden.categories.add(self.cats[2])
        overview=self.client.get('/')
        self.assertContains(overview,'category-uncategorized')
        self.assertEqual(len(overview.context['sections']),3)
        self.assertEqual(overview.context['uncategorized_count'],1)
        self.assertEqual([c.visible_count for c in overview.context['categories']],[1,1])
        page=self.client.get('/?category=uncategorized')
        self.assertEqual(list(page.context['page'].object_list),[self.paper])
        self.assertContains(page,'分类：未分类')
        self.assertEqual(self.client.get('/?category=uncategorized&q=分类论文').context['page'].paginator.count,1)
        self.assertEqual(self.client.get('/?category=uncategorized&q=不存在').context['page'].paginator.count,0)
        self.assertEqual(Category.objects.count(),3)
    def test_simplified_wizard_keeps_direct_import_and_server_validation(self):
        response=self.client.get('/upload/paper/')
        self.assertContains(response,'name="source"')
        self.assertContains(response,'href="/upload/paper/?step=3"')
        self.assertNotContains(response,'name="result"')
        direct=self.client.get('/upload/paper/?step=3')
        self.assertContains(direct,'name="result"')
        self.assertNotContains(direct,'name="source"')
        self.assertNotContains(response,'字节级断点')
        self.assertNotContains(response,'旧版')
        form=StandardMetadataForm(self.data(),user=self.guest)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertNotIn('confirm',form.fields)
        self.assertTrue(StandardMetadataForm(self.data(categories=[c.pk for c in self.cats]),user=self.guest).is_valid())
        self.assertFalse(StandardMetadataForm(self.data(source_url='javascript:alert(1)'),user=self.guest).is_valid())
        self.assertEqual(self.client.post('/upload/result/',{}).status_code,400)

class LanConfigurationFixTests(SimpleTestCase):
    def test_only_explicit_rfc1918_addresses(self):
        self.assertIsNone(lan_address({}))
        self.assertEqual(lan_address({'lan_address':'192.168.31.187'}),'192.168.31.187')
        for value in ['0.0.0.0','127.0.0.1','8.8.8.8','::','172.18.0.1:8000','*',['192.168.31.187']]:
            with self.subTest(value=value),self.assertRaises(ValueError):lan_address({'lan_address':value})
    @override_settings(ALLOWED_HOSTS=['127.0.0.1','localhost','192.168.31.187'])
    def test_host_whitelist_and_csrf_remain_enforced(self):
        client=Client(enforce_csrf_checks=True)
        self.assertEqual(client.get('/healthz/',HTTP_HOST='192.168.31.187:8000').status_code,200)
        self.assertEqual(client.get('/healthz/',HTTP_HOST='evil.example').status_code,400)
        self.assertEqual(client.post('/anonymous/',{},HTTP_HOST='192.168.31.187:8000').status_code,403)
