"""Return useful OAuth failures without exposing provider payloads or tokens."""
import logging

from django.shortcuts import redirect


logger = logging.getLogger(__name__)
PUBLIC_ERRORS = {
    "slack_plugin_not_installed",
    "slack_installer_is_not_admin",
    "slack_wrong_community",
    "slack_already_installed",
    "access_denied",
    "user_cancelled_authorize",
    "bad_redirect_uri",
    "invalid_redirect_uri",
    "invalid_scope",
    "invalid_client_id",
    "bad_client_secret",
}


def oauth_error_redirect(error):
    code = error if error in PUBLIC_ERRORS else "login_failed"
    logger.warning("Platform authorization failed: %s", code)
    return redirect(f"/login?error={code}")
