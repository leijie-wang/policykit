"""Cross-boundary regressions found during the architecture audit."""
import json
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from coding_agent.runner import generate, rehearse
from integrations.slack.models import SlackCommunity
from integrations.slack.runtime import SlackPlatformAdapter
from integrations.slack.voting import PREFIX, SlackVotingProvider, handle_interaction
from policyengine.engine import deliver_event, record_event
from policyengine.features.models import Vote
from policyengine.models import Policy
from policyengine.runtime_context import PolicyRuntimeContext, RunHandle
from policyengine.runtime_models import PolicyRun
from policyengine.script_runtime import install_script_policy
from policyengine.state import StateStore
from policyengine.tasks import fire_due_scheduled_callbacks
from tests.test_script_runtime import FakePlatformAdapter
from tests.utils import create_slack_community_and_user


class RuntimeBoundaryTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = FakePlatformAdapter()

    def install(self, code, kind="platform"):
        policy = Policy.objects.create(
            community=self.slack.community, kind=kind, name="Audit", script_code=code
        )
        install_script_policy(policy, platform=self.adapter)
        return policy

    def test_constitutional_run_can_receive_slack_continuations(self):
        policy = self.install(
            'def setup(ctx): pass\ndef reply(event, ctx):\n    ctx.run.state.set("reply", event.data["text"])',
            kind="constitution",
        )
        ctx = PolicyRuntimeContext(policy, platform=self.adapter)
        run = ctx.start_run("Review a rule change")
        run.on("slack.message", "reply", where={"data.thread_id": "review-1"})
        event = record_event(
            self.slack.community, "slack.message",
            {"scope": "platform", "thread_id": "review-1", "text": "I agree"},
            platform=self.slack,
        )
        deliver_event(event, adapter=self.adapter, raise_errors=True)
        self.assertEqual(run.state.get("reply"), "I agree")

    def test_governed_requests_still_respect_policy_scope(self):
        code = 'def setup(ctx):\n    ctx.on("*", receive)\ndef receive(event, ctx):\n    ctx.store.increment("received")'
        platform = self.install(code)
        constitution = self.install(code, kind="constitution")
        event = record_event(
            self.slack.community, "constitution.example", {"scope": "constitution"},
            mode="requested",
        )
        deliver_event(event, adapter=self.adapter, raise_errors=True)
        self.assertIsNone(StateStore(platform).get("received"))
        self.assertEqual(StateStore(constitution).get("received"), 1)

    def test_run_timer_uses_its_originating_workspace(self):
        SlackCommunity.objects.create(
            community=self.slack.community, team_id="OTHER_WORKSPACE", community_name="Other"
        )
        policy = self.install(
            'def setup(ctx): pass\ndef remind(event, ctx):\n    ctx.post_message("C1", "Reminder")'
        )
        origin = record_event(self.slack.community, "slack.message", {}, platform=self.slack)
        ctx = PolicyRuntimeContext(policy, event=origin)
        run = ctx.start_run("Discussion")
        run.schedule(0, "remind")
        with patch.object(SlackCommunity, "_make_generic_api_call", autospec=True,
                          return_value={"ts": "posted"}) as transport:
            result = fire_due_scheduled_callbacks()
        self.assertEqual(result, {"fired": 1, "failed": 0})
        self.assertEqual(transport.call_args.args[0].pk, self.slack.pk)


class OneShapeTests(SimpleTestCase):
    """The conventions a reader is promised, checked instead of hoped for."""

    def test_delegating_signatures_do_not_drift(self):
        """run.open_vote, ctx.open_vote and the feature agree, parameter for parameter.

        Three copies of one signature is how `ballot` ended up as a fourth
        positional parameter in one of them and a default in the others, which
        silently rebound every positional call. A test is cheaper than the
        indirection that would prevent it.
        """
        import inspect
        from policyengine.features.voting import Voting

        def shape(func):
            return [
                (p.name, p.default)
                for p in list(inspect.signature(func).parameters.values())[1:]
            ]

        self.assertEqual(shape(PolicyRuntimeContext.open_vote), shape(Voting.open))
        self.assertEqual(shape(RunHandle.open_vote), shape(Voting.open))

    def test_every_handler_argument_is_named_handler(self):
        """One word for "the function you will call", everywhere it is taken."""
        import inspect

        from policyengine.features.voting import VoteHandle

        taking_a_function = [
            PolicyRuntimeContext.on,
            PolicyRuntimeContext.schedule,
            RunHandle.on,
            RunHandle.schedule,
            VoteHandle.on,
        ]
        for func in taking_a_function:
            names = list(inspect.signature(func).parameters)
            self.assertIn("handler", names, f"{func.__qualname__} takes {names}")

    def test_there_is_one_way_to_decide_a_request(self):
        """ctx.approve()/ctx.reject() act; ctx.request only reports."""
        from policyengine.runtime_context import RequestHandle

        self.assertFalse(hasattr(RequestHandle, "approve"))
        self.assertFalse(hasattr(RequestHandle, "reject"))
        self.assertTrue(callable(PolicyRuntimeContext.approve))


