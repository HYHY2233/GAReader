from django.http import JsonResponse
from django.db import OperationalError
from .build_info import build_id

SITE_CSP = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self' blob:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"

class BoundaryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.build = build_id()
    def __call__(self, request):
        request.get_host()
        response = self.get_response(request)
        response.setdefault('Content-Security-Policy', SITE_CSP)
        response.setdefault('Referrer-Policy', 'same-origin')
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'private, no-store'
        response['X-Paper-Library'] = 'v5'
        response['X-Paper-Library-Build'] = self.build
        return response
    def process_exception(self, request, exception):
        if isinstance(exception, OperationalError) and 'locked' in str(exception).lower():
            return JsonResponse({'error': '数据库暂忙，未保存。请稍后重试。'}, status=503)
