"""Authoring -> real-runtime rehearsal -> explicit install -> Slack event routing."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, Client, override_settings
from coding_agent.models import AgentRun
from coding_agent.runner import execute, rehearse
from coding_agent.tasks import execute_run
from coding_agent.contract import fingerprint, RUNTIME
from coding_agent.authoring.tests import STATE
from integrations.slack.models import SlackCommunity, SlackUser
from integrations.slack.handlers import slack_event_receiver
from policyengine.models import Policy, EventDelivery
from policyengine.history.models import Proposal
from webapi.demo import TEAM_ID, USERNAME, LocalDemoAdapter
from webapi.models import PolicyAuthoringState

EXAMPLES = Path(__file__).with_name("examples")


@override_settings(POLICYKIT_LOCAL_DEMO=True, POLICYKIT_AGENT_LIVE_ENABLED=True)
class ConnectedPipelineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_local_demo", verbosity=0)
        cls.slack = SlackCommunity.objects.get(team_id=TEAM_ID)
        cls.user = SlackUser.objects.get(username=USERNAME)
        cls.example = json.loads((EXAMPLES / "01-reports.json").read_text())
        cls.tested = execute(
            {
                "mode": "supplied",
                **{k: cls.example[k] for k in ("script", "scenarios", "policy_text")},
            }
        )
        assert cls.tested["status"] == "completed", cls.tested

    def setUp(self):
        self.client.force_login(
            self.user, backend="integrations.slack.auth_backends.SlackBackend"
        )

    def saved_run(self, result=None):
        return AgentRun.objects.create(
            community=self.slack.community,
            creator=self.user,
            mode="generate",
            policy_text=self.example["policy_text"],
            policy_name="Tested report policy",
            status="completed",
            community_context={"name": self.slack.community_name, "team_id": TEAM_ID},
            authoring_state=STATE,
            result=copy.deepcopy(result or self.tested),
        )

    def install(self, run):
        return self.client.post(
            f"/api/app/agent/runs/{run.pk}/install",
            {"confirm": True},
            content_type="application/json",
        )

    def test_generation_real_rehearsal_install_and_slack_event(self):
        artifact = {
            "script": self.example["script"],
            "scenarios": self.example["scenarios"],
        }
        with patch(
            "coding_agent.views.capabilities", return_value={"live_generation": True}
        ), patch("coding_agent.views.enqueue"):
            response = self.client.post(
                "/api/app/agent/runs",
                {
                    "mode": "generate",
                    "policy_text": self.example["policy_text"],
                    "policy_name": "Report helper",
                    "configuration": {"quorum": 3},
                    "authoring": STATE,
                },
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 202, response.content)
        run = AgentRun.objects.get(pk=response.json()["id"])
        self.assertEqual(run.community_context["channels"][0]["id"], "C_GENERAL")
        with patch(
            "coding_agent.runner.capabilities", return_value={"live_generation": True}
        ), patch("coding_agent.runner.generate", return_value=artifact) as generate:
            execute_run(str(run.pk))
            generate.assert_called_once()
            self.assertEqual(generate.call_args.kwargs["configuration"], {"quorum": 3})
        run.refresh_from_db()
        self.assertEqual(run.result["runtime"], RUNTIME)
        self.assertEqual(run.status, "completed", run.result)
        before = Policy.objects.count()
        response = self.install(run)
        self.assertEqual(response.status_code, 201, response.content)
        policy = Policy.objects.get(pk=response.json()["policy_id"])
        self.assertEqual(policy.script_code, self.example["script"])
        self.assertEqual(policy.configuration, {"quorum": 3})
        self.assertTrue(policy.initialized and policy.is_active)
        self.assertEqual(PolicyAuthoringState.objects.get(policy=policy).data, STATE)
        self.assertEqual(self.install(run).status_code, 200)
        self.assertEqual(Policy.objects.count(), before + 1)
        # Use the real Slack webhook-to-action conversion and policy dispatcher.
        Policy.objects.exclude(pk=policy.pk).update(is_active=False)
        adapter = LocalDemoAdapter()
        member = SlackUser.objects.get(username="demo-alex")
        plugin = SimpleNamespace(
            community_platform_id=TEAM_ID,
            community=SimpleNamespace(slug=self.slack.community.metagov_slug),
        )
        with patch(
            "policyengine.integration_registry.adapter_for",
            return_value=adapter,
        ):
            slack_event_receiver(
                sender=None,
                instance=plugin,
                event_type="message",
                data={
                    "text": "report: a problem",
                    "channel": "C_GENERAL",
                    "ts": "100.1",
                },
                initiator={"user_id": member.username},
            )
        self.assertEqual(len(adapter.messages), 1)
        self.assertEqual(adapter.messages[0]["text"], "Report received. Thank you.")
        self.assertEqual(EventDelivery.objects.get(subscription__policy=policy).status, "completed")
        self.assertFalse(Proposal.objects.exists())

    def test_failed_foreign_stale_and_modified_artifacts_cannot_install(self):
        for change in (
            {"status": "failed"},
            {"runtime": "brian-sandbox-v1"},
            {"runtime_fingerprint": "old"},
            {"script": self.tested["script"] + "\n# changed"},
        ):
            result = {**self.tested, **change}
            run = self.saved_run(result)
            if "status" in change:
                run.status = "failed"
                run.save()
            with self.subTest(change=change):
                self.assertEqual(self.install(run).status_code, 400)
                run.refresh_from_db()
                self.assertIsNone(run.installed_policy_id)
        other = SlackCommunity.objects.create(team_id="FOREIGN", community_name="Other")
        run = self.saved_run()
        run.community = other.community
        run.save()
        self.assertEqual(self.install(run).status_code, 404)

    def test_timer_only_tested_script_can_install(self):
        result = execute({
            "mode": "supplied",
            "script": 'def setup(ctx):\n    ctx.schedule(5, remind)\ndef remind(event, ctx):\n    ctx.post_message("C_GENERAL", "Reminder")',
            "scenarios": [{
                "name": "Scheduled reminder",
                "community_setup": {"channels": [{"id": "C_GENERAL", "name": "general"}], "users": []},
                "events": [], "time_limit": 10,
                "assertions": [{"type": "message_count", "expected": {"channel_id": "C_GENERAL", "contains": "Reminder", "count": 1}}],
            }],
        })
        self.assertEqual(result["status"], "completed", result)
        response = self.install(self.saved_run(result))
        self.assertEqual(response.status_code, 201, response.content)
        policy = Policy.objects.get(pk=response.json()["policy_id"])
        self.assertEqual(policy.scheduled_callbacks.count(), 1)
        self.assertFalse(policy.subscriptions.exists())

    def test_unsubscribed_slack_events_are_acknowledged_without_proposals(self):
        Policy.objects.all().update(is_active=False)
        member = SlackUser.objects.get(username="demo-alex")
        before = Proposal.objects.count()
        slack_event_receiver(
            sender=None,
            instance=SimpleNamespace(
                community_platform_id=TEAM_ID,
                community=SimpleNamespace(slug=self.slack.community.metagov_slug),
            ),
            event_type="message",
            data={"text": "hello", "channel": "C_GENERAL", "ts": "100.2"},
            initiator={"user_id": member.username},
        )
        self.assertEqual(Proposal.objects.count(), before)

    def test_install_requires_admin_csrf_confirmation_and_rolls_back_failed_setup(self):
        run = self.saved_run()
        path = f"/api/app/agent/runs/{run.pk}/install"
        self.assertEqual(
            self.client.post(path, {}, content_type="application/json").status_code, 400
        )
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(
            self.user, backend="integrations.slack.auth_backends.SlackBackend"
        )
        self.assertEqual(
            csrf.post(
                path, {"confirm": True}, content_type="application/json"
            ).status_code,
            403,
        )
        before = Policy.objects.count()
        with patch(
            "policyengine.script_runtime.install_script_policy",
            side_effect=ValueError("broken"),
        ):
            self.assertEqual(self.install(run).status_code, 400)
        self.assertEqual(Policy.objects.count(), before)
        member = SlackUser.objects.get(username="demo-alex")
        self.client.force_login(
            member, backend="integrations.slack.auth_backends.SlackBackend"
        )
        self.assertEqual(self.install(run).status_code, 403)

    def test_repair_keeps_original_assertions_and_limits_model_calls(self):
        bad = {
            "script": "def setup(ctx):\n    raise ValueError('broken')",
            "scenarios": self.example["scenarios"],
        }
        with patch(
            "coding_agent.runner.capabilities", return_value={"live_generation": True}
        ), patch(
            "coding_agent.runner.generate",
            side_effect=[bad, {"script": self.example["script"], "scenarios": []}],
        ) as generate:
            result = execute(
                {
                    "mode": "generate",
                    "policy_text": self.example["policy_text"],
                    "community_context": {},
                }
            )
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(result["scenarios"], self.example["scenarios"])

    def test_timer_votes_use_posted_message_identity_and_actual_scheduler(self):
        script = 'def setup(ctx):\n    ctx.on("message_posted", start)\ndef start(event, ctx):\n    run = ctx.runs.start("Vote")\n    ts = ctx.post_message(event.data["channel_id"], "Vote now")\n    run.state.set("channel", event.data["channel_id"])\n    run.state.set("message", ts)\n    run.schedule(10, finish)\ndef finish(event, ctx):\n    reactions = ctx.get_message_reactions(ctx.run.state.get("channel"), ctx.run.state.get("message"))\n    if any(r["name"] == "thumbsup" and r["count"] >= 2 for r in reactions):\n        ctx.run.state.set("outcome", "approved")\n    else:\n        ctx.run.state.set("outcome", "rejected")\n    ctx.run.complete()\n'
        base = {
            "name": "Vote",
            "community_setup": {
                "channels": [{"id": "C1", "name": "general"}],
                "users": [],
            },
            "events": [
                {
                    "type": "message_posted",
                    "at": 0,
                    "data": {"channel_id": "C1", "text": "vote"},
                },
                {
                    "type": "reaction_added",
                    "at": 5,
                    "data": {
                        "channel_id": "C1",
                        "timestamp": "bot-1",
                        "reaction": "thumbsup",
                        "count": 2,
                    },
                },
            ],
            "time_limit": 11,
            "assertions": [
                {
                    "type": "run_state_equals",
                    "expected": {"run": 0, "key": "outcome", "value": "approved"},
                },
                {"type": "message_count", "expected": {"channel_id": "C1", "count": 1}},
            ],
        }
        report = rehearse(script, [base])
        self.assertTrue(report["all_passed"], report)
        base["events"][1]["data"]["timestamp"] = "wrong-message"
        report = rehearse(script, [base])
        self.assertFalse(report["all_passed"], report)

    def test_replica_only_calls_fail_in_actual_runtime(self):
        script = 'def setup(ctx):\n    ctx.emit_action("pin_message", channel_id="C1", message_id="M1")'
        report = rehearse(script, self.example["scenarios"])
        self.assertFalse(report["all_passed"])
        self.assertIn("emit_action", json.dumps(report))

    def test_installation_does_not_send_messages_from_setup(self):
        script = 'def setup(ctx):\n    ctx.post_message("C_GENERAL", "Setup message")\n    ctx.on("message_posted", receive)\ndef receive(event, ctx):\n    pass'
        scenarios = [
            {
                "name": "Setup output",
                "events": [],
                "assertions": [{"type": "message_count", "expected": {"count": 1}}],
            }
        ]
        result = execute(
            {
                "mode": "supplied",
                "script": script,
                "scenarios": scenarios,
                "policy_text": "Setup",
            }
        )
        self.assertEqual(result["status"], "failed", result)
        self.assertEqual(result["stages"]["report"]["output"]["scenarios"][0]["messages"], [])
        run = self.saved_run(result)
        with patch.object(LocalDemoAdapter, "post_message") as post:
            self.assertEqual(self.install(run).status_code, 400)
            post.assert_not_called()

    def test_standard_python_helpers_and_arithmetic_are_shared_with_live_runtime(self):
        script = 'def setup(ctx):\n    ctx.on("message_posted", receive)\ndef receive(event, ctx):\n    total = sum([2, 3])\n    total -= 1\n    total *= 2\n    ctx.store["value"] = total\n    pass'
        scenario = copy.deepcopy(self.example["scenarios"][0])
        scenario["assertions"] = [
            {"type": "store_equals", "expected": {"key": "value", "value": 8}}
        ]
        self.assertTrue(rehearse(script, [scenario])["all_passed"])
