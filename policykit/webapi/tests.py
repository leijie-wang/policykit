import json
from unittest.mock import patch

from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from integrations.slack.models import SlackCommunity, SlackUser
from policyengine.models import CommunityRole, Policy, PolicyRun
from policyengine.history.models import Proposal
from policyengine.state import StateStore
from webapi.demo import TEAM_ID, USERNAME


@override_settings(POLICYKIT_LOCAL_DEMO=True)
class WebApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_local_demo", verbosity=0)
        cls.platform = SlackCommunity.objects.get(team_id=TEAM_ID)
        cls.community = cls.platform.community
        cls.user = SlackUser.objects.get(username=USERNAME)

    def setUp(self):
        self.client.force_login(self.user, backend="integrations.slack.auth_backends.SlackBackend")

    def test_seed_is_idempotent(self):
        ids = list(Policy.objects.values_list("pk", flat=True))
        call_command("seed_local_demo", verbosity=0)
        self.assertEqual(Policy.objects.count(), 3)
        self.assertEqual(Proposal.objects.count(), 0)
        self.assertEqual(PolicyRun.objects.count(), 1)
        self.assertEqual(list(Policy.objects.values_list("pk", flat=True)), ids)

    def test_demo_login_requires_csrf_and_is_opt_in(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post("/api/app/session/demo").status_code, 403)
        client.get("/api/app/session")
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post("/api/app/session/demo", HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertTrue(client.get("/api/app/session").json()["authenticated"])
        with override_settings(POLICYKIT_LOCAL_DEMO=False):
            self.assertEqual(self.client.post("/api/app/session/demo").status_code, 403)

    def test_policy_replay_records_decision_and_state(self):
        policy = Policy.objects.get(name="Message review")
        for message, decision in (("spam offer", "failed"), ("Hello everyone", "passed")):
            result = self.client.post("/api/app/demo/events", {"policy_id": policy.pk, "text": message}, content_type="application/json")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["status"], "completed")
            run = PolicyRun.objects.get(pk=result.json()["run_id"])
            self.assertEqual(StateStore(policy, run).get("outcome"), "rejected" if decision == "failed" else "approved")
            self.assertEqual(StateStore(policy, run).get("message"), message)
            self.assertNotIn("last_message", result.json()["store"])

    def test_policy_replay_uses_local_adapter(self):
        policy = Policy.objects.get(name="Report acknowledgements")
        with patch("policyengine.script_runtime.SlackPlatformAdapter.post_message", side_effect=AssertionError("Live platform called")):
            result = self.client.post("/api/app/demo/events", {"policy_id": policy.pk, "text": "report: test"}, content_type="application/json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["messages"][0]["text"], "Report received. Thank you.")

    def test_roles_use_governed_actions(self):
        response = self.client.post("/api/app/roles", {"operation": "add", "name": "Reviewers", "permissions": []}, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        role = CommunityRole.objects.get(community=self.community, role_name="Reviewers")
        response = self.client.put("/api/members", {"action": "Add", "role": role.pk, "members": [self.user.pk]}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(role.user_set.filter(pk=self.user.pk).exists())

    def test_integration_catalog_exposes_no_saved_credentials(self):
        result = self.client.get("/api/app/integrations")
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["local_demo"])
        self.assertTrue(result.json()["integrations"])
        for item in result.json()["integrations"]:
            self.assertNotIn("config", item)

    def test_connection_choices_do_not_include_provider_tokens(self):
        session = self.client.session
        session["reddit_connection_choices"] = [["test-community", "test-community"]]
        session["reddit_access_token"] = "private-provider-token"
        session.save()
        result = self.client.get("/api/app/connection/reddit")
        self.assertEqual(result.json(), {"choices": [["test-community", "test-community"]]})
        self.assertNotContains(result, "private-provider-token")

    def test_demo_has_no_live_platform_action_route(self):
        result = self.client.post("/api/app/actions/slack/slackpostmessage", {"text": "test", "channel": "C_GENERAL"}, content_type="application/json")
        self.assertEqual(result.status_code, 400)

    def test_bot_script_draft_is_saved_without_running_or_activating_it(self):
        payload = {"name": "Draft review", "description": "Review new posts", "kind": "constitution",
                   "script_code": "def setup(ctx):\n    raise RuntimeError('must not run while saving')\n"}
        with patch("policyengine.script_runtime.install_script_policy") as install:
            response = self.client.post("/api/app/policies", payload, content_type="application/json")
            install.assert_not_called()
        self.assertEqual(response.status_code, 201)
        draft = Policy.objects.get(pk=response.json()["id"])
        self.assertFalse(draft.is_active)
        self.assertFalse(draft.initialized)
        self.assertFalse(draft.subscriptions.exists())
        self.assertFalse(draft.store_entries.exists())
        dashboard = self.client.get("/api/dashboard").json()
        self.assertTrue(any(item["id"] == draft.pk and item["is_draft"] for item in dashboard["constitution_policies"]))
        payload["name"] = "Updated draft"
        self.assertEqual(self.client.put(f"/api/app/policies/{draft.pk}", payload, content_type="application/json").status_code, 200)
        draft.refresh_from_db()
        self.assertEqual(draft.name, "Updated draft")
        response = self.client.post(f"/api/app/policies/{draft.pk}/lifecycle", {"operation": "recover"}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        draft.refresh_from_db()
        self.assertFalse(draft.is_active)

    def test_draft_validation_and_editing_cannot_bypass_scope_or_activation(self):
        payload = {"name": "Draft", "script_code": "def setup(ctx): pass"}
        count = Policy.objects.count()
        for invalid in ({**payload, "script_code": "def broken:"}, {**payload, "script_code": "pass"},
                        {**payload, "name": " "}, {**payload, "is_active": True}, {**payload, "kind": "unknown"}):
            self.assertEqual(self.client.post("/api/app/policies", invalid, content_type="application/json").status_code, 400)
        self.assertEqual(Policy.objects.count(), count)
        active = Policy.objects.first()
        self.assertEqual(self.client.put(f"/api/app/policies/{active.pk}", payload, content_type="application/json").status_code, 400)
        other = SlackCommunity.objects.create(team_id="FOREIGN-DRAFT", community_name="Other")
        foreign = Policy.objects.create(community=other.community, name="Private", kind="platform", is_active=False)
        self.assertEqual(self.client.put(f"/api/app/policies/{foreign.pk}", payload, content_type="application/json").status_code, 404)
        member = SlackUser.objects.get(username="demo-alex")
        self.client.force_login(member, backend="integrations.slack.auth_backends.SlackBackend")
        self.assertEqual(self.client.post("/api/app/policies", payload, content_type="application/json").status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post("/api/app/policies", payload, content_type="application/json").status_code, 403)

    def test_sample_activity_is_opt_in_read_only_and_marked(self):
        from django_db_logger.models import EvaluationLog
        from policyengine.models import GovernableAction
        counts = lambda: (PolicyRun.objects.count(), EvaluationLog.objects.count(), GovernableAction.objects.count())
        before = counts()
        for enabled in (False, True, False):
            with override_settings(POLICYKIT_PREVIEW_ACTIVITY=enabled):
                dashboard = self.client.get("/api/dashboard").json()
                self.assertNotIn("pending_proposals", dashboard)
                self.assertNotIn("completed_proposals", dashboard)
                runs = dashboard["runs"]
                logs = self.client.get("/api/logs").json()["logs"]
                self.assertEqual(sum(bool(item.get("is_preview")) for item in runs), 4 if enabled else 0)
                self.assertEqual(sum(bool(item.get("is_preview")) for item in logs), 4 if enabled else 0)
                self.assertEqual(counts(), before)
