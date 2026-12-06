import tempfile
from pathlib import Path

from bs4 import BeautifulSoup
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .article import load_article
from .identity import create_anonymous_reader
from .models import Category
from .revisions import ensure_revision
from .storage import write_bundle
from .tests import MINI, make_paper


class CategoryEntryPointsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('entry-reader', password='fixture-only')
        self.category = Category.objects.create(name='现有分类')
        self.client.force_login(self.user)

    def soup(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return BeautifulSoup(response.content, 'html.parser')

    def test_filtered_category_links_to_existing_add_flow(self):
        link = self.soup(f'/?category={self.category.pk}').select_one('[data-category-add]')
        self.assertEqual(link.get_text(), '加入论文')
        self.assertEqual(link['href'], f'/categories/{self.category.pk}/#add-papers')
        section = self.soup(link['href']).select_one('#add-papers')
        self.assertEqual(section.select_one('h2').get_text(), '加入论文')
        self.assertIsNotNone(section.select_one('#category-paper-search'))

    def test_no_add_action_for_uncategorized_invalid_or_all(self):
        for url in ['/', '/?category=uncategorized', '/?category=999999', '/?category=invalid', '/?q=test', '/?category=']:
            with self.subTest(url=url):
                self.assertIsNone(self.soup(url).select_one('[data-category-add]'))

    def test_guest_has_no_mutating_category_entry(self):
        for user in [create_anonymous_reader(), User.objects.create_user('guest_fake', password='fixture-only')]:
            self.client.force_login(user)
            self.assertIsNone(self.soup(f'/?category={self.category.pk}').select_one('[data-category-add]'))
            self.assertIsNone(self.soup(f'/categories/{self.category.pk}/').select_one('#add-papers'))

    def reader_soup(self):
        paper = make_paper('Category entry fixture')
        with tempfile.TemporaryDirectory() as directory, override_settings(DATA_DIR=Path(directory)):
            write_bundle(Path(directory)/'papers'/str(paper.pk), load_article(MINI.encode()), MINI.encode())
            ensure_revision(paper)
            return self.soup(f'/papers/{paper.pk}/')

    def test_reader_has_direct_button_and_preserves_one_shared_editor(self):
        soup = self.reader_soup()
        button = soup.select_one('.readerbar [data-panel=categories]')
        self.assertEqual(button.get_text(), '分类')
        self.assertEqual(button['aria-controls'], 'reader-category-editor')
        self.assertIsNotNone(soup.select_one('.readerbar [data-panel=more]'))
        self.assertEqual(len(soup.select('#reader-category-editor')), 1)
        self.assertIsNotNone(soup.select_one('[data-section=more] #reader-category-editor'))

    def test_guest_can_open_shared_read_only_category_information(self):
        self.client.force_login(create_anonymous_reader())
        soup = self.reader_soup()
        self.assertIsNotNone(soup.select_one('.readerbar [data-panel=categories]'))
        self.assertEqual(len(soup.select('#reader-category-editor')), 1)

    def test_logged_out_entry_still_requires_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(f'/?category={self.category.pk}'), f'/login/?next=/%3Fcategory%3D{self.category.pk}', fetch_redirect_response=False)
