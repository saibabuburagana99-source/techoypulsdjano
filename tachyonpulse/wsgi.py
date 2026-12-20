"""WSGI config for TachyonPulse."""
import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyonpulse.settings")
application = get_wsgi_application()
