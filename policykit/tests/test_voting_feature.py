"""Real Slack provider behavior, with only HTTP transport replaced."""
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from urllib.parse import urlencode
from unittest.mock import patch
from django.test import TestCase, RequestFactory, override_settings
from integrations.slack.voting import SlackVotingProvider, handle_interaction, PREFIX
from integrations.slack.runtime import SlackPlatformAdapter
from integrations.slack.models import SlackCommunity
from policyengine.models import Policy, PolicyRun, EventDelivery
from policyengine.features.models import Vote, Ballot
from policyengine.script_runtime import install_script_policy, PolicyRuntimeContext
from policyengine.engine import receive_event
from policyengine.features.voting import tally
from policyengine.state import StateStore
from tests.utils import create_slack_community_and_user


class VotingFeatureTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = SlackPlatformAdapter(self.slack.community)
        self.calls = []

        def api(method, values):
            self.calls.append((method, values))
            return {
                "channel": values["channel"],
                "ts": values.get("ts", f"bot-{len(self.calls)}"),
            }

        transport = patch.object(
            SlackCommunity, "_make_generic_api_call", side_effect=api
        )
        transport.start()
        self.addCleanup(transport.stop)
        self.p = Policy.objects.create(
            community=self.slack.community,
            name="Vote",
            kind="platform",
            script_code="def setup(ctx): pass",
        )
        install_script_policy(self.p, platform=self.adapter)
        self.ctx = PolicyRuntimeContext(self.p, platform=self.adapter)

    def last_blocks(self):
        """Blocks reach Slack JSON-encoded; decode before inspecting them."""
        return json.loads(self.calls[-1][1]["blocks"])

    def cast(self, vote, actor, option, **override):
        data = {
            **vote.binding,
            "actions": [
                {
                    "action_id": PREFIX + str(vote.pk) + ".0",
                    "value": option,
                    "action_ts": str(time.time_ns()),
                }
            ],
            **override,
        }
        handle_interaction(self.slack, data, actor)

    def test_multiple_votes_and_changed_ballot_are_independent(self):
        run = self.ctx.runs.start("Election")
        first = run.votes.open("C1", "Primary", ["a", "b"], ["U1", "U2"])
        second = run.votes.open("C1", "Final", ["a", "b"])
        v1, v2 = Vote.objects.get(pk=first.id), Vote.objects.get(pk=second.id)
        self.cast(v1, "U1", "a")
        self.cast(v1, "U1", "b")
        self.cast(v2, "U1", "a")
        self.cast(v1, "U3", "a")
        self.assertEqual(first.results(), {"a": 0, "b": 1})
        self.assertEqual(second.results(), {"a": 1, "b": 0})
        self.assertEqual(Ballot.objects.count(), 2)
        first.close()
        self.cast(v1, "U2", "a")
        self.assertEqual(first.results(), {"a": 0, "b": 1})
        self.assertEqual(second.status, "open")
        run.complete()
        self.assertEqual(second.status, "closed")
        self.assertEqual(
            self.last_blocks()[-1]["elements"][0]["text"], "Voting closed"
        )

    def test_vote_binding_and_owner_prevent_cross_case_access(self):
        run = self.ctx.runs.start()
        handle = run.votes.open("C1", "Approve?")
        v = Vote.objects.get(pk=handle.id)
        self.cast(v, "U1", "yes", message_id="wrong")
        self.cast(v, "U1", "yes", channel_id="wrong")
        self.assertFalse(v.ballots.exists())
        with self.assertRaises(ValueError):
            self.ctx.votes.get(handle.id)
        other = self.ctx.runs.start()
        with self.assertRaises(ValueError):
            other.votes.get(handle.id)

    def test_vote_event_continues_the_same_run(self):
        self.p.script_code = """def setup(ctx):
    ctx.on("slack.message", start)
def start(event, ctx):
    run = ctx.runs.start("Election")
    vote = run.votes.open("C1", "Choose", ["a", "b"])
    run.state.set("vote_id", vote.id)
    vote.on(changed)
def changed(event, ctx):
    vote = ctx.votes.get(event.data["vote_id"])
    if sum(vote.results().values()) >= 2:
        ctx.run.state.set("winner", "a" if vote.results()["a"] > vote.results()["b"] else "b")
        vote.close()
        ctx.run.complete()
"""
        install_script_policy(self.p, platform=self.adapter, force=True)
        receive_event(
            self.slack.community,
            "slack.message",
            {},
            platform=self.slack,
            adapter=self.adapter,
        )
        vote = Vote.objects.get(policy=self.p)
        self.cast(vote, "U1", "a")
        self.cast(vote, "U2", "a")
        run = self.p.runs.get()
        self.assertEqual(run.status, "completed")
        self.assertEqual(StateStore(self.p, run).get("winner"), "a")
        self.assertEqual(EventDelivery.objects.filter(subscription__run=run).count(), 2)

    def test_feature_events_stay_with_the_owning_policy(self):
        other = Policy.objects.create(
            community=self.slack.community,
            kind="platform",
            name="Observer",
            script_code='def setup(ctx):\n    ctx.on("vote.changed", spy)\ndef spy(event, ctx):\n    ctx.store.set("seen", event.data["vote_id"])',
        )
        install_script_policy(other, platform=self.adapter)
        handle = self.ctx.votes.open("C1", "Private vote")
        self.cast(Vote.objects.get(pk=handle.id), "U1", "yes")
        self.assertIsNone(StateStore(other).get("seen"))

    def test_vote_blocks_are_sent_as_json_slack_accepts(self):
        """Metagov reaches Slack through a form-encoded body (requests `data=`),
        so a bare list of blocks arrives as a Python repr and Slack answers
        invalid_blocks_format. Every block payload must be a JSON string."""
        run = self.ctx.runs.start("Adoption")
        handle = run.votes.open("C1", "Adopt?", ["yes", "no"])
        self.cast(Vote.objects.get(pk=handle.id), "U1", "yes")

        payloads = [
            values for method, values in self.calls if "blocks" in values
        ]
        self.assertTrue(payloads, "the provider never sent a block payload")
        for values in payloads:
            self.assertIsInstance(
                values["blocks"], str, "blocks must be JSON-encoded for Slack"
            )
            decoded = json.loads(values["blocks"])
            self.assertIsInstance(decoded, list)
            self.assertTrue(all("type" in block for block in decoded))


