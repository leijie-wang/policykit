"""The engine must explain its own failures without the script's cooperation.

These tests encode a deliberate stance: policies written by a coding agent will
be wrong at first, and the engine's job is not to make that impossible but to
make it readable. So what is asserted here is the quality of the record -- the
policy's own line number, the line's text, the one filter condition that did
not match -- not the absence of failure.
"""
from django.test import TestCase

from policyengine import diagnostics
from policyengine.models import Policy, PolicyDiagnostic, PolicyRun
from policyengine.engine import record_event, deliver_event
from policyengine.script_runtime import install_script_policy, PolicyScriptError
from django.utils.dateparse import parse_datetime
from policyengine.tasks import fire_due_scheduled_callbacks, trim_diagnostics
from tests.utils import create_slack_community_and_user
from tests.test_script_runtime import FakePlatformAdapter


RAISING_SCRIPT = '''def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=on_message,
        where={"data.channel_id": "C1"},
    )


def on_message(event, ctx):
    total = ctx.store.get("total")
    ctx.store.set("doubled", total * 2)
'''

FAILING_TIMER = '''def setup(ctx):
    ctx.on(event_type="slack.message", handler=begin, where={"data.channel_id": "C1"})


def begin(event, ctx):
    run = ctx.start_run("timed")
    run.schedule(delay_seconds=1, handler=finish)


def finish(event, ctx):
    ctx.run.state.set("done", ctx.missing_attribute())
'''


class DiagnosticsTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = FakePlatformAdapter()

    def install(self, code, **fields):
        policy = Policy.objects.create(
            community=self.slack.community,
            kind="platform",
            name=fields.pop("name", "Diagnosed"),
            script_code=code,
            **fields,
        )
        install_script_policy(policy, platform=self.adapter)
        return policy

    def send(self, policy=None, **data):
        payload = {"text": "hello", "channel_id": "C1", **data}
        event = record_event(
            self.slack.community,
            "slack.message",
            payload,
            platform=self.slack,
            actor_id="U1",
        )
        deliver_event(event, adapter=self.adapter, policy=policy)
        return event

    def test_handler_failure_records_the_policys_own_line_and_text(self):
        policy = self.install(RAISING_SCRIPT)
        self.send(policy)

        row = PolicyDiagnostic.objects.get(
            policy=policy, phase=PolicyDiagnostic.EVENT, status=PolicyDiagnostic.ERROR
        )
        self.assertEqual(row.handler, "on_message")
        self.assertIn("TypeError", row.error)
        # The point of the whole module: the line of the script that broke,
        # with its source text, not an engine frame.
        self.assertEqual([f["function"] for f in row.source], ["on_message"])
        self.assertEqual(row.source[0]["line"], 11)
        self.assertEqual(row.source[0]["text"], 'ctx.store.set("doubled", total * 2)')
        self.assertIn("ctx.store.set", row.traceback)
        self.assertNotIn("policyengine/engine.py", row.traceback)
        self.assertIsNotNone(row.duration_ms)
        self.assertEqual(row.revision, policy.active_revision)

    def test_successful_delivery_is_recorded_too(self):
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C1"})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy)
        row = PolicyDiagnostic.objects.get(
            policy=policy, phase=PolicyDiagnostic.EVENT
        )
        self.assertEqual(row.status, PolicyDiagnostic.OK)
        self.assertEqual(row.handler, "note")
        self.assertEqual(row.error, "")
        self.assertEqual(row.detail["event_type"], "slack.message")

    def test_install_failure_is_recorded_even_though_install_rolls_back(self):
        policy = Policy.objects.create(
            community=self.slack.community,
            kind="platform",
            name="Broken setup",
            script_code='def setup(ctx):\n    ctx.on(event_type="slack.message")\n',
        )
        with self.assertRaises(Exception):
            install_script_policy(policy, platform=self.adapter)

        policy.refresh_from_db()
        self.assertFalse(policy.initialized)
        row = PolicyDiagnostic.objects.get(policy=policy, phase=PolicyDiagnostic.INSTALL)
        self.assertEqual(row.status, PolicyDiagnostic.ERROR)
        self.assertEqual(row.source[0]["function"], "setup")
        self.assertIn("ctx.on", row.source[0]["text"])

    def test_install_success_records_the_handlers_it_registered(self):
        policy = self.install(RAISING_SCRIPT)
        row = PolicyDiagnostic.objects.get(
            policy=policy, phase=PolicyDiagnostic.INSTALL, status=PolicyDiagnostic.OK
        )
        self.assertEqual(row.detail["handlers"], {"slack.message": ["on_message"]})

    def test_scheduled_callback_failure_records_the_callbacks_line(self):
        policy = self.install(FAILING_TIMER)
        self.send(policy)
        from django.utils import timezone
        from datetime import timedelta

        fire_due_scheduled_callbacks(now=timezone.now() + timedelta(seconds=5),
                                     platform=self.adapter)
        row = PolicyDiagnostic.objects.get(
            policy=policy, phase=PolicyDiagnostic.CALLBACK, status=PolicyDiagnostic.ERROR
        )
        self.assertEqual(row.handler, "finish")
        self.assertEqual(row.source[-1]["function"], "finish")
        self.assertIn("missing_attribute", row.traceback)
        self.assertEqual(PolicyRun.objects.get().status, PolicyRun.ERROR)

    def test_a_subscription_one_condition_short_says_which_field(self):
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C1", "data.text": {"starts_with": "pk vote"}})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy, text="pk vot")

        row = PolicyDiagnostic.objects.get(
            policy=policy, phase=PolicyDiagnostic.MATCH
        )
        self.assertEqual(row.status, PolicyDiagnostic.SKIPPED)
        self.assertEqual(
            row.detail["failed"],
            {
                "field": "data.text",
                "operator": "starts_with",
                "expected": "pk vote",
                "actual": "pk vot",
                "present": True,
            },
        )

    def test_a_different_command_is_not_reported_as_a_near_miss(self):
        """Several policies share a channel; only a typo is worth a row."""
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C1", "data.text": {"starts_with": "pk deadline"}})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy, text="pk ping")
        self.assertFalse(
            PolicyDiagnostic.objects.filter(
                policy=policy, phase=PolicyDiagnostic.MATCH
            ).exists()
        )

    def test_a_wrong_channel_id_is_always_reported(self):
        """An equality miss shares no prefix, and is the one worth hearing."""
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C_WRONG"})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy)
        row = PolicyDiagnostic.objects.get(policy=policy, phase=PolicyDiagnostic.MATCH)
        self.assertEqual(row.detail["failed"]["field"], "data.channel_id")
        self.assertEqual(row.detail["failed"]["actual"], "C1")

    def test_a_missing_field_is_reported_as_absent_not_as_none(self):
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C1", "data.subtype": "file_share"})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy)
        row = PolicyDiagnostic.objects.get(policy=policy, phase=PolicyDiagnostic.MATCH)
        self.assertFalse(row.detail["failed"]["present"])
        self.assertIsNone(row.detail["failed"]["actual"])

    def test_a_subscription_meant_for_somewhere_else_is_not_recorded(self):
        """Two or more wrong conditions is a policy minding its own business."""
        policy = self.install(
            'def setup(ctx):\n'
            '    ctx.on(event_type="slack.message", handler=note,'
            ' where={"data.channel_id": "C9", "data.text": {"starts_with": "pk vote"}})\n'
            'def note(event, ctx):\n'
            '    ctx.store.increment("seen")\n'
        )
        self.send(policy, text="pk ping")
        self.assertFalse(
            PolicyDiagnostic.objects.filter(
                policy=policy, phase=PolicyDiagnostic.MATCH
            ).exists()
        )

    def test_report_is_newest_first_and_filterable(self):
        policy = self.install(RAISING_SCRIPT)
        self.send(policy)
        rows = diagnostics.report(policy=policy)
        self.assertEqual(rows[0]["phase"], PolicyDiagnostic.EVENT)
        self.assertEqual(rows[-1]["phase"], PolicyDiagnostic.INSTALL)
        failures = diagnostics.report(policy=policy, status="error")
        self.assertEqual([r["phase"] for r in failures], [PolicyDiagnostic.EVENT])
        self.assertIn("ctx.store.set", failures[0]["traceback"])

    def test_report_can_scope_to_a_community(self):
        self.install(RAISING_SCRIPT)
        rows = diagnostics.report(community=self.slack.community)
        self.assertTrue(rows)
        self.assertEqual({r["policy_name"] for r in rows}, {"Diagnosed"})

    def test_recording_never_breaks_the_policy_it_is_describing(self):
        """A diagnostic that cannot be written is logged and dropped."""
        policy = self.install(RAISING_SCRIPT)
        with self.settings():
            row = diagnostics.record(
                policy,
                PolicyDiagnostic.EVENT,
                status=PolicyDiagnostic.ERROR,
                detail={"bad": object()},  # not JSON-serialisable
            )
        self.assertIsNone(row)

    def test_trim_keeps_the_most_recent_per_policy(self):
        policy = self.install(RAISING_SCRIPT)
        for _ in range(4):
            self.send(policy)
        with self.settings(DIAGNOSTICS_TO_KEEP_PER_POLICY=2):
            trim_diagnostics()
        self.assertEqual(PolicyDiagnostic.objects.filter(policy=policy).count(), 2)

    def test_since_tails_forward_without_skipping_a_row(self):
        """A reader with a cursor must see every row, a page at a time.

        The failure this guards against is silent: newest-first paging would
        hand back the latest two rows and leave the reader's cursor past the
        ones it never saw.
        """
        policy = self.install(RAISING_SCRIPT)
        for _ in range(5):
            self.send(policy)
        written = list(
            PolicyDiagnostic.objects.filter(policy=policy).order_by("created_at", "pk")
        )
        self.assertGreaterEqual(len(written), 5)

        seen, cursor = [], None
        while True:
            page = diagnostics.report(
                policy=policy, since=cursor, oldest_first=True, limit=2
            )
            if not page:
                break
            # Oldest first, so the cursor only ever advances over rows read.
            self.assertEqual(page, sorted(page, key=lambda r: r["at"]))
            seen += page
            cursor = parse_datetime(page[-1]["at"])

        self.assertEqual([r["id"] for r in seen], [str(r.pk) for r in written])

    def test_without_since_the_newest_row_comes_first(self):
        policy = self.install(RAISING_SCRIPT)
        for _ in range(3):
            self.send(policy)
        rows = diagnostics.report(policy=policy, limit=50)
        self.assertEqual([r["at"] for r in rows], sorted((r["at"] for r in rows), reverse=True))
