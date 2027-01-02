"""Django settings for TachyonPulse APM & Async/Thread Profiler."""
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get(
    "TACHYONPULSE_SECRET_KEY",
    "django-insecure-tachyonpulse-dev-only-change-in-production",
)

DEBUG = os.environ.get("TACHYONPULSE_DEBUG", "1") == "1"

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "profiler.apps.ProfilerConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "tachyonpulse.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "tachyonpulse.wsgi.application"
ASGI_APPLICATION = "tachyonpulse.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# TachyonPulse configuration
TACHYON_DATA_DIR = BASE_DIR / "profiles_data"
TACHYON_DATA_DIR.mkdir(parents=True, exist_ok=True)
TACHYON_DEFAULT_BLOCKER_MS = float(os.environ.get("TACHYON_BLOCKER_THRESHOLD_MS", "20.0"))
TACHYON_SIMULATOR_HOST = "127.0.0.1"
TACHYON_SIMULATOR_PORT = int(os.environ.get("TACHYON_SIMULATOR_PORT", "8090"))
TACHYON_HEALTH_TIMEOUT_S = float(os.environ.get("TACHYON_HEALTH_TIMEOUT_S", "2.0"))
TACHYON_LIVE_INTERVAL_S = float(os.environ.get("TACHYON_LIVE_INTERVAL_S", "2.0"))


TACHYON_DATA_DIR = BASE_DIR / "profiles_data"
TACHYON_DATA_DIR.mkdir(parents=True, exist_ok=True)
TACHYON_DEFAULT_BLOCKER_MS = float(os.environ.get("TACHYON_BLOCKER_THRESHOLD_MS", "20.0"))
TACHYON_SIMULATOR_HOST = "127.0.0.1"
TACHYON_SIMULATOR_PORT = int(os.environ.get("TACHYON_SIMULATOR_PORT", "8090"))
TACHYON_HEALTH_TIMEOUT_S = float(os.environ.get("TACHYON_HEALTH_TIMEOUT_S", "2.0"))
TACHYON_LIVE_INTERVAL_S = float(os.environ.get("TA

TACHYON_DATA_DIR = BASE_DIR / "profiles_data"
TACHYON_DATA_DIR.mkdir(parents=True, exist_ok=True)
TACHYON_DEFAULT_BLOCKER_MS = float(os.environ.get("TACHYON_BLOCKER_THRESHOLD_MS", "20.0"))
TACHYON_SIMULATOR_HOST = "127.0.0.1"
TACHYON_SIMULATOR_PORT = int(os.environ.get("TACHYON_SIMULATOR_PORT", "8090"))
TACHYON_HEALTH_TIMEOUT_S = float(os.environ.get("TACHYON_HEALTH_TIMEOUT_S", "2.0"))
TACHYON_LIVE_INTERVAL_S = float(os.environ.get("TA

TACHYON_DATA_DIR = BASE_DIR / "profiles_data"
TACHYON_DATA_DIR.mkdir(parents=True, exist_ok=True)
TACHYON_DEFAULT_BLOCKER_MS = float(os.environ.get("TACHYON_BLOCKER_THRESHOLD_MS", "20.0"))
TACHYON_SIMULATOR_HOST = "127.0.0.1"
TACHYON_SIMULATOR_PORT = int(os.environ.get("TACHYON_SIMULATOR_PORT", "8090"))
TACHYON_HEALTH_TIMEOUT_S = float(os.environ.get("TACHYON_HEALTH_TIMEOUT_S", "2.0"))
TACHYON_LIVE_INTERVAL_S = float(os.environ.get("TA