class GatewayInteractionTests(TestCase):
    @override_settings(
        METAGOV_SETTINGS={"SLACK": {"SIGNING_SECRET": "test-signing-secret"}}
    )
    def test_signed_interaction_is_forwarded_without_credentials(self):
        from metagov.plugins.slack.handlers import SlackRequestHandler

        payload = {
            "type": "block_actions",
            "team": {"id": "T1"},
            "user": {"id": "U1"},
            "channel": {"id": "C1"},
            "message": {"ts": "1.2"},
            "response_url": "secret-url",
            "token": "secret-token",
            "actions": [{"action_id": "policykit.vote.any.0", "value": "yes"}],
        }
        body = urlencode({"payload": json.dumps(payload)})
        timestamp = str(int(time.time()))
        signature = (
            "v0="
            + hmac.new(
                b"test-signing-secret",
                f"v0:{timestamp}:{body}".encode(),
                hashlib.sha256,
            ).hexdigest()
        )
        request = RequestFactory().post(
            "/hooks/slack",
            body,
            content_type="application/x-www-form-urlencoded",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp,
            HTTP_X_SLACK_SIGNATURE=signature,
        )
        from unittest.mock import Mock

        plugin = Mock()
        with patch(
            "metagov.plugins.slack.handlers.Slack.objects.filter", return_value=[plugin]
        ):
            SlackRequestHandler.handle_incoming_webhook(None, request)
        kwargs = plugin.send_event_to_driver.call_args.kwargs
        self.assertEqual(kwargs["event_type"], "block_actions")
        self.assertNotIn("secret", json.dumps(kwargs))
        self.assertEqual(kwargs["data"]["message_id"], "1.2")

    @override_settings(
        METAGOV_SETTINGS={"SLACK": {"SIGNING_SECRET": "test-signing-secret"}}
    )
    def test_bad_and_stale_signatures_are_rejected(self):
        from metagov.plugins.slack.handlers import verify_signature

        request = RequestFactory().post(
            "/hooks/slack", "{}", content_type="application/json"
        )
        self.assertFalse(verify_signature(request, str(int(time.time())), "invalid"))
        self.assertFalse(verify_signature(request, "1", "v0=old"))
