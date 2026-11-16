"""Slack login testing through an HTTPS tunnel, using an isolated local database."""
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .local_settings import *  # noqa: F403

POLICYKIT_LOCAL_DEMO = False
# Explicitly opt in for visual review; sample records never enter the database.
POLICYKIT_PREVIEW_ACTIVITY = os.environ.get("POLICYKIT_PREVIEW_ACTIVITY", "0") == "1"
DEBUG = False
POLICYKIT_PUBLIC_URL = os.environ.get("POLICYKIT_PUBLIC_URL", "").rstrip("/")
public = urlsplit(POLICYKIT_PUBLIC_URL)
if public.scheme != "https" or not public.hostname:
    raise ImproperlyConfigured("Slack local mode requires an HTTPS POLICYKIT_PUBLIC_URL")

POLICYKIT_FRONTEND_URL = POLICYKIT_PUBLIC_URL
SERVER_URL = POLICYKIT_PUBLIC_URL
LOGIN_URL = POLICYKIT_PUBLIC_URL + "/login"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver", public.hostname]
# Django 3.2 uses hostnames (without schemes) for trusted CSRF origins.
CSRF_TRUSTED_ORIGINS = [public.netloc]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_NAME = "policykit_slack_session"
CSRF_COOKIE_NAME = "csrftoken"

METAGOV_SETTINGS["SLACK"] = {
    key: os.environ.get("SLACK_" + key)
    for key in ("CLIENT_ID", "CLIENT_SECRET", "SIGNING_SECRET", "APP_ID")
}
if not all(METAGOV_SETTINGS["SLACK"].values()):
    raise ImproperlyConfigured("Slack local mode requires all four SLACK_* app settings")

# The legacy OAuth dependency logs token responses at INFO; its callback also
# uses token-bearing query strings. Keep them out of local request logs.
LOGGING["loggers"]["metagov.plugins.slack.handlers"] = {"level": "WARNING"}
LOGGING["loggers"]["django.server"] = {"level": "WARNING"}
