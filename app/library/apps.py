from django.apps import AppConfig

class LibraryConfig(AppConfig):
    name = 'library'
    def ready(self):
        from . import category_audit
        from .replica import django_setup
        django_setup()
