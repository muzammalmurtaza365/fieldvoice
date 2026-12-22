"""Settings come from the environment. A missing required value stops startup."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise ImproperlyConfigured(f"{name} must be set")
    return value


BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
SECRET_KEY = required("DJANGO_SECRET_KEY")
DATABASE_PASSWORD = required("POSTGRES_PASSWORD")
# Personal fields. Keys are listed newest first, so old ones can still decrypt after rotation.
FIELD_ENCRYPTION_KEYS = required("FIELD_ENCRYPTION_KEYS").split(",")
BLIND_INDEX_KEY = required("BLIND_INDEX_KEY")
DEV_ENCRYPTION_KEY = "ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzJieXRlcyE="
if not DEBUG and (
    "dev-only" in SECRET_KEY + DATABASE_PASSWORD + BLIND_INDEX_KEY
    or DEV_ENCRYPTION_KEY in FIELD_ENCRYPTION_KEYS
):
    raise ImproperlyConfigured("Development secrets cannot be used when DJANGO_DEBUG is off")

# The release this process runs. Blue/green checks it before switching traffic.
APP_VERSION = required("APP_VERSION")
ALLOWED_HOSTS = [host for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",") if host]
# Names this API is reached by inside the stack, such as "api-blue" for the agent. Set per slot
# by deploy/compose.slot.yaml, so the operator's DJANGO_ALLOWED_HOSTS stays public names only.
ALLOWED_HOSTS += [host for host in os.environ.get("INTERNAL_HOSTS", "").split(",") if host]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "drf_spectacular",
    "apps.accounts",
    "apps.common",
    "apps.warehouse",
    "apps.studies",
    "apps.participants",
    "apps.interviews",
    "apps.analysis",
    "apps.lifecycle",
    "apps.payouts",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django_zero_downtime_migrations.backends.postgres",
        "NAME": required("POSTGRES_DB"),
        "USER": required("POSTGRES_USER"),
        "PASSWORD": DATABASE_PASSWORD,
        "HOST": required("POSTGRES_HOST"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": 3,
            # One stuck query or forgotten transaction must not hold locks for long.
            "options": "-c statement_timeout=30s -c idle_in_transaction_session_timeout=60s",
        },
    }
}
# A migration waits at most this long for a lock, then gives up and is retried by the deploy.
# Queries queue behind a waiting ALTER TABLE, so a long wait would be an outage.
ZERO_DOWNTIME_MIGRATIONS_LOCK_TIMEOUT = "1s"
ZERO_DOWNTIME_MIGRATIONS_STATEMENT_TIMEOUT = "2s"
ZERO_DOWNTIME_MIGRATIONS_FLEXIBLE_STATEMENT_TIMEOUT = True
ZERO_DOWNTIME_MIGRATIONS_RAISE_FOR_UNSAFE = True
# Lets a migration that stopped halfway be run again. Tests turn it off, as its docs advise.
ZERO_DOWNTIME_MIGRATIONS_IDEMPOTENT_SQL = (
    os.environ.get("MIGRATIONS_IDEMPOTENT", "true").lower() == "true"
)

REDIS_URL = required("REDIS_URL")

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_TZ = True

# Endpoints are private unless a view says otherwise.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "FieldVoice API",
    "VERSION": "1",
    "SERVE_INCLUDE_SCHEMA": False,
    # Separate request and response types, so clients never send read-only fields.
    "COMPONENT_SPLIT_REQUEST": True,
}

# Where participant links point.
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://localhost:5174").rstrip("/")
# Browsers send their Origin with every change; Django accepts only the site's own.
CSRF_TRUSTED_ORIGINS = [PUBLIC_URL]

# "claude", or "fake": predictable answers for tests and local work, with no cost.
AI_PROVIDER = os.environ.get("AI_PROVIDER", "fake")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
if AI_PROVIDER not in {"claude", "fake"}:
    raise ImproperlyConfigured("AI_PROVIDER must be claude or fake")
if AI_PROVIDER == "claude" and not ANTHROPIC_API_KEY:
    raise ImproperlyConfigured("ANTHROPIC_API_KEY must be set when AI_PROVIDER is claude")
# The switch that stops every interview at once.
INTERVIEWS_ENABLED = os.environ.get("INTERVIEWS_ENABLED", "true").lower() == "true"
INTERVIEW_MAX_AI_CALLS = int(os.environ.get("INTERVIEW_MAX_AI_CALLS", "80"))

# Rate limits are counted here, shared by every process.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
}

# "bigquery", "fake" (tests and local work), or empty to turn exports off.
WAREHOUSE_BACKEND = os.environ.get("WAREHOUSE_BACKEND", "")
BIGQUERY_PROJECT = os.environ.get("BIGQUERY_PROJECT", "")
BIGQUERY_DATASET = os.environ.get("BIGQUERY_DATASET", "fieldvoice")
BIGQUERY_LOCATION = os.environ.get("BIGQUERY_LOCATION", "")

# Recordings and other files. "local" writes under RECORDINGS_DIR; production mounts a bucket.
RECORDINGS_DIR = Path(os.environ.get("RECORDINGS_DIR", "/tmp/fieldvoice-recordings"))  # noqa: S108
# The record of deletions, kept outside the database and replayed after a restore.
DELETION_LOG = Path(os.environ.get("DELETION_LOG", "/tmp/fieldvoice-deletions.jsonl"))  # noqa: S108


def choice(name: str, default: str, allowed: set[str]) -> str:
    value = os.environ.get(name, default)
    if value not in allowed:
        raise ImproperlyConfigured(f"{name} must be one of {', '.join(sorted(allowed))}")
    return value


# Phone calls. "fake" places no call: it hands the call to the local agent with a scripted voice.
TELEPHONY_PROVIDER = choice("TELEPHONY_PROVIDER", "fake", {"fake"})
CALLS_ENABLED = os.environ.get("CALLS_ENABLED", "true").lower() == "true"
# With a real provider, calls go only to these numbers until launch (PLAN.md phase 4 gate).
CALL_ALLOWED_NUMBERS = {n for n in os.environ.get("CALL_ALLOWED_NUMBERS", "").split(",") if n}
AGENT_TOKEN_MAX_AGE = 2 * 3600

# Payouts. "fake" moves no money.
PAYOUT_PROVIDER = choice("PAYOUT_PROVIDER", "fake", {"fake"})
PAYOUTS_ENABLED = os.environ.get("PAYOUTS_ENABLED", "true").lower() == "true"
PAYOUT_WEBHOOK_SECRET = os.environ.get("PAYOUT_WEBHOOK_SECRET", "")
if PAYOUT_PROVIDER != "fake" and len(PAYOUT_WEBHOOK_SECRET) < 32:
    raise ImproperlyConfigured("PAYOUT_WEBHOOK_SECRET must be at least 32 characters")
# Limits, in minor units. A payout over a limit is held, not dropped.
PAYOUT_LIMIT_PARTICIPANT_DAY = int(os.environ.get("PAYOUT_LIMIT_PARTICIPANT_DAY", "5000"))
PAYOUT_LIMIT_ORGANIZATION_DAY = int(os.environ.get("PAYOUT_LIMIT_ORGANIZATION_DAY", "500000"))
# An interview shorter than this many participant turns is not paid.
PAYOUT_MIN_PARTICIPANT_TURNS = int(os.environ.get("PAYOUT_MIN_PARTICIPANT_TURNS", "3"))

CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_IGNORE_RESULT = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# A task is redelivered if its worker dies, so every task must be safe to run twice.
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 270
CELERY_TASK_TIME_LIMIT = 300
# Must stay longer than the time limit, or Redis hands a running task to a second worker.
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 3600}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"line": {"format": "{asctime} {levelname} {name} {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "line"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
