import tempfile
from pathlib import Path

from bs4 import BeautifulSoup
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .article import load_article
from .identity import create_anonymous_reader
from .revisions import ensure_revision
from .storage import write_bundle
from .tests import MINI, make_paper


class ReaderFeedbackTests(TestCase):
    def page(self, user):
        self.client.force_login(user)
        paper = make_paper('Reader feedback fixture')
        with tempfile.TemporaryDirectory() as directory, override_settings(DATA_DIR=Path(directory)):
            write_bundle(Path(directory)/'papers'/str(paper.pk), load_article(MINI.encode()), MINI.encode())
            ensure_revision(paper)
            response = self.client.get(f'/papers/{paper.pk}/')
        self.assertEqual(response.status_code, 200)
        return BeautifulSoup(response.content, 'html.parser')

    def test_ratings_and_comments_precede_scientific_content(self):
        soup = self.page(User.objects.create_user('reader-feedback', password='fixture-only'))
        layout = soup.select_one('#reading-layout')
        comments = soup.select_one('#article-comments')
        feedback = soup.select_one('#article-feedback')
        self.assertIs(comments.parent, layout.find_previous_sibling('div'))
        self.assertIs(feedback, comments.parent.find_previous_sibling('div'))
        for section in (comments, feedback):
            self.assertIsNone(section.find_parent(id='article'))
            self.assertIsNone(section.find_parent('dialog'))
        self.assertIs(soup.select_one('#rating-rows').find_parent(id='article-feedback'), feedback)
        for identifier in ['comment-form', 'comment-body', 'comment-list', 'comment-toggle']:
            matches = soup.select('#' + identifier)
            self.assertEqual(len(matches), 1)
            self.assertIs(matches[0].find_parent(id='article-comments'), comments)
        self.assertEqual(soup.select_one('#comment-write')['aria-controls'], 'comment-form')
        self.assertEqual(soup.select_one('#comment-toggle')['aria-controls'], 'comment-list')
        self.assertTrue(soup.select_one('#comment-form').has_attr('hidden'))
        self.assertTrue(soup.select_one('#comment-toggle').has_attr('hidden'))
        self.assertIsNotNone(soup.select_one('#annotation-form'))
        self.assertIsNotNone(soup.select_one('#formula-original-mode'))
        for kind, target in [('scores', 'article-ratings'), ('comments', 'article-comments')]:
            self.assertEqual(soup.select_one('[data-panel='+kind+']')['aria-controls'], target)
            self.assertEqual(soup.select_one('#'+target+'-title')['tabindex'], '-1')
        self.assertEqual(soup.select_one('#comment-body')['maxlength'], '5000')
        self.assertTrue(soup.select_one('#comment-empty').has_attr('hidden'))
        self.assertNotIn('临时身份', feedback.get_text())

    def test_anonymous_identity_uses_existing_classifier_and_is_escaped(self):
        guest = create_anonymous_reader()
        guest.first_name = '<img src=x onerror=alert(1)>'
        guest.save(update_fields=['first_name'])
        soup = self.page(guest)
        identity = soup.select_one('.feedback-identity')
        self.assertIn('临时身份', identity.get_text())
        self.assertIn(guest.first_name, identity.get_text())
        self.assertIsNone(identity.select_one('img'))

    def test_logged_out_reader_still_requires_existing_entry(self):
        paper = make_paper('Login fixture')
        response = self.client.get(f'/papers/{paper.pk}/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
