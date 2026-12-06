import json

from bs4 import BeautifulSoup
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from .models import Category, PaperReaction
from .tests import make_paper


class PaperReactionTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user('paper-reactor-a')
        self.b = User.objects.create_user('paper-reactor-b')
        self.paper = make_paper('测试文章反应')
        self.url = reverse('paper-reaction', args=[self.paper.pk])
        self.client.force_login(self.a)

    def choose(self, emoji):
        return self.client.put(self.url, json.dumps({'emoji': emoji}), content_type='application/json')

    def test_one_reaction_per_reader_and_switch_or_withdraw(self):
        for _ in range(2):
            self.assertEqual(self.choose('💩').json(), {'counts': {'💩': 1}, 'mine': '💩'})
        self.client.force_login(self.b)
        self.assertEqual(self.choose('💩').json(), {'counts': {'💩': 2}, 'mine': '💩'})
        self.assertEqual(self.choose('tieba-huaji').json(), {'counts': {'💩': 1, 'tieba-huaji': 1}, 'mine': 'tieba-huaji'})
        for _ in range(2):
            self.assertEqual(self.client.delete(self.url).json(), {'counts': {'💩': 1}, 'mine': None})
        self.assertEqual(PaperReaction.objects.count(), 1)

    def test_home_uses_one_state_for_all_visible_cards(self):
        self.paper.categories.add(Category.objects.create(name='首页反应演示分类'))
        hidden = make_paper('隐藏文章')
        hidden.visible = False
        hidden.save(update_fields=['visible'])
        PaperReaction.objects.create(paper=hidden, user=self.a, emoji='❤️')
        self.choose('🔥')

        index = BeautifulSoup(self.client.get('/').content, 'html.parser')
        ident = str(self.paper.pk)
        self.assertEqual(len(index.select(f'[data-paper-reaction="{ident}"]')), 2)
        self.assertEqual(json.loads(index.select_one('#paper-reaction-states').string), {
            ident: {'counts': {'🔥': 1}, 'mine': '🔥'},
        })
        self.client.force_login(self.b)
        filtered = BeautifulSoup(self.client.get('/', {'q': '测试文章反应'}).content, 'html.parser')
        self.assertEqual(len(filtered.select(f'[data-paper-reaction="{ident}"]')), 1)
        self.assertEqual(json.loads(filtered.select_one('#paper-reaction-states').string)[ident], {
            'counts': {'🔥': 1}, 'mine': None,
        })

    def test_endpoint_keeps_visibility_auth_and_csrf_checks(self):
        self.assertEqual(self.choose('<img>').status_code, 400)
        self.assertEqual(self.choose(['🔥']).status_code, 400)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.a)
        self.assertEqual(strict.put(self.url, '{"emoji":"🔥"}', content_type='application/json').status_code, 403)
        self.paper.visible = False
        self.paper.save(update_fields=['visible'])
        self.assertEqual(self.choose('🔥').status_code, 404)
        self.client.logout()
        self.assertEqual(self.choose('🔥').status_code, 401)
