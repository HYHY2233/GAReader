import hashlib
import http.cookiejar
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'app'))

with tempfile.TemporaryDirectory(prefix='gareader-linux-http-') as tmp:
    data = Path(tmp)
    (data/'local.json').write_text(json.dumps({
        'secret_key': secrets.token_hex(32), 'instance_id': secrets.token_hex(16),
    }), encoding='utf-8')
    os.environ['PAPER_LIBRARY_DATA'] = str(data)
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    import django
    django.setup()
    from django.conf import settings
    settings.STATIC_ROOT = data/'static'
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.utils.http import urlencode
    from waitress.server import create_server

    call_command('migrate', interactive=False, verbosity=0)
    call_command('collectstatic', interactive=False, verbosity=0)
    from config.wsgi import application
    username, password = 'sandbox-review', secrets.token_urlsafe(24)
    reader = get_user_model().objects.create_user(username, password=password)
    assert not reader.is_staff and not reader.is_superuser
    server = create_server(application, host='127.0.0.1', port=0, threads=6)
    base = f'http://127.0.0.1:{server.effective_port}'
    threading.Thread(target=server.run, daemon=True).start()
    cookies = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cookies),
    )

    def request(url, data=None, content_type=None):
        headers = {}
        if data is not None:
            headers['Content-Type'] = content_type
            headers['X-CSRFToken'] = next(item.value for item in cookies if item.name == settings.CSRF_COOKIE_NAME)
        with opener.open(urllib.request.Request(base+url, data=data, headers=headers), timeout=25) as response:
            return response.status, response.geturl(), response.headers, response.read()

    try:
        request('/login/')
        token = next(cookie.value for cookie in cookies if cookie.name == settings.CSRF_COOKIE_NAME)
        _, target, _, _ = request('/login/', urlencode({
            'username': username, 'password': password, 'next': '/upload/',
            'csrfmiddlewaretoken': token,
        }).encode(), 'application/x-www-form-urlencoded')
        assert target == base+'/upload/', target
        with ZipFile(ROOT/'app/resources/v5/zh_standard.gareader.zip') as fixture:
            for suffix in ('pdf', 'docx'):
                name = 'original.'+suffix
                payload = fixture.read('sources/'+name)
                code, _, _, body = request('/batches/', json.dumps({
                    'kind': 'task', 'files': [{'name': name, 'size': len(payload)}],
                    'client_key': str(uuid.uuid4()), 'document_type': 'paper',
                }).encode(), 'application/json')
                assert code == 201
                job = json.loads(body)
                path = job['url']
                boundary = uuid.uuid4().hex
                multipart = (
                    (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
                     'Content-Type: application/octet-stream\r\n\r\n').encode()
                    + payload + f'\r\n--{boundary}--\r\n'.encode()
                )
                code, _, _, _ = request(path+'upload/', multipart, 'multipart/form-data; boundary='+boundary)
                assert code == 202
                start = time.monotonic()
                while time.monotonic()-start < 80:
                    _, _, _, body = request(path+'status/')
                    status = json.loads(body)
                    if status['state'] in {'completed', 'failed', 'partial', 'cancelled', 'interrupted'}:
                        break
                    time.sleep(.2)
                assert status['state'] == 'completed', [(item['state'], item['error']) for item in status['items']]
                item = status['items'][0]
                assert item['state'] == 'ready' and item['download_url']
                _, _, _, page = request(status['continue_url'])
                assert '任务包已生成'.encode() in page
                code, _, headers, archive = request(item['download_url'])
                assert code == 200
                assert headers['X-Content-SHA256'] == hashlib.sha256(archive).hexdigest()
                with ZipFile(io.BytesIO(archive)) as task:
                    manifest = json.loads(task.read('task.json'))
                    original = manifest['inputs'][0]
                    assert original['sha256'] == hashlib.sha256(payload).hexdigest()
                    assert task.read(original['path']) == payload
                print(f'{suffix.upper()} upload and downloaded task ZIP verified', flush=True)
    finally:
        server.close()
