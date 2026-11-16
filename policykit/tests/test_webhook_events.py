"""Platform webhooks reach the same script dispatcher as native community actions."""
from types import SimpleNamespace
from django.test import TestCase
from metagov.plugins.slack.models import Slack
from policyengine import script_runtime
from policyengine.handlers import metagov_event_receiver
from policyengine.models import (
    Policy,
    Proposal,
    WebhookTriggerAction,
    ExecutedActionTriggerAction,
)
from integrations.slack.models import SlackPostMessage
from tests.utils import create_slack_community_and_user


class WebhookScriptTests(TestCase):
    def setUp(self):
        self.platform, self.user = create_slack_community_and_user()
        self.policy = Policy.objects.create(
            community=self.platform.community,
            kind="trigger",
            name="Webhook listener",
            script_code='def setup(ctx):\n    ctx.on("slack.external_event", receive)\n\ndef receive(event, ctx):\n    ctx.store["text"] = event.data["text"]\n    ctx.approve()\n',
        )
        script_runtime.install_script_policy(self.policy)
        self.plugin = SimpleNamespace(
            name="slack",
            community=SimpleNamespace(slug=self.platform.community.metagov_slug),
        )

    def test_webhook_preserves_event_type_and_payload(self):
        metagov_event_receiver(
            sender=Slack,
            instance=self.plugin,
            event_type="external_event",
            data={"text": "hello"},
            initiator={},
        )
        self.assertEqual(self.policy.store_entries.get(key="text").value, "hello")
        self.assertEqual(
            Proposal.objects.get(policy=self.policy).status, Proposal.PASSED
        )

    def test_bot_event_does_not_loop_back_into_policy(self):
        metagov_event_receiver(
            sender=Slack,
            instance=self.plugin,
            event_type="external_event",
            data={"text": "hello"},
            initiator={"is_metagov_bot": True},
        )
        self.assertFalse(Proposal.objects.exists())

    def test_executed_action_event_retains_original_fields(self):
        action = SlackPostMessage(
            community=self.platform, initiator=self.user, text="hello", channel="C1"
        )
        action.save(evaluate_action=False)
        event = script_runtime.action_to_event(
            ExecutedActionTriggerAction.from_action(action)
        )
        self.assertEqual(event.type, "message_posted")
        self.assertEqual(event.data["text"], "hello")
