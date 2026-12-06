import gzip
import json
from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import TestCase,RequestFactory
from .models import Paper
from .reaction_catalog import REACTION_IDS

class VisualIntegrationTests(TestCase):
    def test_reader_bootstraps_renderer_before_article_and_annotation_widgets(self):
        user=User.objects.create_user('visual-reader');paper=Paper.objects.create(title_en='Visual integration',title_zh='视觉集成',raw_hash='4'*64,content_hash='5'*64,submitter=user)
        request=RequestFactory().get(f'/papers/{paper.pk}/');request.user=user
        html=render_to_string('library/reader.html',{'paper':paper,'body':'<p>论文正文保持原样</p>','nav':{'sections':[],'figures':[],'tables':[],'equations':[]},'manifest':{},'user':user},request=request)
        soup=BeautifulSoup(html,'html.parser');scripts=[node.get('src','') for node in soup.select('script[src]')]
        def index(name):return next(i for i,s in enumerate(scripts) if '/'+name+'.' in s)
        self.assertLess(index('reader-reactions'),index('reaction-original'))
        self.assertLess(index('reaction-original'),index('reader'))
        self.assertLess(index('reaction-original'),index('reader-annotations'))
        self.assertEqual(soup.select_one('script[data-asset-base]')['data-asset-base'],'/static/reaction-original/')
        self.assertIsNotNone(soup.select_one('script[data-player-src*="reaction-original/lottie."]'))
        self.assertIsNotNone(soup.select_one('a[href*="reaction-original/NOTICE."]'))
        catalog = json.loads(soup.select_one('#reader-reaction-catalog').string)
        self.assertEqual(len(catalog['items']), 74)
        self.assertTrue(all(item['emoji'] in REACTION_IDS for item in catalog['items']))
        self.assertIsNotNone(soup.select_one('dialog#reaction-picker input[type="search"]'))
        self.assertEqual(soup.select_one('#article').get_text(),'论文正文保持原样')

    def test_reaction_catalog_has_local_original_icons_and_playback_layers(self):
        root = settings.BASE_DIR / 'static/reaction-original'
        catalog = json.loads((root / 'catalog.json').read_text('utf-8'))
        self.assertIn('❤️', catalog['quick'])
        self.assertNotIn('💡', catalog['quick'])
        self.assertEqual(sum('motion' in item for item in catalog['items']), 73)
        for item in catalog['items']:
            signature = (root / item['icon']).read_bytes()[:12]
            self.assertTrue(signature.startswith(b'\x89PNG') or signature[8:12] == b'WEBP')
            if 'motion' in item:
                for layer in ('activate-animation', 'effect-animation', 'around-animation', 'center-icon'):
                    with gzip.open(root / item['motion'] / f'{layer}.tgs', 'rt', encoding='utf-8') as stream:
                        self.assertTrue(json.load(stream)['layers'])
            if 'button_icon' in item:
                image = (root / item['button_icon']['path']).read_bytes()
                self.assertEqual(image[8:12], b'WEBP')
                self.assertIn(b'ANIM', image)
                self.assertGreater(item['button_icon']['duration'], 0)
        self.assertIn('MIT License', (root / 'LOTTIE-LICENSE.txt').read_text('utf-8-sig'))

    def test_existing_security_policy_allows_local_blob_images_without_expansion(self):
        response=self.client.get('/login/');policy=response['Content-Security-Policy']
        self.assertIn("img-src 'self' data: blob:",policy)
        self.assertIn("script-src 'self' 'wasm-unsafe-eval'",policy)
        self.assertIn("style-src 'self';",policy)
        self.assertNotIn("'unsafe-inline'",policy)
