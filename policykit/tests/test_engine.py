"""Governed requests have explicit authority; runs and ordinary events do not decide them."""
from unittest.mock import patch
from django.test import TestCase
from policyengine import engine, script_runtime
from policyengine.models import Policy, ActionAuthority, ActionRequest, EventDelivery, PolicyRun
from policyengine.history.models import Proposal
from policyengine.runtime_models import default_capabilities
from policyengine.state import StateStore
from policyengine.tasks import fire_due_scheduled_callbacks
from integrations.slack.models import SlackPostMessage
from constitution.models import (
    PolicykitAddConstitutionPolicy,
    PolicykitChangeConstitutionPolicy,
)
from tests.utils import (
    create_slack_community_and_user,
    installed_decision_policy,
    ALL_ACTIONS_PASS,
)
from tests.test_script_runtime import FakePlatformAdapter


class ScriptEngineTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.community = self.slack.community
        self.adapter = FakePlatformAdapter()
        patcher = patch(
            "policyengine.integration_registry.adapter_for", return_value=self.adapter
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, code, authority=False, kind="platform"):
        p = Policy.objects.create(
            community=self.community,
            kind=kind,
            name="Authority" if authority else "Observer",
            script_code=code,
            capabilities=default_capabilities()
            + (["governance.decide"] if authority else []),
        )
        script_runtime.install_script_policy(p, platform=self.adapter)
        if authority:
            ActionAuthority.objects.create(
                community=self.community, action_type=f"{kind}.*", policy=p
            )
        return p

    def action(self):
        a = SlackPostMessage(
            community=self.slack, initiator=self.user, text="Hello", channel="C1"
        )
        a.save(evaluate_action=False)
        return a

    def test_only_selected_authority_can_decide_and_execution_is_once(self):
        authority = self.install(
            'def setup(ctx):\n    ctx.on("message_posted", decide, where={"mode": "requested"})\ndef decide(event, ctx):\n    ctx.request.approve()',
            authority=True,
        )
        observer = self.install(
            'def setup(ctx):\n    ctx.on("message_posted", receive, where={"mode": "requested"})\ndef receive(event, ctx):\n    ctx.store.increment("observed")'
        )
        a = self.action()
        with patch.object(SlackPostMessage, "execute") as execute:
            request = engine.evaluate_action(a)
            engine.evaluate_action(a)
            execute.assert_called_once()
        self.assertEqual(request.status, "approved")
        self.assertEqual(StateStore(observer).get("observed"), 1)
        self.assertFalse(Proposal.objects.exists())
        self.assertFalse(PolicyRun.objects.exists())

    def test_request_waits_without_an_authority(self):
        with patch.object(SlackPostMessage, "execute") as execute:
            request = engine.evaluate_action(self.action())
        self.assertEqual(request.status, "pending")
        self.assertIsNone(request.authority_id)
        self.assertIn("No decision authority", request.error)
        execute.assert_not_called()

    def test_request_can_be_decided_later_in_a_bound_run(self):
        p = self.install(
            """def setup(ctx):
    ctx.on("message_posted", start, where={"mode": "requested"})
def start(event, ctx):
    run = ctx.runs.start("Decision")
    run.schedule(0, finish)
def finish(event, ctx):
    ctx.request.approve()
    ctx.run.state.set("outcome", "approved")
    ctx.run.complete()
""",
            authority=True,
        )
        observer = self.install(
            'def setup(ctx):\n    ctx.on("message_posted", received, where={"mode": "executed"})\ndef received(event, ctx):\n    ctx.store.increment("executed")'
        )
        request = engine.evaluate_action(self.action())
        self.assertEqual(request.status, "pending")
        with patch.object(SlackPostMessage, "execute") as execute:
            self.assertEqual(
                fire_due_scheduled_callbacks(platform=self.adapter),
                {"fired": 1, "failed": 0},
            )
            fire_due_scheduled_callbacks(platform=self.adapter)
            execute.assert_called_once()
        request.refresh_from_db()
        self.assertEqual(request.status, "approved")
        self.assertEqual(p.runs.get().status, "completed")
        self.assertEqual(StateStore(observer).get("executed"), 1)

    def test_rejection_does_not_execute_or_revert_platform_content(self):
        self.install(
            'def setup(ctx):\n    ctx.on("message_posted", decide, where={"mode": "requested"})\ndef decide(event, ctx):\n    ctx.request.reject()',
            authority=True,
        )
        with patch.object(SlackPostMessage, "execute") as execute, patch.object(
            SlackPostMessage, "_revert"
        ) as revert:
            self.assertEqual(engine.evaluate_action(self.action()).status, "rejected")
        execute.assert_not_called()
        revert.assert_not_called()

    def test_governed_policy_edits_publish_revisions(self):
        installed_decision_policy(
            community=self.community, kind="constitution", **ALL_ACTIONS_PASS
        )
        for cls, name in [
            (PolicykitAddConstitutionPolicy, "New"),
            (PolicykitChangeConstitutionPolicy, "Changed"),
        ]:
            action = cls(
                community=self.user.constitution_community,
                initiator=self.user,
                name=name,
                script_code='def setup(ctx):\n    ctx.on("*", observe)\ndef observe(event, ctx):\n    pass',
            )
            if cls is PolicykitChangeConstitutionPolicy:
                action.policy = Policy.objects.get(name="New")
            action.save(evaluate_action=False)
            action.save(evaluate_action=True)
            p = Policy.objects.get(name=name)
            self.assertTrue(p.initialized)
        self.assertEqual(p.revisions.count(), 2)
        self.assertEqual(
            p.subscriptions.filter(run__isnull=True, active=True).count(), 1
        )

    def test_private_names_and_imports_are_restricted(self):
        for code in [
            "from datetime import __builtins__",
            "import datetime as _private",
            "from datetime import *",
        ]:
            with self.subTest(code=code), self.assertRaises(SyntaxError):
                script_runtime.execute_policy_script(
                    code + "\ndef setup(ctx): pass", "setup", None
                )

    def test_constitution_handler_can_inspect_request_fields(self):
        from constitution.models import PolicykitAddRole

        p = self.install(
            'def setup(ctx):\n    ctx.on("*", decide, where={"mode": "requested"})\ndef decide(event, ctx):\n    ctx.store.set("requested_name", event.data["name"])\n    ctx.request.reject()',
            authority=True,
            kind="constitution",
        )
        action = PolicykitAddRole(
            community=self.user.constitution_community,
            initiator=self.user,
            name="Reviewers",
        )
        action.save(evaluate_action=False)
        request = engine.evaluate_action(action)
        self.assertEqual(request.status, "rejected")
        self.assertEqual(StateStore(p).get("requested_name"), "Reviewers")
