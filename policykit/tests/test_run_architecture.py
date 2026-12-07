"""Behavioral contracts for explicit runs, ownership, routing and immutable code."""
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase
from policyengine.models import Policy, PolicyRun, PolicyEvent, EventDelivery, StateEntry, ActionAuthority, ActionRequest
from policyengine.features.models import Vote
from policyengine.script_runtime import (
    install_script_policy,
    PolicyRuntimeContext,
    execute_policy_script,
)
from policyengine.engine import record_event, deliver_event
from policyengine.tasks import fire_due_scheduled_callbacks
from policyengine.state import StateStore
from policyengine.runtime_models import default_capabilities
from tests.utils import create_slack_community_and_user
from tests.test_script_runtime import FakePlatformAdapter


class RunArchitectureTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = FakePlatformAdapter()

    def install(self, code, **fields):
        policy = Policy.objects.create(
            community=self.slack.community,
            kind="platform",
            name="Workflow",
            script_code=code,
            **fields
        )
        install_script_policy(policy, platform=self.adapter)
        return policy

    def send(self, policy, text="start", thread="root", source=""):
        event = record_event(
            self.slack.community,
            "slack.message",
            {"text": text, "thread_id": thread, "channel_id": "C1"},
            platform=self.slack,
            actor_id="U1",
            source_id=source,
        )
        deliver_event(event, adapter=self.adapter, policy=policy, raise_errors=True)
        return event

    def test_ignore_creates_no_run_and_repeated_delivery_is_not_reexecuted(self):
        p = self.install(
            'def setup(ctx):\n    ctx.on("slack.message", handle)\ndef handle(event, ctx):\n    ctx.store.increment("seen")\n'
        )
        e = self.send(p, source="slack:one")
        deliver_event(e, adapter=self.adapter)
        self.assertEqual(StateStore(p).get("seen"), 1)
        self.assertFalse(PolicyRun.objects.exists())
        self.assertEqual(EventDelivery.objects.count(), 1)

    def test_runs_route_same_handler_to_distinct_threads(self):
        p = self.install(
            """def setup(ctx):
    ctx.on("slack.message", start, where={"data.text": "start"})
def start(event, ctx):
    run = ctx.start_run("discussion")
    run.state.set("count", 0)
    run.on("slack.message", reply, where={"data.thread_id": event.data["thread_id"]})
def reply(event, ctx):
    if event.data["text"] != "finish":
        ctx.run.state.increment("count")
        return
    ctx.run.state.set("outcome", "approved")
    ctx.run.complete()
"""
        )
        self.send(p, thread="a")
        self.send(p, thread="b")
        self.send(p, "reply", thread="a")
        runs = list(p.runs.order_by("created_at"))
        self.assertEqual(StateStore(p, runs[0]).get("count"), 1)
        self.assertEqual(StateStore(p, runs[1]).get("count"), 0)
        self.send(p, "finish", thread="a")
        runs[0].refresh_from_db()
        self.assertEqual(runs[0].status, "completed")
        self.assertEqual(StateStore(p, runs[0]).get("outcome"), "approved")
        self.assertFalse(runs[0].subscriptions.filter(active=True).exists())

    def test_broad_subscription_keeps_complex_logic_in_script(self):
        p = self.install(
            """def setup(ctx):
    ctx.on("slack.message", receive, where={"data.channel_id": {"one_of": ["C1", "C2"]}})
def receive(event, ctx):
    if event.data["text"].lower().endswith("accepted"):
        ctx.store.increment("matched")
"""
        )
        self.send(p, "ignore")
        self.send(p, "complex accepted")
        self.assertEqual(StateStore(p).get("matched"), 1)
        self.assertFalse(p.runs.exists())

    def test_run_state_is_not_policy_state_and_history_cannot_be_reopened(self):
        p = self.install("def setup(ctx): pass")
        ctx = PolicyRuntimeContext(p, platform=self.adapter)
        run = ctx.start_run("case")
        run.state.set("secret", "private")
        self.assertIsNone(ctx.store.get("secret"))
        other = self.install("def setup(ctx): pass")
        with self.assertRaises(ValueError):
            PolicyRuntimeContext(other, platform=self.adapter).get_run(run.id)
        held_state = run.state
        run.complete()
        with self.assertRaises(ValueError):
            ctx.get_run(run.id)
        with self.assertRaisesMessage(ValueError, "ended"):
            held_state.get("secret")
        with self.assertRaisesMessage(ValueError, "ended"):
            run.state.set("secret", "changed")
        # There is no way to enumerate a policy's runs from a script: no
        # ctx.runs collection at all, and get_run only reopens a live run
        # whose id the policy stored itself.
        self.assertFalse(hasattr(ctx, "runs"))
        self.assertFalse(hasattr(ctx, "all_runs"))

    def test_configuration_is_readonly_and_capabilities_are_enforced(self):
        p = self.install(
            "def setup(ctx): pass",
            configuration={"quorum": 3},
            capabilities=["state.policy.read"],
        )
        ctx = PolicyRuntimeContext(p, platform=self.adapter)
        with self.assertRaises(PermissionError):
            ctx.store.set("escape", True)
        with self.assertRaises(TypeError):
            ctx.config["quorum"] = 1
        with self.assertRaises(AttributeError):
            execute_policy_script(
                "def attempt(ctx):\n    return ctx.policy.objects.all()", "attempt", ctx
            )
        self.assertFalse(hasattr(ctx, "platform"))

    def test_reinstall_ends_in_flight_runs_and_their_timers(self):
        """Reinstalling is a clean break, so no two revisions ever run at once.

        The alternative -- letting a pending timer fire on the revision it was
        scheduled under -- keeps old behaviour alive in the channel after an
        install, and which version answers depends on timing.
        """
        code = """def setup(ctx):
    ctx.on("slack.message", start)
def start(event, ctx):
    run = ctx.start_run()
    run.schedule(0, finish)
def finish(event, ctx):
    ctx.run.state.set("version", 1)
    ctx.run.complete()
"""
        p = self.install(code)
        self.send(p)
        run = p.runs.get()
        self.assertEqual(run.status, "active")

        p.script_code = code.replace('"version", 1', '"version", 2')
        install_script_policy(p, platform=self.adapter, force=True)

        # The timer is cancelled, so nothing is left due to fire.
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter),
            {"fired": 0, "failed": 0},
        )
        run.refresh_from_db()
        self.assertEqual(run.status, "cancelled")
        self.assertIsNotNone(run.ended_at)
        # Neither version ran: the run ended before its callback was due.
        self.assertIsNone(StateStore(p, run).get("version"))
        # The revision is still recorded for audit, and the new one is live.
        self.assertEqual(p.revisions.count(), 2)
        self.assertEqual(run.revision.number, 1)

    def test_paused_runs_keep_timers_until_resumed(self):
        p = self.install(
            'def setup(ctx): pass\ndef tick(event, ctx):\n    ctx.run.state.increment("ticks")'
        )
        ctx = PolicyRuntimeContext(p, platform=self.adapter)
        run = ctx.start_run()
        run.schedule(0, "tick")
        run.pause()
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter)["fired"], 0
        )
        run.resume()
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter)["fired"], 1
        )
        self.assertEqual(run.state.get("ticks"), 1)
        run.schedule(0, "tick")
        run.cancel()
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter)["fired"], 0
        )

    def test_one_timer_can_be_dropped_without_ending_the_run(self):
        """The only reason ctx.schedule returns an id.

        Ending the run cancels every pending timer, which is what the examples
        rely on. This is the other case: the reminder is no longer wanted but
        the deadline still stands. Cancelling happens on the same object that
        scheduled -- a run timer cannot be dropped through a policy-scope ctx.
        """
        p = self.install(
            'def setup(ctx): pass\n'
            'def remind(event, ctx):\n    ctx.run.state.increment("reminders")\n'
            'def decide(event, ctx):\n    ctx.run.state.increment("decisions")'
        )
        ctx = PolicyRuntimeContext(p, platform=self.adapter)
        run = ctx.start_run()
        reminder = run.schedule(0, "remind")
        run.schedule(0, "decide")
        run.cancel_timer(reminder)
        self.assertEqual(
            fire_due_scheduled_callbacks(platform=self.adapter)["fired"], 1
        )
        self.assertIsNone(run.state.get("reminders"))
        self.assertEqual(run.state.get("decisions"), 1)
        self.assertEqual(run.status, "active")

    def test_bad_handler_does_not_stop_other_policies(self):
        p = self.install(
            'def setup(ctx):\n    ctx.on("slack.message", fail)\ndef fail(event, ctx):\n    raise ValueError("broken")'
        )
        good = self.install(
            'def setup(ctx):\n    ctx.on("slack.message", ok)\ndef ok(event, ctx):\n    ctx.store.increment("ok")'
        )
        event = record_event(
            self.slack.community, "slack.message", {}, platform=self.slack
        )
        deliver_event(event, adapter=self.adapter)
        self.assertEqual(StateStore(good).get("ok"), 1)
        self.assertEqual(
            EventDelivery.objects.get(subscription__policy=p).status, "error"
        )

    def test_observation_cannot_be_rejected_or_deleted(self):
        p = self.install(
            "def setup(ctx): pass",
            capabilities=default_capabilities() + ["governance.decide"],
        )
        with self.assertRaisesMessage(ValueError, "observation"):
            PolicyRuntimeContext(p, platform=self.adapter).reject()

    def test_same_event_can_reach_two_runs_without_duplicate_registration(self):
        p = self.install(
            'def setup(ctx): pass\ndef receive(event, ctx):\n    ctx.run.state.increment("received")'
        )
        ctx = PolicyRuntimeContext(p, platform=self.adapter)
        handles = [ctx.start_run(), ctx.start_run()]
        for run in handles:
            run.on("slack.message", "receive", where={"data.channel_id": "C1"})
            run.on("slack.message", "receive", where={"data.channel_id": "C1"})
        self.send(p)
        self.assertEqual(p.subscriptions.count(), 2)
        self.assertEqual([run.state.get("received") for run in handles], [1, 1])

    def test_revisions_are_immutable_and_grants_can_be_revoked(self):
        p = self.install("def setup(ctx): pass")
        revision = p.active_revision
        revision.script_code = "def setup(ctx): pass # changed"
        with self.assertRaisesMessage(ValueError, "immutable"):
            revision.save()
        p.capabilities.remove("state.policy.write")
        p.save(update_fields=["capabilities"])
        with self.assertRaises(PermissionError):
            PolicyRuntimeContext(p, platform=self.adapter).store.set("forbidden", True)
