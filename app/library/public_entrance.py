"""Public HTTPS cookies without breaking the existing local HTTP interface."""
from django.conf import settings
from django.http import HttpResponseBadRequest


class PublicEntranceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(':', 1)[0].lower()
        public = bool(settings.PUBLIC_HOST and host == settings.PUBLIC_HOST)
        # Waitress sets the scheme only for the trusted loopback reverse proxy.
        # Do not trust X-Forwarded-* directly in Django or from LAN clients.
        if public and not request.is_secure():
            return HttpResponseBadRequest('HTTPS is required for this host.')
        response = self.get_response(request)
        if public:
            for cookie in response.cookies.values():
                cookie['secure'] = True
            response.setdefault('Strict-Transport-Security', 'max-age=3600')
        return response
