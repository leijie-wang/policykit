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



class BallotVisibilityTests(TestCase):
    """What the channel sees while voting, and what one voter is told."""

    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = SlackPlatformAdapter(self.slack.community)
        self.calls = []

        def api(method, values):
            self.calls.append((method, values))
            return {"channel": values.get("channel"), "ts": values.get("ts", "bot-1")}

        transport = patch.object(
            SlackCommunity, "_make_generic_api_call", side_effect=api
        )
        transport.start()
        self.addCleanup(transport.stop)

    def open_vote(self, **fields):
        policy = Policy.objects.create(
            community=self.slack.community, kind="platform", name="Visibility",
            script_code="def setup(ctx): pass\n",
        )
        install_script_policy(policy, platform=self.adapter)
        ctx = PolicyRuntimeContext(policy, platform=self.adapter)
        fields.setdefault("options", ["yes", "no"])
        return ctx.open_vote(target="C1", title="Pick", **fields)

    def test_at_close_shows_turnout_while_open_and_the_split_once_closed(self):
        from integrations.slack.voting import SlackVotingProvider
        from policyengine.features.voting import record_ballot
        from policyengine.features.models import Vote

        handle = self.open_vote(reveal="at_close")
        vote = Vote.objects.get(pk=handle.id)
        record_ballot(vote, "U1", "yes")
        vote.refresh_from_db()
        provider = SlackVotingProvider(self.slack)
        self.assertEqual(provider.standing(vote), "1 ballot(s) cast · results when voting closes")
        # The POLICY can always count; only the channel is kept waiting.
        self.assertEqual(handle.results(), {"yes": 1, "no": 0})
        handle.close()
        vote.refresh_from_db()
        self.assertEqual(provider.standing(vote), "yes: 1 · no: 0")

    def test_live_is_still_the_default_and_shows_the_split(self):
        from integrations.slack.voting import SlackVotingProvider
        from policyengine.features.models import Vote

        vote = Vote.objects.get(pk=self.open_vote().id)
        self.assertEqual(vote.reveal, "live")
        self.assertEqual(SlackVotingProvider(self.slack).standing(vote), "yes: 0 · no: 0")

    def test_a_voter_is_told_the_choice_they_just_made(self):
        from integrations.slack.voting import SlackVotingProvider
        from policyengine.features.voting import record_ballot
        from policyengine.features.models import Vote

        provider = SlackVotingProvider(self.slack)
        picked = Vote.objects.get(pk=self.open_vote().id)
        record_ballot(picked, "U1", "yes")
        self.assertEqual(provider.confirmation(picked, "U1"), "Recorded: you chose *yes*.")
        # Nothing is said to somebody who has not voted.
        self.assertEqual(provider.confirmation(picked, "U9"), "")

        # A scored vote says nothing afterwards: its form IS the receipt, and
        # reopening it shows every score already selected.
        scored = Vote.objects.get(
            pk=self.open_vote(
                ballot_format="score_each", scale=5, options=["parks", "roads"]
            ).id
        )
        record_ballot(scored, "U1", {"parks": 4})
        self.assertEqual(provider.confirmation(scored, "U1"), "")

    def test_the_confirmation_goes_to_one_member_not_the_channel(self):
        from integrations.slack.voting import SlackVotingProvider
        from policyengine.features.voting import record_ballot
        from policyengine.features.models import Vote

        vote = Vote.objects.get(pk=self.open_vote().id)
        record_ballot(vote, "U1", "yes")
        self.calls.clear()
        SlackVotingProvider(self.slack).confirm(vote, "U1")
        method, values = self.calls[-1]
        self.assertEqual(method, "chat.postEphemeral")
        self.assertEqual(values["user"], "U1")
        self.assertIn("you chose *yes*", values["text"])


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

    def score(self, vote, actor, scores):
        """Submit the ballot form, the way a real voter does -- one whole ballot.

        A form replaces that voter's ballot, so this is also how a voter
        changes their mind about an option they had scored before.
        """
        from integrations.slack.voting import handle_submission

        values = {}
        for option, value in scores.items():
            index = vote.options.index(option)
            values[f"option.{index}"] = {
                "score": {"selected_option": {"value": str(value)}}
            }
        handle_submission(
            self.slack,
            {
                "event_id": f"submit-{time.time_ns()}",
                "view": {
                    "callback_id": f"{PREFIX}{vote.pk}",
                    "private_metadata": str(vote.pk),
                    "values": values,
                },
            },
            actor,
        )

    def test_a_scored_ballot_is_one_value_per_option_built_up_click_by_click(self):
        """The one shape the retired engine had that today's single choice cannot express.

        SelectVote stored a candidate AND an option per row. This is that,
        generalised: each voter gives every option a number, and a ranking is
        just a particular reading of those numbers.
        """
        run = self.ctx.start_run("Budget")
        handle = run.open_vote(
            target="C1",
            title="Rate each proposal",
            options=["parks", "roads", "library"],
            ballot_format="score_each",
            scale=5,
        )
        vote = Vote.objects.get(pk=handle.id)
        self.assertEqual(vote.ballot_format, "score_each")
        self.assertEqual(vote.scale, 5)

        self.score(vote, "U1", {"parks": 5, "roads": 1})
        self.score(vote, "U2", {"parks": 3, "library": 4})

        # One ballot per voter, holding a value per option.
        self.assertEqual(vote.ballots.count(), 2)
        self.assertEqual(
            Ballot.objects.get(vote=vote, voter="U1").value,
            {"parks": 5, "roads": 1},
        )
        # results() sums; what the sums MEAN is the policy's decision.
        self.assertEqual(tally(vote), {"parks": 8, "roads": 1, "library": 4})

    def test_a_form_with_every_row_cleared_withdraws_the_ballot(self):
        """Clearing one score must work, so clearing all of them must too.

        replace=True exists because a form carries the rows the voter cleared,
        and merging would make a cleared score unclearable. An empty form is
        not a special case of that -- it is the same instruction applied to
        every row, and it used to be silently ignored, leaving the voter's
        previous scores standing after they had removed them all.
        """
        from policyengine.features.voting import record_ballot

        run = self.ctx.start_run("Budget")
        handle = run.open_vote(
            target="C1",
            title="Rate each proposal",
            options=["parks", "roads"],
            ballot_format="score_each",
            scale=5,
        )
        vote = Vote.objects.get(pk=handle.id)
        self.assertTrue(record_ballot(vote, "U1", {"parks": 3}, replace=True))
        self.assertEqual(vote.ballots.count(), 1)

        # The whole form submitted empty: the ballot is gone, not preserved.
        self.assertTrue(record_ballot(vote, "U1", {}, replace=True))
        self.assertEqual(vote.ballots.count(), 0)
        self.assertEqual(tally(vote), {"parks": 0, "roads": 0})

        # Nothing to withdraw is not a change, so it reports no change.
        self.assertFalse(record_ballot(vote, "U1", {}, replace=True))

        # A button press carrying nothing is still nothing: a single click must
        # never be able to wipe a ballot it did not replace.
        self.assertTrue(record_ballot(vote, "U2", {"roads": 2}))
        self.assertFalse(record_ballot(vote, "U2", {}))
        self.assertEqual(Ballot.objects.get(vote=vote, voter="U2").value, {"roads": 2})

    def test_a_scored_ballot_rejects_values_off_the_scale(self):
        run = self.ctx.start_run("Budget")
        handle = run.open_vote(
            target="C1", title="Rate", options=["a", "b"], ballot_format="score_each", scale=3
        )
        vote = Vote.objects.get(pk=handle.id)
        from policyengine.features.voting import record_ballot

        self.assertFalse(record_ballot(vote, "U1", {"a": 9}))
        self.assertFalse(record_ballot(vote, "U1", {"nope": 2}))
        self.assertFalse(record_ballot(vote, "U1", "a"))
        self.assertTrue(record_ballot(vote, "U1", {"a": 3}))
        self.assertEqual(vote.ballots.count(), 1)

    def test_a_scored_vote_offers_one_form_button_not_a_grid(self):
        run = self.ctx.start_run("Budget")
        run.open_vote(
            target="C1", title="Rate", options=["a", "b"], ballot_format="score_each", scale=4
        )
        rows = [b for b in self.last_blocks() if b["type"] == "actions"]
        self.assertEqual(len(rows), 1)
        self.assertEqual([e["value"] for e in rows[0]["elements"]], ["open"])

    def test_the_form_opens_with_this_voter_own_ballot_selected(self):
        """What a shared channel message cannot do: show one person their answers."""
        from integrations.slack.voting import SlackVotingProvider

        run = self.ctx.start_run("Budget")
        handle = run.open_vote(
            target="C1", title="Rate", options=["a", "b"], ballot_format="score_each", scale=4
        )
        vote = Vote.objects.get(pk=handle.id)
        self.score(vote, "U1", {"a": 3})
        provider = SlackVotingProvider(self.slack)

        mine = provider.modal(vote, "U1")["blocks"]
        self.assertEqual(mine[0]["element"]["initial_option"]["value"], "3")
        self.assertNotIn("initial_option", mine[1]["element"])
        # Somebody else opening the same vote sees an empty form.
        theirs = provider.modal(vote, "U2")["blocks"]
        self.assertNotIn("initial_option", theirs[0]["element"])

    def test_a_resubmitted_form_replaces_the_ballot_it_does_not_merge(self):
        """A score the voter cleared has to be clearable, so a form replaces."""
        run = self.ctx.start_run("Budget")
        handle = run.open_vote(
            target="C1", title="Rate", options=["a", "b"], ballot_format="score_each", scale=4
        )
        vote = Vote.objects.get(pk=handle.id)
        self.score(vote, "U1", {"a": 3, "b": 4})
        self.score(vote, "U1", {"b": 1})
        self.assertEqual(Ballot.objects.get(vote=vote, voter="U1").value, {"b": 1})

    def test_a_single_choice_vote_is_unchanged(self):
        run = self.ctx.start_run("Adopt")
        handle = run.open_vote(target="C1", title="Adopt?", options=["yes", "no"])
        vote = Vote.objects.get(pk=handle.id)
        self.assertEqual(vote.ballot_format, "choose_one")
        self.assertIsNone(vote.scale)
        self.cast(vote, "U1", "yes")
        self.assertEqual(tally(vote), {"yes": 1, "no": 0})

    def test_multiple_votes_and_changed_ballot_are_independent(self):
        run = self.ctx.start_run("Election")
        first = run.open_vote(target="C1", title="Primary", options=["a", "b"],
                                 eligible_voters=["U1", "U2"])
        second = run.open_vote(target="C1", title="Final", options=["a", "b"])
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
        run = self.ctx.start_run()
        handle = run.open_vote(target="C1", title="Approve?")
        v = Vote.objects.get(pk=handle.id)
        self.cast(v, "U1", "yes", message_id="wrong")
        self.cast(v, "U1", "yes", channel_id="wrong")
        self.assertFalse(v.ballots.exists())
        with self.assertRaises(ValueError):
            self.ctx.get_vote(handle.id)
        other = self.ctx.start_run()
        with self.assertRaises(ValueError):
            other.get_vote(handle.id)

    def test_vote_event_continues_the_same_run(self):
        self.p.script_code = """def setup(ctx):
    ctx.on("slack.message", start)
def start(event, ctx):
    run = ctx.start_run("Election")
    vote = run.open_vote(target="C1", title="Choose", options=["a", "b"])
    run.state.set("vote_id", vote.id)
    vote.on(event_type="vote.changed", handler=changed)
def changed(event, ctx):
    vote = ctx.get_vote(event.data["vote_id"])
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
        handle = self.ctx.open_vote(target="C1", title="Private vote")
        self.cast(Vote.objects.get(pk=handle.id), "U1", "yes")
        self.assertIsNone(StateStore(other).get("seen"))

    def test_vote_blocks_are_sent_as_json_slack_accepts(self):
        """Metagov reaches Slack through a form-encoded body (requests `data=`),
        so a bare list of blocks arrives as a Python repr and Slack answers
        invalid_blocks_format. Every block payload must be a JSON string."""
        run = self.ctx.start_run("Adoption")
        handle = run.open_vote(target="C1", title="Adopt?", options=["yes", "no"])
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
