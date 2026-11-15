import json
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from integrations.slack.models import SlackCommunity, SlackUser
from policyengine.models import CommunityRole, GeneratedPolicy, Proposal
from webapi.demo import TEAM_ID, USERNAME
from webapi.models import AgentRun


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
        ids = list(GeneratedPolicy.objects.values_list("pk", flat=True))
        call_command("seed_local_demo", verbosity=0)
        self.assertEqual(GeneratedPolicy.objects.count(), 2)
        self.assertEqual(Proposal.objects.count(), 2)
        self.assertEqual(list(GeneratedPolicy.objects.values_list("pk", flat=True)), ids)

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
        policy = GeneratedPolicy.objects.get(name="Message review")
        for message, decision in (("spam offer", "failed"), ("Hello everyone", "passed")):
            result = self.client.post("/api/app/demo/events", {"policy_id": policy.pk, "text": message}, content_type="application/json")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["status"], decision)
            self.assertEqual(result.json()["store"]["last_message"], message)

    def test_policy_replay_uses_local_adapter(self):
        policy = GeneratedPolicy.objects.get(name="Report acknowledgements")
        with patch("policyengine.script_runtime.SlackPlatformAdapter.post_message", side_effect=AssertionError("Live platform called")):
            result = self.client.post("/api/app/demo/events", {"policy_id": policy.pk, "text": "report: test"}, content_type="application/json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["messages"][0]["text"], "Report received. Thank you.")

    def test_run_cannot_accept_browser_credentials_or_empty_scenarios(self):
        with patch("webapi.views.call_agent") as agent:
            for payload in ({"policy_text": "test", "aws_secret_access_key": "not-a-real-secret"},
                            {"policy_text": "test", "script": "pass", "scenarios": []}):
                self.assertEqual(self.client.post("/api/app/agent/runs", payload, content_type="application/json").status_code, 400)
            agent.assert_not_called()

    def test_agent_results_are_saved_and_scoped_to_the_community(self):
        upstream = str(uuid4())
        payload = {"policy_text": "Example", "script": "def setup(ctx): pass", "scenarios": [
            {"name": "Example scenario", "assertions": [{"type": "store_equals", "expected": {"key": "missing", "value": None}}]}]}
        with patch("webapi.views.call_agent", return_value={"id": upstream, "status": "queued"}):
            response = self.client.post("/api/app/agent/runs", payload, content_type="application/json")
        self.assertEqual(response.status_code, 202)
        run_id = response.json()["id"]
        result = {"status": "completed", "stages": {"report": {"status": "completed", "output": {"all_passed": True}}}}
        with patch("webapi.views.call_agent", return_value=result):
            self.assertEqual(self.client.get(f"/api/app/agent/runs/{run_id}").json()["status"], "completed")
        with patch("webapi.views.call_agent") as agent:
            self.assertEqual(self.client.get(f"/api/app/agent/runs/{run_id}").json()["result"], result)
            agent.assert_not_called()
        other = SlackCommunity.objects.create(team_id="OTHER", community_name="Other")
        foreign = AgentRun.objects.create(community=other.community, mode="supplied", policy_text="Private")
        self.assertEqual(self.client.get(f"/api/app/agent/runs/{foreign.pk}").status_code, 404)
        self.assertEqual(len(self.client.get("/api/app/agent/runs").json()), 1)

    def test_members_cannot_submit_agent_runs(self):
        member = SlackUser.objects.get(username="demo-alex")
        self.client.force_login(member, backend="integrations.slack.auth_backends.SlackBackend")
        self.assertEqual(self.client.post("/api/app/agent/runs", {}, content_type="application/json").status_code, 403)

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
