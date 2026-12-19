import os

from django.core.wsgi import get_wsgi_application
from django.urls import get_resolver

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# Django loads views on the first request. Load them now, so that after a deploy the first
# users do not wait for it.
_ = get_resolver().url_patterns
