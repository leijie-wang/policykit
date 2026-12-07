"""Opt-in local environment with its own database and no platform credentials."""
import os
from urllib.parse import urlsplit

DDTRACE = False
os.environ["DDTRACE"] = "False"
os.environ["SENTRY_SERVER_DSN"] = ""
os.environ["DJANGO_DEBUG_TOOLBAR"] = "False"
os.environ["DJANGO_SILK"] = "False"
os.environ["FORCE_SLACK_LOGIN"] = ""
from .settings import *  # noqa: F403,E402

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver", "backend"]
POLICYKIT_LOCAL_DEMO = True
SECRET_KEY = os.environ.get("POLICYKIT_LOCAL_SECRET", "local-development-only")
DATABASES = {"default": {**env.db_url_config(os.environ.get(
    "POLICYKIT_LOCAL_DATABASE_URL", "postgres://localhost:55440/policykit_local"
)), "ATOMIC_REQUESTS": True, "TEST": {"CHARSET": "UTF8", "TEMPLATE": "template0"}}}
CELERY_BROKER_URL = os.environ.get("POLICYKIT_LOCAL_BROKER_URL", "redis://127.0.0.1:56379/0")
POLICYKIT_FRONTEND_URL = os.environ.get("POLICYKIT_FRONTEND_URL", "http://localhost:5173")
SERVER_URL = POLICYKIT_FRONTEND_URL
LOGIN_URL = POLICYKIT_FRONTEND_URL + "/login"
frontend_origin = urlsplit(POLICYKIT_FRONTEND_URL)
frontend_port = frontend_origin.port or (443 if frontend_origin.scheme == "https" else 80)
# Django 3.2 expects hostnames and ports, without URL schemes.
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys([
    frontend_origin.netloc, f"localhost:{frontend_port}", f"127.0.0.1:{frontend_port}",
]))
METAGOV_SETTINGS = {name: {key: None for key in config} for name, config in METAGOV_SETTINGS.items()}
REDDIT_CLIENT_ID = None
REDDIT_CLIENT_SECRET = None
FORCE_SLACK_LOGIN = None
DEBUG_TOOLBAR = False
DJANGO_SILK = False
MIDDLEWARE = [m for m in MIDDLEWARE if not m.startswith(("django_datadog_logger", "debug_toolbar", "silk"))]
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"},
                 "db_log": {"class": "django_db_logger.db_log_handler.DatabaseLogHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"db": {"handlers": ["db_log"], "level": "INFO"}},
}
# The SPA owns product assets. Django retains admin and standalone error pages.
STATICFILES_DIRS = []
# Hand-testing a workflow means watching it finish, so poll scheduled callbacks
# every few seconds instead of every minute. Production keeps the 60s default.
CALLBACK_POLL_FREQUENCY = float(os.environ.get("POLICYKIT_CALLBACK_POLL_SECONDS", 5))
CELERY_BEAT_SCHEDULE = {
    **CELERY_BEAT_SCHEDULE,
    "scheduled-callbacks-beat": {
        **CELERY_BEAT_SCHEDULE["scheduled-callbacks-beat"],
        "schedule": CALLBACK_POLL_FREQUENCY,
    },
}

# Local-only serving also works for the Slack profile, where DEBUG is False.
# Production must serve STATIC_ROOT through its web server instead.
POLICYKIT_SERVE_STATIC = True
