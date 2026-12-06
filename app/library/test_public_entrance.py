import json
from pathlib import Path
from tempfile import TemporaryDirectory
from django.conf import settings
from django.http import HttpResponse
from django.test import SimpleTestCase, TestCase, RequestFactory, Client, override_settings
from waitress.proxy_headers import proxy_headers_middleware
from config.public_origin import load_public_host
from .public_entrance import PublicEntranceMiddleware


class PublicConfigurationTests(SimpleTestCase):
    def test_only_explicit_single_dns_host(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'public-entrance.json'
            self.assertIsNone(load_public_host(path))
            path.write_text(json.dumps({'host':'gareader.space'}))
            self.assertEqual(load_public_host(path),'gareader.space')
            for value in ['*','.gareader.space','https://gareader.space','gareader.space:443','127.0.0.1','gareader.space/','evil.example\ngareader.space',None,[]]:
                path.write_text(json.dumps({'host':value}))
                with self.subTest(value=value),self.assertRaises(ValueError):load_public_host(path)
            path.write_text(json.dumps({'host':'gareader.space','extra':True}))
            with self.assertRaises(ValueError):load_public_host(path)

    def test_waitress_trusts_only_loopback_scheme_and_clears_other_headers(self):
        captured=[]
        def app(environ,start_response):
            captured.append(environ.copy());start_response('200 OK',[]);return [b'ok']
        wrapped=proxy_headers_middleware(app,trusted_proxy='127.0.0.1',trusted_proxy_headers={'x-forwarded-proto'},clear_untrusted=True)
        for peer,scheme in [('127.0.0.1','https'),('192.168.31.55','http')]:
            environ={'REMOTE_ADDR':peer,'wsgi.url_scheme':'http','SERVER_NAME':'localhost','SERVER_PORT':'8000','HTTP_HOST':'gareader.space','HTTP_X_FORWARDED_PROTO':'https','HTTP_X_FORWARDED_HOST':'evil.example','HTTP_X_FORWARDED_FOR':'8.8.8.8'}
            list(wrapped(environ,lambda *args:None))
            self.assertEqual(captured[-1]['wsgi.url_scheme'],scheme)
            self.assertEqual(captured[-1]['HTTP_HOST'],'gareader.space')
            self.assertNotIn('HTTP_X_FORWARDED_HOST',captured[-1])
            self.assertNotIn('HTTP_X_FORWARDED_FOR',captured[-1])
            self.assertEqual(captured[-1]['REMOTE_ADDR'],peer)


@override_settings(PUBLIC_HOST='gareader.space',ALLOWED_HOSTS=['gareader.space','127.0.0.1','192.168.31.187'])
class PublicCookieTests(SimpleTestCase):
    def response(self,request):
        response=HttpResponse('ok')
        for name in ['session','csrf','guest']:response.set_cookie(name,'synthetic')
        return response

    def test_public_cookies_secure_and_lan_http_preserved(self):
        middleware=PublicEntranceMiddleware(self.response)
        for host,secure in [('gareader.space',True),('192.168.31.187:8000',False)]:
            response=middleware(RequestFactory().get('/',HTTP_HOST=host,secure=secure))
            self.assertEqual(response.status_code,200)
            self.assertTrue(all(bool(cookie['secure'])==secure for cookie in response.cookies.values()))
            self.assertEqual('Strict-Transport-Security' in response,secure)

    def test_public_http_spoofed_proxy_header_does_not_grant_https(self):
        request=RequestFactory().get('/',HTTP_HOST='gareader.space',HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual(PublicEntranceMiddleware(self.response)(request).status_code,400)


@override_settings(PUBLIC_HOST='gareader.space',ALLOWED_HOSTS=['gareader.space','127.0.0.1','192.168.31.187'],CSRF_TRUSTED_ORIGINS=['https://gareader.space'])
class PublicRequestBoundaryTests(TestCase):
    def test_guest_login_csrf_secure_cookies_and_admin_boundary(self):
        client=Client(enforce_csrf_checks=True)
        self.assertEqual(client.get('/healthz/',HTTP_HOST='evil.example',secure=True).status_code,400)
        self.assertEqual(client.post('/anonymous/',{},HTTP_HOST='gareader.space',secure=True).status_code,403)
        self.assertEqual(client.get('/login/',HTTP_HOST='gareader.space',secure=True).status_code,200)
        token=client.cookies[settings.CSRF_COOKIE_NAME].value
        bad=client.post('/anonymous/',{'csrfmiddlewaretoken':token,'action':'new'},HTTP_HOST='gareader.space',secure=True,HTTP_ORIGIN='https://evil.example')
        self.assertEqual(bad.status_code,403)
        response=client.post('/anonymous/',{'csrfmiddlewaretoken':token,'action':'new'},HTTP_HOST='gareader.space',secure=True,HTTP_ORIGIN='https://gareader.space')
        self.assertEqual(response.status_code,302)
        self.assertTrue(response.cookies[settings.SESSION_COOKIE_NAME]['secure'])
        self.assertTrue(response.cookies[settings.ANONYMOUS_COOKIE_NAME]['secure'])
        self.assertEqual(client.get('/',HTTP_HOST='gareader.space',secure=True).status_code,200)
        self.assertEqual(client.get('/admin/',HTTP_HOST='gareader.space',secure=True).status_code,302)
        token=client.cookies[settings.CSRF_COOKIE_NAME].value
        denied=client.post('/api/categories/',json.dumps({'name':'Denied'}),content_type='application/json',HTTP_HOST='gareader.space',secure=True,HTTP_ORIGIN='https://gareader.space',HTTP_X_CSRFTOKEN=token)
        self.assertEqual(denied.status_code,403)
