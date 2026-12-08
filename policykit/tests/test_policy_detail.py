from tests.utils import installed_decision_policy
from django.test import TestCase

from policyengine.models import Policy, ActionRequest
from policyengine.history.models import Proposal
from tests.utils import ALL_ACTIONS_PASS, create_slack_community_and_user


class PolicyDetailTests(TestCase):
    def setUp(self):
        platform, self.user = create_slack_community_and_user()
        self.community = platform.community
        self.client.force_login(self.user, backend="integrations.slack.auth_backends.SlackBackend")

    def test_policy_is_readable_without_creating_authoring_data(self):
        policy = installed_decision_policy(
            community=self.community, kind=Policy.PLATFORM, **ALL_ACTIONS_PASS
        )
        from policyengine.state import StateStore
        StateStore(policy).set("private_report", "confidential case text")
        response = self.client.get(f"/api/app/policies/{policy.pk}")
        self.assertNotIn("store", response.json())
        self.assertNotContains(response, "confidential case text")
        self.assertContains(response, "ctx.approve()")
        self.assertEqual(response.json()["runtime"], "policykit-script-v2")
        self.assertEqual(Proposal.objects.count(), 0)
        self.assertEqual(Policy.objects.count(), 1)

    def test_generated_code_is_returned_as_json_and_not_executed(self):
        code = 'raise RuntimeError("<script>alert(1)</script>")'
        policy = Policy.objects.create(
            community=self.community, kind=Policy.PLATFORM, name="Script policy",
            script_code=code, is_active=False,
        )
        response = self.client.get(f"/api/app/policies/{policy.pk}")
        self.assertEqual(response.json()["script_code"], code)
        self.assertEqual(response["Content-Type"], "application/json")
        policy.refresh_from_db()
        self.assertFalse(policy.initialized)
        self.assertFalse(policy.subscriptions.exists())

    def test_detail_requires_login_and_community_membership(self):
        other_platform, _ = create_slack_community_and_user(team_id="OTHER", username="other")
        policy = installed_decision_policy(
            community=other_platform.community, kind=Policy.PLATFORM, **ALL_ACTIONS_PASS
        )
        self.assertEqual(self.client.get(f"/api/app/policies/{policy.pk}").status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(f"/api/app/policies/{policy.pk}").status_code, 403)

    def test_missing_or_invalid_policy_returns_404(self):
        for value in ("", "not-an-id", "999999"):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(f"/api/app/policies/{value}").status_code, 404)

    def test_retired_authoring_routes_are_unavailable(self):
        for path in (
            "/no-code/main", "/no-code/view",
            "/main/get_autocompletes", "/main/error_check", "/main/policy_action_save",
            "/no-code/generate_code", "/no-code/create", "/collectivevoice/home",
            "/collectivevoice/create_custom_action", "/collectivevoice/create_procedure",
            "/collectivevoice/create_execution", "/collectivevoice/create_overview",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_removal_and_recovery_still_follow_constitution_policy(self):
        installed_decision_policy(community=self.community, kind=Policy.CONSTITUTION, **ALL_ACTIONS_PASS)
        for model in (Policy,):
            with self.subTest(model=model.__name__):
                policy = model.objects.create(community=self.community, kind=Policy.PLATFORM, name="Target", initialized=True, script_code="def setup(ctx): pass")
                for operation, active in (("remove", False), ("recover", True)):
                    response = self.client.post(
                        f"/api/app/policies/{policy.pk}/lifecycle",
                        {"operation": operation}, content_type="application/json",
                    )
                    self.assertEqual(response.status_code, 201)
                    policy.refresh_from_db()
                    self.assertEqual(policy.is_active, active)
        self.assertEqual(ActionRequest.objects.filter(status="approved").count(), 2)