class RehearsalBoundaryTests(SimpleTestCase):
    def test_generation_and_repair_receive_configuration(self):
        with patch("coding_agent.authoring.views.call_model", return_value={}) as model:
            for options in ({}, {"previous": "old script", "report": {"all_passed": False}}):
                generate("Description", {}, configuration={"quorum": 3}, **options)
                body = json.loads(model.call_args.args[0][0]["content"][0]["text"])
                self.assertEqual(body["configuration"], {"quorum": 3})

    def scenario(self, **values):
        return {
            "name": "Runtime parity",
            "community_setup": {"channels": [{"id": "C1", "name": "general"}], "users": []},
            "events": [], "time_limit": 10, **values,
        }

    def test_message_and_thread_identity_match_incoming_slack_events(self):
        script = '''def setup(ctx):
    ctx.on("slack.message", start, where={"data.text": "start"})
def start(event, ctx):
    run = ctx.start_run("Thread")
    run.on("slack.message", reply, where={"data.thread_id": event.data["message_id"]})
def reply(event, ctx):
    ctx.run.state.set("reply", event.data["text"])
    ctx.run.complete()
'''
        scenario = self.scenario(
            events=[
                {"type": "message_posted", "at": 0, "data": {"channel_id": "C1", "timestamp": "root-1", "text": "start"}},
                {"type": "slack.message", "at": 1, "data": {"channel_id": "C1", "timestamp": "reply-1", "thread_ts": "root-1", "text": "done"}},
            ],
            assertions=[
                {"type": "run_count", "expected": {"count": 1}},
                {"type": "run_status", "expected": {"run": 0, "status": "completed"}},
                {"type": "run_state_equals", "expected": {"run": 0, "key": "reply", "value": "done"}},
            ],
        )
        report = rehearse(script, [scenario])
        self.assertTrue(report["all_passed"], report)

    def test_timer_only_automation_can_be_rehearsed(self):
        script = 'def setup(ctx):\n    ctx.schedule(5, remind)\ndef remind(event, ctx):\n    ctx.post_message("C1", "Reminder")'
        report = rehearse(script, [self.scenario(assertions=[
            {"type": "message_count", "expected": {"channel_id": "C1", "contains": "Reminder", "count": 1}},
        ])])
        self.assertTrue(report["all_passed"], report)


class VotingDeliveryTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        transport = patch.object(SlackCommunity, "_make_generic_api_call", return_value={"channel": "C1", "ts": "poll-1"})
        transport.start()
        self.addCleanup(transport.stop)
        self.policy = Policy.objects.create(
            community=self.slack.community, kind="platform", name="Vote notifications",
            script_code='def setup(ctx):\n    ctx.on("vote.changed", changed)\ndef changed(event, ctx):\n    ctx.store.increment("notifications")',
        )
        adapter = SlackPlatformAdapter(self.slack.community)
        install_script_policy(self.policy, platform=adapter)
        ctx = PolicyRuntimeContext(self.policy, platform=adapter)
        vote = ctx.open_vote(target="C1", title="Choose", options=["a", "b"])
        self.vote = Vote.objects.get(pk=vote.id)

    def cast(self, value, timestamp):
        handle_interaction(self.slack, {
            **self.vote.binding,
            "actions": [{"action_id": PREFIX + str(self.vote.pk) + ".0", "value": value, "action_ts": timestamp}],
        }, "U1")

    def test_display_failure_does_not_lose_the_ballot_event(self):
        with patch.object(SlackVotingProvider, "update", side_effect=RuntimeError("Slack unavailable")):
            self.cast("a", "first")
        self.assertEqual(self.vote.ballots.get().value, "a")
        self.assertEqual(StateStore(self.policy).get("notifications"), 1)

    def test_retried_old_click_cannot_overwrite_a_newer_ballot(self):
        self.cast("a", "first")
        self.cast("b", "second")
        self.cast("a", "first")
        self.assertEqual(self.vote.ballots.get().value, "b")
        self.assertEqual(StateStore(self.policy).get("notifications"), 2)

    def test_display_failure_does_not_prevent_vote_closure(self):
        self.policy.script_code += '\ndef closed(event, ctx):\n    ctx.store.set("closed", True)'
        install_script_policy(self.policy, platform=SlackPlatformAdapter(self.slack.community), force=True)
        ctx = PolicyRuntimeContext(self.policy, platform=SlackPlatformAdapter(self.slack.community))
        vote = ctx.get_vote(str(self.vote.pk))
        vote.on(event_type="vote.closed", handler="closed")
        with patch.object(SlackVotingProvider, "update", side_effect=RuntimeError("Slack unavailable")):
            vote.close()
        self.assertEqual(vote.status, "closed")
        self.assertTrue(StateStore(self.policy).get("closed"))


