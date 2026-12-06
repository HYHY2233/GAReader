"""v3 controlled metadata, home indexing and preservation regression tests."""
import json
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from .models import Tag, Category, MaterialType, Paper, Comment, Rating, AnnotationAnchor
from .forms import MetadataForm
from .tests import UploadTests, make_paper

class TagWorkflowTests(TestCase):
    setUp=UploadTests.setUp
    upload=UploadTests.upload
    def test_normalized_unique_display(self):
        tag=Tag.objects.create(name='  ＰｙＴｈｏｎ　  模型  ')
        self.assertEqual(tag.name,'PyThon 模型');self.assertEqual(tag.normalized_name,'python 模型')
        duplicate=Tag(name='python   模型')
        with self.assertRaises(ValidationError):duplicate.full_clean()
        with self.assertRaises(IntegrityError),transaction.atomic():duplicate.save()
    def test_active_one_to_five_distinct_unknown_and_category(self):
        tags=[Tag.objects.create(name='标签'+str(n)) for n in range(6)]
        good={'categories':[self.category.pk],'tags':[tags[0].pk,tags[0].pk]}
        form=MetadataForm(good);self.assertTrue(form.is_valid(),form.errors);self.assertEqual(form.cleaned_data['tags'].count(),1)
        for ids in [[],[999999],[t.pk for t in tags]]:
            form=MetadataForm({**good,'tags':ids});self.assertFalse(form.is_valid());self.assertIn('tags',form.errors)
        tags[0].active=False;tags[0].save()
        self.assertFalse(MetadataForm(good).is_valid())
        self.assertTrue(MetadataForm({'tags':[tags[1].pk]}).is_valid())
    def test_direct_upload_missing_tags_and_preview_revalidation_metadata(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .tests import MINI
        response=self.client.post('/upload/',{'categories':[self.category.pk],'html':SimpleUploadedFile('paper.html',MINI.encode())})
        self.assertContains(response,'请至少选择1个标签');self.assertEqual(Paper.objects.count(),0)
        staged=self.upload()['Location'];self.tag.active=False;self.tag.save()
        self.assertContains(self.client.post(staged,{'confirm':'yes'}),'分类或标签无效');self.assertEqual(Paper.objects.count(),0)
        replacement=Tag.objects.create(name='新标签')
        saved=self.client.post(staged+'metadata/',{'categories':[self.category.pk],'tags':[replacement.pk], 'title_zh':'新题名'})
        self.assertEqual(saved.status_code,302)
        self.assertContains(self.client.get(staged),'新标签');self.assertContains(self.client.get(staged),'新题名')
        self.assertEqual(self.client.post(staged,{'confirm':'yes'}).status_code,302)
        paper=Paper.objects.get();self.assertEqual(list(paper.tags.all()),[replacement]);self.assertFalse(paper.has_pdf)
        self.assertContains(self.client.get(f'/papers/{paper.pk}/'),'未提供原版 PDF')
    def test_metadata_does_not_revise_or_bump_created_at_and_owner_permission(self):
        staged=self.upload()['Location'];self.client.post(staged,{'confirm':'yes'})
        paper=Paper.objects.get();before=(paper.created_at,paper.raw_hash,paper.content_hash,paper.current_revision_id,paper.revisions.count())
        tag=Tag.objects.create(name='第二个标签');category=Category.objects.create(name='另一个大类')
        response=self.client.post(f'/papers/{paper.pk}/metadata/',{'tags':[tag.pk],'categories':[category.pk],
            'category_version':paper.category_version,'title_zh':'更新中文题名'})
        self.assertEqual(response.status_code,302);paper.refresh_from_db()
        self.assertEqual(before,(paper.created_at,paper.raw_hash,paper.content_hash,paper.current_revision_id,paper.revisions.count()))
        self.client.force_login(self.other);self.assertEqual(self.client.get(f'/papers/{paper.pk}/metadata/').status_code,404)
    def test_home_lists_topics_for_the_current_material_type(self):
        p=make_paper();q=make_paper('另一篇');empty=Category.objects.create(name='空类',sort_order=-1)
        manual_topic=Category.objects.create(name='软件工作流')
        q.material_type=MaterialType.SOFTWARE_MANUAL;q.save(update_fields=['material_type'])
        p.categories.add(self.category);q.categories.add(manual_topic);p.tags.add(self.tag)
        t=Tag.objects.create(name='另标签');p.tags.add(t)
        Rating.objects.create(paper=p,user=self.user,dimension='interesting',value=5)
        Rating.objects.create(paper=p,user=self.other,dimension='interesting',value=3)
        response=self.client.get('/');self.assertEqual(response.context['total'],1)
        self.assertIsNone(response.context['page'])
        self.assertEqual([tab['name'] for tab in response.context['material_tabs']],
                         ['论文','规范标准','软件说明手册','原理图','其它文章'])
        self.assertEqual([tab['count'] for tab in response.context['material_tabs']],[1,0,1,0,0])
        self.assertEqual([section['name'] for section in response.context['sections']],
                         [self.category.name])
        self.assertEqual(list(response.context['recent']),[p])
        self.assertNotContains(response,empty.name)
        self.assertNotContains(response,manual_topic.name)
        for params in [{'tag':self.tag.pk},{'category':self.category.pk,'q':p.title_zh,'sort':'interesting'},
                       {'category':self.category.pk,'material_type':'paper'}]:
            page=self.client.get('/',params).context['page'];self.assertEqual(len(page),1)
            self.assertEqual((page[0].interesting_avg,page[0].interesting_count),(4,2))
        q.tags.add(self.tag)
        manuals = self.client.get('/',{'material_type':'software_manual'})
        self.assertIsNone(manuals.context['page'])
        self.assertEqual(list(manuals.context['recent']),[q])
        self.assertEqual([section['name'] for section in manuals.context['sections']], [manual_topic.name])
        self.assertEqual(list(manuals.context['sections'][0]['papers']),[q])
        self.assertNotContains(manuals,self.category.name)
        scoped = self.client.get('/',{'material_type':'software_manual','category':manual_topic.pk,'tag':self.tag.pk})
        self.assertEqual(list(scoped.context['page']),[q])
        self.assertEqual(list(scoped.context['categories']),[manual_topic])
        self.assertNotContains(scoped,empty.name)
        self.assertNotContains(scoped,'未分类（0）')
        cross_type = self.client.get('/',{'material_type':'paper','category':manual_topic.pk})
        self.assertEqual(list(cross_type.context['page']),[])
        self.assertEqual(cross_type.context['selected_category'],manual_topic)
        self.assertContains(cross_type,
                            f'<option value="{manual_topic.pk}" selected>{manual_topic.name}（0）</option>', html=True)
        for kind in ('specification','schematic','other'):
            with self.subTest(kind=kind):
                empty_tab = self.client.get('/',{'material_type':kind})
                self.assertEqual(empty_tab.context['sections'],[])
                self.assertContains(empty_tab,'暂无资料')
        self.assertCountEqual(self.client.get('/',{'tag':self.tag.pk}).context['page'],[p,q])
        q.categories.add(self.category)
        shared = self.client.get('/',{'material_type':'software_manual'})
        self.assertEqual([section['name'] for section in shared.context['sections']], [self.category.name,manual_topic.name])

    def test_owner_can_move_material_without_changing_topics_or_revision(self):
        staged=self.upload()['Location'];self.client.post(staged,{'confirm':'yes'})
        paper=Paper.objects.get()
        original_revision=paper.current_revision_id
        url=f'/papers/{paper.pk}/metadata/'
        self.assertEqual(self.client.post(url,{'material_type':'custom','tags':[self.tag.pk]}).status_code,200)
        paper.refresh_from_db()
        self.assertEqual(paper.material_type,MaterialType.PAPER)
        self.assertEqual(self.client.post(url,{'material_type':'schematic','tags':[self.tag.pk]}).status_code,302)
        self.assertEqual(self.client.post(url,{'title_zh':'新题名','tags':[self.tag.pk]}).status_code,302)
        paper.refresh_from_db()
        self.assertEqual(paper.material_type,MaterialType.SCHEMATIC)
        self.assertEqual(paper.current_revision_id,original_revision)
        self.assertEqual(list(paper.categories.all()),[self.category])
    def test_admin_merge_preserves_records_and_deactivation(self):
        from .admin import TagAdmin
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory
        from unittest.mock import patch
        p=make_paper();other=Tag.objects.create(name='待合并');p.tags.add(other,self.tag)
        request=RequestFactory().post('/',{'confirm_merge':'1','target':str(self.tag.pk)})
        modeladmin=TagAdmin(Tag,AdminSite())
        with patch.object(modeladmin,'message_user'):
            modeladmin.merge(request,Tag.objects.filter(pk__in=[other.pk,self.tag.pk]))
        self.assertEqual(list(p.tags.all()),[self.tag]);other.refresh_from_db();self.assertFalse(other.active)

    def test_inactive_history_requires_explicit_removal_on_metadata_edit(self):
        staged=self.upload()['Location'];self.client.post(staged,{'confirm':'yes'})
        paper=Paper.objects.get();before=(paper.content_hash,paper.current_revision_id,paper.created_at)
        self.tag.active=False;self.tag.save()
        url=f'/papers/{paper.pk}/metadata/'
        response=self.client.post(url,{'categories':[self.category.pk],'title_zh':'只修改标题','tags':[]})
        self.assertEqual(response.status_code,302)
        self.assertEqual(list(paper.tags.all()),[self.tag]);paper.refresh_from_db()
        self.assertEqual((paper.content_hash,paper.current_revision_id,paper.created_at),before)
        self.assertContains(self.client.get(url),'历史停用标签')
        active=Tag.objects.create(name='新的有效词')
        removed=self.client.post(url,{'categories':[self.category.pk],'tags':[active.pk],'remove_inactive_tags':[self.tag.pk]})
        self.assertEqual(removed.status_code,302);self.assertEqual(list(paper.tags.all()),[active])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url,{'categories':[self.category.pk],'tags':[active.pk]}).status_code,404)

    def test_new_install_defaults_and_repeated_setup_preserve_admin_decisions(self):
        from .tagging import initialize_vocabulary, DEFAULT_TAG_NAMES
        disabled=Tag.objects.create(name='管理员另外停用的词',active=False)
        self.assertEqual(initialize_vocabulary(new_install=False),[])
        self.assertEqual(len(initialize_vocabulary(new_install=True)),len(DEFAULT_TAG_NAMES))
        disabled.refresh_from_db();self.assertFalse(disabled.active)
        tag=Tag.objects.get(name='NMPC');tag.active=False;tag.save()
        initialize_vocabulary(new_install=False);tag.refresh_from_db();self.assertFalse(tag.active)

    def test_empty_vocabulary_link_is_only_offered_to_admin(self):
        metadata_url=self.upload()['Location']+'metadata/'
        Tag.objects.update(active=False)
        self.assertContains(self.client.get(metadata_url),'请联系管理员')
        self.user.is_staff=True;self.user.is_superuser=True;self.user.save()
        self.assertContains(self.client.get(metadata_url),'/admin/library/tag/?active__exact=0')
