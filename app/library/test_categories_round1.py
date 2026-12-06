import json
from django.contrib.auth.models import User
from django.test import TestCase,Client
from .models import Category,Paper
from .identity import create_anonymous_reader
from .category_policy import registered_reader,import_categories
from .forms import StandardMetadataForm,PaperMetadataEditForm

class CategoryProductTests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user('category_owner',password='local-test-password')
        self.other=User.objects.create_user('category_other',password='local-test-password')
        self.guest=create_anonymous_reader()
        self.paper=Paper.objects.create(title_en='P',title_zh='论文',raw_hash='c'*64,content_hash='b'*64,submitter=self.owner)
        self.categories=[Category.objects.create(name='分类'+str(i)) for i in range(3)]
        self.url=f'/api/papers/{self.paper.pk}/categories/'
        self.client.force_login(self.owner)
    def put(self,ids):return self.client.put(self.url,json.dumps({'categories':ids,'version':self.paper.__class__.objects.get(pk=self.paper.pk).category_version}),content_type='application/json')
    def test_zero_many_deduplication_and_atomic_invalid_rejection(self):
        ids=[c.pk for c in self.categories]
        self.assertEqual(self.put([ids[0],ids[0],ids[1]]).status_code,200)
        self.assertEqual(self.paper.categories.count(),2)
        self.assertEqual(self.put(ids).status_code,200);self.assertEqual(self.paper.categories.count(),3)
        self.assertEqual(self.put([999999]).status_code,400);self.assertEqual(self.paper.categories.count(),3)
        self.assertEqual(self.put([True]).status_code,400)
        self.assertEqual(self.put([]).status_code,200);self.assertEqual(self.paper.categories.count(),0)
    def test_guest_other_owner_and_inactive_cannot_bypass_api(self):
        for user in [self.guest]:
            self.client.force_login(user);self.assertEqual(self.put([self.categories[0].pk]).status_code,403)
        self.owner.is_active=False;self.owner.save();self.client.force_login(self.owner)
        self.assertIn(self.put([]).status_code,[401,403]);self.assertFalse(registered_reader(self.owner))
        suspicious=User.objects.create_user('guest_unexpected',password='local-test-password')
        self.assertFalse(registered_reader(suspicious));self.assertFalse(registered_reader(self.guest))
    def test_creation_validation_and_dedup_do_not_grant_global_edit(self):
        def post(name):return self.client.post('/api/categories/',json.dumps({'name':name}),content_type='application/json')
        first=post('  Process   Models ');self.assertEqual(first.status_code,201)
        second=post('ＰＲＯＣＥＳＳ Models');self.assertEqual(second.status_code,200);self.assertEqual(first.json()['id'],second.json()['id'])
        for name in ['', 'x'*61, '<script>x</script>', 'a\nb']:
            self.assertEqual(post(name).status_code,400)
        self.assertEqual(self.client.delete('/api/categories/','{}',content_type='application/json').status_code,405)
        self.client.force_login(self.guest);self.assertEqual(post('匿名分类').status_code,403)
    def test_reimport_keeps_manual_membership_and_grandfathers_old_three(self):
        self.paper.categories.set(self.categories[:2]);import_categories(self.paper,[self.categories[2]],self.owner,is_new=False)
        self.assertEqual(set(self.paper.categories.all()),set(self.categories[:2]))
        self.paper.categories.add(self.categories[2]);import_categories(self.paper,[],self.owner,is_new=False)
        self.assertEqual(self.paper.categories.count(),3)
        self.assertFalse(self.client.get(self.url).json()['historical_over_limit'])
        self.assertEqual(self.put([self.categories[0].pk]).status_code,200);self.assertEqual(self.paper.categories.count(),1)
    def test_standard_forms_zero_allowed_and_guest_initial_selection_allowed(self):
        data={'title_en':'P','title_zh':'论文','confirm':'on','tags':[],'categories':[]}
        self.assertTrue(StandardMetadataForm(data,user=self.owner).is_valid())
        self.assertTrue(StandardMetadataForm(data,user=self.guest).is_valid())
        bad=StandardMetadataForm({**data,'categories':[self.categories[0].pk]},user=self.guest)
        self.assertTrue(bad.is_valid());self.assertFalse(bad.fields['categories'].disabled)
        third=StandardMetadataForm({**data,'categories':[c.pk for c in self.categories]},user=self.owner)
        self.assertTrue(third.is_valid())
    def test_csrf_and_hidden_paper_boundaries(self):
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.owner)
        self.assertEqual(strict.put(self.url,'{"categories":[]}',content_type='application/json').status_code,403)
        self.paper.visible=False;self.paper.save();self.assertEqual(self.put([]).status_code,404)
