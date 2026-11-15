from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils.html import escape

from policyengine.models import GeneratedPolicy, Policy, Proposal
from tests.utils import ALL_ACTIONS_PASS, create_slack_community_and_user


@override_settings(DJANGO_VITE={"default": {"dev_mode": True}})
class PolicyDetailTests(TestCase):
    def setUp(self):
        # Vite caches its settings during Django startup. Reload them under the
        # override so these view tests do not require a built frontend bundle.
        vite_loader = patch("django_vite.core.asset_loader.DjangoViteAssetLoader._instance", None)
        vite_loader.start()
        self.addCleanup(vite_loader.stop)
        platform, self.user = create_slack_community_and_user()
        self.community = platform.community
        self.client.force_login(self.user, backend="integrations.slack.auth_backends.SlackBackend")

    def test_legacy_policy_is_readable_without_creating_authoring_data(self):
        policy = Policy.objects.create(
            community=self.community, kind=Policy.PLATFORM, **ALL_ACTIONS_PASS
        )
        response = self.client.get("/main/policy/", {"policy": policy.pk})
        self.assertContains(response, "return PASSED")
        self.assertContains(response, "Propose removal")
        self.assertEqual(Proposal.objects.count(), 0)
        self.assertEqual(Policy.objects.count(), 1)

    def test_generated_code_is_escaped_and_not_executed(self):
        code = 'raise RuntimeError("<script>alert(1)</script>")'
        policy = GeneratedPolicy.objects.create(
            community=self.community, kind=Policy.TRIGGER, name="Script policy",
            script_code=code, is_active=False,
        )
        # Old dashboard bookmarks also lead to the read-only page.
        response = self.client.get("/main/editor/", {"policy": policy.pk})
        self.assertContains(response, escape(code))
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "Propose recovery")
        policy.refresh_from_db()
        self.assertFalse(policy.initialized)
        self.assertEqual(policy.handler_registry, {})

    def test_detail_requires_login_and_community_membership(self):
        other_platform, _ = create_slack_community_and_user(team_id="OTHER", username="other")
        policy = Policy.objects.create(
            community=other_platform.community, kind=Policy.PLATFORM, **ALL_ACTIONS_PASS
        )
        self.assertEqual(self.client.get("/main/policy/", {"policy": policy.pk}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get("/main/policy/", {"policy": policy.pk}).status_code, 302)

    def test_missing_or_invalid_policy_returns_404(self):
        for value in ("", "not-an-id", "999999"):
            with self.subTest(value=value):
                self.assertEqual(self.client.get("/main/policy/", {"policy": value}).status_code, 404)

    def test_retired_authoring_routes_are_unavailable(self):
        for path in (
            "/main/policynew", "/no-code/main", "/no-code/view",
            "/no-code/generate_code", "/no-code/create", "/collectivevoice/home",
            "/collectivevoice/create_custom_action", "/collectivevoice/create_procedure",
            "/collectivevoice/create_execution", "/collectivevoice/create_overview",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_removal_and_recovery_still_follow_constitution_policy(self):
        Policy.objects.create(community=self.community, kind=Policy.CONSTITUTION, **ALL_ACTIONS_PASS)
        for model in (Policy, GeneratedPolicy):
            with self.subTest(model=model.__name__):
                policy = model.objects.create(community=self.community, kind=Policy.PLATFORM, name="Target")
                for operation, active in (("remove", False), ("recover", True)):
                    response = self.client.post(
                        f"/main/policyengine/policy_action_{operation}",
                        {"policy": policy.pk}, content_type="application/json",
                    )
                    self.assertEqual(response.status_code, 200)
                    policy.refresh_from_db()
                    self.assertEqual(policy.is_active, active)
        self.assertEqual(Proposal.objects.filter(status=Proposal.PASSED).count(), 4)
