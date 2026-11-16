"""The single policy engine: registration, delivery, decisions, and deferred work."""
from unittest.mock import Mock, patch

from django.test import TestCase

from constitution.models import (
    PolicykitAddConstitutionPolicy,
    PolicykitChangeConstitutionPolicy,
    PolicykitRecoverPlatformPolicy,
)
from integrations.slack.models import SlackPostMessage
from policyengine import engine, script_runtime
from policyengine.models import (
    Policy,
    Proposal,
    ScheduledCallback,
    PolicyStoreEntry,
    WebhookTriggerAction,
    ActionType,
)
from policyengine.tasks import fire_due_scheduled_callbacks
from tests.utils import ALL_ACTIONS_PASS, create_slack_community_and_user
from tests.test_script_runtime import FakePlatformAdapter


class ScriptEngineTests(TestCase):
    def setUp(self):
        self.platform, self.user = create_slack_community_and_user()
        self.community = self.platform.community
        self.adapter = FakePlatformAdapter()
        self.adapter_patch = patch(
            "policyengine.script_runtime._slack_adapter_class",
            return_value=lambda community: self.adapter,
        )
        self.adapter_patch.start()
        self.addCleanup(self.adapter_patch.stop)

    def install(self, body, name="Policy", event="message_posted", kind="platform"):
        code = (
            f"def setup(ctx):\n    ctx.on({event!r}, handle)\n\ndef handle(event, ctx):\n"
            + "".join("    " + line + "\n" for line in body.splitlines())
        )
        policy = Policy.objects.create(
            name=name, community=self.community, kind=kind, script_code=code
        )
        script_runtime.install_script_policy(policy, platform=self.adapter)
        return policy

    def message(self):
        action = SlackPostMessage(
            community=self.platform, initiator=self.user, text="Hello", channel="C1"
        )
        action.save(evaluate_action=False)
        action.execute = Mock()
        action._revert = Mock()
        return action

    def test_all_subscribed_scripts_run_and_unrelated_scripts_do_not_claim_events(self):
        one = self.install('ctx.store["received"] = True\nctx.approve()', name="One")
        two = self.install('ctx.store.set("received", True)\nctx.approve()', name="Two")
        unrelated = self.install("ctx.reject()", event="member_joined_channel")
        action = self.message()
        engine.evaluate_action(action)
        self.assertEqual(
            set(Proposal.objects.values_list("policy_id", flat=True)), {one.pk, two.pk}
        )
        self.assertEqual(PolicyStoreEntry.objects.filter(key="received").count(), 2)
        self.assertFalse(unrelated.store_entries.exists())

    def test_delivery_is_once_while_the_decision_remains_pending(self):
        policy = self.install(
            'ctx.store["count"] = ctx.store.get("count", 0) + 1\nctx.schedule(0, finish)'
        )
        policy.script_code += "\ndef finish(ctx):\n    ctx.approve()\n"
        policy.save()
        proposal = engine.evaluate_action(self.message())
        engine.evaluate_proposal(proposal)
        self.assertEqual(proposal.status, Proposal.PROPOSED)
        self.assertEqual(policy.store_entries.get(key="count").value, 1)
        callback = ScheduledCallback.objects.get(policy=policy)
        self.assertEqual(callback.proposal_id, proposal.pk)
        with patch.object(SlackPostMessage, "execute") as execute:
            self.assertEqual(
                fire_due_scheduled_callbacks(platform=self.adapter),
                {"fired": 1, "failed": 0},
            )
            self.assertEqual(
                fire_due_scheduled_callbacks(platform=self.adapter),
                {"fired": 0, "failed": 0},
            )
            execute.assert_called_once()
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, Proposal.PASSED)

    def test_inactive_policies_pause_callbacks(self):
        policy = self.install("ctx.schedule(0, finish)")
        policy.script_code += '\ndef finish(ctx):\n    ctx.store["finished"] = True\n'
        policy.save()
        engine.evaluate_action(self.message())
        policy.is_active = False
        policy.save()
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter),
            {"fired": 0, "failed": 0},
        )
        self.assertIsNone(ScheduledCallback.objects.get(policy=policy).fired_at)
        policy.is_active = True
        policy.save()
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter),
            {"fired": 1, "failed": 0},
        )

    def test_script_error_is_retained_without_stopping_other_policies(self):
        broken = self.install('raise ValueError("broken")')
        good = self.install("ctx.approve()", name="Good")
        engine.evaluate_action(self.message())
        failed = Proposal.objects.get(policy=broken)
        self.assertEqual(failed.status, Proposal.ERROR)
        self.assertIn("broken", failed.evaluation_error)
        self.assertEqual(Proposal.objects.get(policy=good).status, Proposal.PASSED)
        self.assertFalse(engine.evaluate_proposal(failed))

    def test_no_subscriber_creates_no_proposal(self):
        self.install("ctx.approve()", event="member_joined_channel")
        with self.assertRaises(engine.PolicyEngineError):
            engine.evaluate_action(self.message())
        self.assertFalse(Proposal.objects.exists())
        event = WebhookTriggerAction(
            community=self.platform, event_type="example", data={}
        )
        self.assertEqual(event.evaluate(), [])

    def test_governed_policy_edits_install_a_complete_script(self):
        Policy.objects.create(
            community=self.community, kind="constitution", **ALL_ACTIONS_PASS
        )
        for cls, name in [
            (PolicykitAddConstitutionPolicy, "New policy"),
            (PolicykitChangeConstitutionPolicy, "Changed policy"),
        ]:
            action = cls(
                community=self.user.constitution_community,
                initiator=self.user,
                name=name,
                script_code='def setup(ctx):\n    ctx.on("*", decide)\n\ndef decide(event, ctx):\n    ctx.approve()\n',
            )
            if cls is PolicykitChangeConstitutionPolicy:
                action.policy = Policy.objects.get(name="New policy")
            action.save(evaluate_action=False)
            action.save(evaluate_action=True)
            policy = Policy.objects.get(name=name)
            self.assertTrue(policy.initialized)
            self.assertEqual(policy.handler_registry, {"*": ["decide"]})

    def test_restricted_import_checks_private_names(self):
        for code in [
            "from datetime import __builtins__",
            "import datetime as _private",
            "from datetime import *",
        ]:
            with self.subTest(code=code), self.assertRaises(SyntaxError):
                script_runtime.execute_policy_script(
                    code + "\ndef setup(ctx): pass", "setup", None
                )

    def test_kind_and_action_scope_limit_wildcard_handlers(self):
        subscribed = self.install("ctx.approve()", event="*")
        unrelated = self.install("ctx.approve()", event="*")
        unrelated.action_types.add(
            ActionType.objects.get_or_create(codename="slackrenameconversation")[0]
        )
        self.install("ctx.approve()", event="*", kind="constitution")
        engine.evaluate_action(self.message())
        self.assertEqual(
            list(Proposal.objects.values_list("policy_id", flat=True)), [subscribed.pk]
        )

    def test_uninstalled_policy_cannot_be_recovered_via_constitution_action(self):
        policy = Policy.objects.create(
            community=self.community, kind="platform", name="Retired", is_active=False
        )
        action = PolicykitRecoverPlatformPolicy(
            community=self.user.constitution_community, policy=policy
        )
        with self.assertRaisesMessage(ValueError, "Install a complete script"):
            action.execute()
        policy.refresh_from_db()
        self.assertFalse(policy.is_active)

    def test_callback_decision_delivers_executed_action_event_once(self):
        observer = self.install(
            'ctx.store["observed"] = ctx.store.get("observed", 0) + 1\nctx.approve()',
            kind="trigger",
        )
        policy = self.install("ctx.schedule(0, finish)")
        policy.script_code += "\ndef finish(ctx):\n    ctx.approve()\n"
        policy.save()
        engine.evaluate_action(self.message())
        with patch.object(SlackPostMessage, "execute"):
            fire_due_scheduled_callbacks(platform=self.adapter)
            fire_due_scheduled_callbacks(platform=self.adapter)
        self.assertEqual(observer.store_entries.get(key="observed").value, 1)

    def test_callback_failure_records_decision_error_and_does_not_retry(self):
        policy = self.install("ctx.schedule(0, finish)")
        policy.script_code += (
            '\ndef finish(ctx):\n    raise ValueError("Callback broke")\n'
        )
        policy.save()
        proposal = engine.evaluate_action(self.message())
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter),
            {"fired": 0, "failed": 1},
        )
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter),
            {"fired": 0, "failed": 0},
        )
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, Proposal.ERROR)
        self.assertIn("Callback broke", proposal.evaluation_error)
