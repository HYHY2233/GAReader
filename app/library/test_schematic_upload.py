import hashlib
import io
import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .models import MaterialType, Paper
from .test_annotations import fixture_pdf
from .revisions import revision_dir


class SchematicUploadTests(TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(dir=settings.DATA_DIR)
        self.addCleanup(root.cleanup)
        self.enterContext(self.settings(DATA_DIR=Path(root.name)))
        user = User.objects.create_user('drawing-reader', password='test-password-1')
        self.client.force_login(user)
        self.url = reverse('upload-schematic')

    def upload(self, name, data, **fields):
        return self.client.post(self.url, {'source': SimpleUploadedFile(name, data), **fields})

    def test_native_formats_publish_and_reopen_original(self):
        for extension in ('PNG', 'JPEG', 'PDF'):
            with self.subTest(extension=extension):
                if extension == 'PDF':
                    raw = fixture_pdf()
                    file_key = 'original.pdf'
                else:
                    stream = io.BytesIO()
                    Image.new('RGB', (12, 10), 'white').save(stream, format=extension)
                    raw = stream.getvalue()
                    file_key = 'image-0.' + extension.lower()
                response = self.upload(f'控制回路.{extension}', raw)
                paper = Paper.objects.get(source_sha256=hashlib.sha256(raw).hexdigest())
                self.assertRedirects(response, reverse('reader', args=[paper.pk]))
                self.assertEqual(paper.title_zh, '控制回路')
                self.assertEqual(paper.material_type, MaterialType.SCHEMATIC)
                self.assertEqual(paper.current_revision.content_format, 'schematic-original')
                file_url = reverse('revision-file', args=[paper.pk, paper.current_revision_id, file_key])
                with closing(self.client.get(file_url)) as original:
                    self.assertEqual(b''.join(original.streaming_content), raw)
                self.assertContains(self.client.get(response.url), file_url)
                self.assertEqual(self.upload('副本.' + extension, raw, title='另一个标题').url, response.url)
                self.assertContains(self.client.get('/?material_type=schematic'), response.url)
        self.assertEqual(Paper.objects.count(), 3)

    def test_entrypoints_and_invalid_files(self):
        self.assertNotContains(self.client.get('/?material_type=schematic'), self.url)
        self.assertContains(self.client.get('/upload/'), self.url)
        for name in ('损坏.png', '误选.txt'):
            self.assertEqual(self.upload(name, b'invalid').status_code, 400)
        response = self.client.post(self.url, {'source': [SimpleUploadedFile('a.png', b'1'),
                                                          SimpleUploadedFile('b.png', b'2')]})
        self.assertContains(response, '每次选择一份图纸', status_code=400)
        self.assertFalse(Paper.objects.exists())
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), '/login/?next=' + self.url, fetch_redirect_response=False)

    def test_html_animation_preview_and_original(self):
        raw = (settings.BASE_DIR/'static'/'schematic-circulation.html').read_bytes()
        uploaded = self.upload('循环水.HTM', raw)
        paper = Paper.objects.get()
        self.assertRedirects(uploaded, reverse('reader', args=[paper.pk]))
        self.assertEqual(self.upload('循环水.html', raw).url, uploaded.url)
        url = reverse('revision-file', args=[paper.pk, paper.current_revision_id, 'drawing.html'])
        reader = self.client.get(uploaded.url)
        self.assertContains(reader, f'src="{url}?play=1"')
        self.assertContains(reader, 'sandbox="allow-scripts"')
        self.assertNotContains(reader, 'function setPaused')
        self.assertIn(f'frame-src http://testserver{url}', reader['Content-Security-Policy'])
        with closing(self.client.get(url)) as download:
            self.assertIn('attachment', download['Content-Disposition'])
            self.assertEqual(b''.join(download.streaming_content), raw)
        with closing(self.client.get(url + '?play=1')) as play:
            self.assertEqual(play['Content-Type'], 'text/html; charset=utf-8')
            self.assertIn('sandbox allow-scripts;', play['Content-Security-Policy'])
            self.assertNotIn('allow-same-origin', play['Content-Security-Policy'])
            self.assertEqual(b''.join(play.streaming_content), raw)
        paper.visible = False
        paper.save(update_fields=['visible'])
        self.assertEqual(self.client.get(url + '?play=1').status_code, 404)
        paper.visible = True
        paper.save(update_fields=['visible'])
        (revision_dir(paper.current_revision)/'drawing.html').write_bytes(b'changed')
        self.assertEqual(self.client.get(url + '?play=1').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_invalid_html_does_not_publish(self):
        for raw in (b'plain text', b'<main>\xff</main>', b'<main>\x00</main>'):
            self.assertEqual(self.upload('图纸.html', raw).status_code, 400)
        self.assertFalse(Paper.objects.exists())
