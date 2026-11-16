from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from policyengine.models import Community


class SlackLoginTests(TestCase):
    def test_oauth_login_without_installation_keeps_actionable_error(self):
        authorize = self.client.get("/authorize_platform/", {"platform": "slack", "type": "user"})
        state = parse_qs(urlsplit(authorize["Location"]).query)["state"][0]
        exchange = Mock(ok=True)
        exchange.json.return_value = {
            "ok": True, "team": {"id": "T_UNCONNECTED"},
            "authed_user": {"id": "U_TEST", "token_type": "user", "access_token": "test-only-token"},
        }
        with patch("metagov.plugins.slack.handlers.requests.post", return_value=exchange):
            callback = self.client.get("/auth/slack/callback", {"state": state, "code": "test-only-code"})
        target = urlsplit(callback["Location"])
        self.assertEqual(parse_qs(target.query)["error"], ["slack_plugin_not_installed"])
        login = self.client.get(target.path.rstrip("/") + "/", parse_qs(target.query))
        self.assertEqual(login["Location"], "/login?error=slack_plugin_not_installed")
        self.assertEqual(Community.objects.count(), 0)

    def test_provider_errors_skip_authentication_and_do_not_echo_payloads(self):
        with patch("policyengine.views.authenticate") as authenticate:
            result = self.client.get("/authenticate_user/", {
                "error": "access_denied", "error_description": "private-provider-payload",
                "user_token": "test-only-token",
            })
        authenticate.assert_not_called()
        self.assertEqual(result["Location"], "/login?error=access_denied")

    def test_failed_install_does_not_create_a_policykit_community(self):
        with patch("integrations.slack.views.metagov.get_community") as get_community:
            result = self.client.get("/slack/install", {
                "error": "slack_installer_is_not_admin", "community": "unused-community",
            })
        get_community.assert_not_called()
        self.assertEqual(result["Location"], "/login?error=slack_installer_is_not_admin")
        self.assertEqual(Community.objects.count(), 0)

    def test_unknown_error_returns_generic_message(self):
        result = self.client.get("/authenticate_user/", {"error": "unknown-private-value"})
        self.assertEqual(result["Location"], "/login?error=login_failed")