SCRIPT_WITH_RUN_SCOPED_WORK = """
def setup(ctx):
    ctx.on(event_type="slack.message", handler=begin)


def begin(event, ctx):
    run = ctx.start_run(label="In flight")
    run.state.set(key="stage", value="midway")
    run.open_vote(target="C1", title="Adopt?", options=["yes", "no"])
    run.on(event_type="slack.message", handler=later, where={"data.thread_id": "t1"})
    run.schedule(delay_seconds=600, handler=wake)


def later(event, ctx):
    pass


def wake(event, ctx):
    pass
"""


class ReinstallEndsInFlightWork(TestCase):
    """Reinstalling is a clean break: one installed policy, one behaviour."""

    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = SlackPlatformAdapter(self.slack.community)
        transport = patch.object(
            SlackCommunity,
            "_make_generic_api_call",
            side_effect=lambda method, values: {
                "channel": values.get("channel"),
                "ts": values.get("ts", "bot-1"),
            },
        )
        transport.start()
        self.addCleanup(transport.stop)
        self.policy = Policy.objects.create(
            community=self.slack.community,
            name="Reinstalled",
            kind="platform",
            script_code=SCRIPT_WITH_RUN_SCOPED_WORK,
        )
        install_script_policy(self.policy, platform=self.adapter)

    def test_reinstall_cancels_runs_timers_subscriptions_and_votes(self):
        event = record_event(
            self.slack.community,
            "slack.message",
            {"channel_id": "C1", "text": "go", "message_id": "m1"},
            actor_id=self.user.username,
        )
        deliver_event(event, adapter=self.adapter, raise_errors=True)

        run = PolicyRun.objects.get(policy=self.policy)
        vote = Vote.objects.get(run=run)
        self.assertEqual(run.status, PolicyRun.ACTIVE)
        self.assertEqual(vote.status, "open")
        self.assertTrue(self.policy.subscriptions.filter(run=run, active=True).exists())
        self.assertTrue(
            self.policy.scheduled_callbacks.filter(
                run=run, fired_at__isnull=True, cancelled_at__isnull=True
            ).exists()
        )

        install_script_policy(self.policy, platform=self.adapter, force=True)

        run.refresh_from_db()
        vote.refresh_from_db()
        self.assertEqual(run.status, PolicyRun.CANCELLED)
        self.assertIsNotNone(run.ended_at)
        # No live buttons left pointing at a run nothing is listening to.
        self.assertEqual(vote.status, "closed")
        self.assertFalse(
            self.policy.subscriptions.filter(run=run, active=True).exists()
        )
        self.assertFalse(
            self.policy.scheduled_callbacks.filter(
                run=run, fired_at__isnull=True, cancelled_at__isnull=True
            ).exists()
        )
        # The new revision is live and listening.
        self.policy.refresh_from_db()
        self.assertTrue(
            self.policy.subscriptions.filter(
                revision=self.policy.active_revision, run__isnull=True, active=True
            ).exists()
        )

    def test_reinstall_also_ends_a_run_that_errored(self):
        """An errored run is unfinished, not ended, so publishing must end it.

        get_run() and resume() both admit ERROR -- deliberately, so a policy
        can recover from its own mistake. That is exactly why reinstall has to
        sweep it: left behind, a new revision's script could revive a run
        still pinned to the retired revision, and its vote stayed open with
        buttons nothing was listening to.
        """
        event = record_event(
            self.slack.community,
            "slack.message",
            {"channel_id": "C1", "text": "go", "message_id": "m1"},
            actor_id=self.user.username,
        )
        deliver_event(event, adapter=self.adapter, raise_errors=True)
        run = PolicyRun.objects.get(policy=self.policy)
        vote = Vote.objects.get(run=run)

        PolicyRun.objects.filter(pk=run.pk).update(
            status=PolicyRun.ERROR, error="handler blew up"
        )
        old_revision = self.policy.active_revision_id

        install_script_policy(self.policy, platform=self.adapter, force=True)

        run.refresh_from_db()
        vote.refresh_from_db()
        self.assertEqual(run.status, PolicyRun.CANCELLED)
        self.assertIsNotNone(run.ended_at)
        self.assertEqual(vote.status, "closed")
        self.policy.refresh_from_db()
        self.assertNotEqual(self.policy.active_revision_id, old_revision)
        # Nothing of the retired revision is still listening on its behalf.
        self.assertFalse(
            self.policy.subscriptions.filter(revision_id=old_revision, active=True).exists()
        )
