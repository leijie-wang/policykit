import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from coding_agent.models import AgentRun
from coding_agent.runner import execute
from coding_agent.tasks import enqueue, execute_run
from integrations.slack.models import SlackCommunity, SlackUser
from webapi.demo import TEAM_ID, USERNAME

SOURCE = str(Path(__file__).resolve().parents[3] / "pk-sandbox")
EXAMPLES = Path(__file__).with_name("examples")


@override_settings(
    POLICYKIT_LOCAL_DEMO=True,
    POLICYKIT_AGENT_LIVE_ENABLED=False,
    POLICYKIT_SANDBOX_SOURCE=SOURCE,
)
class CodingAgentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_local_demo", verbosity=0)
        cls.community = SlackCommunity.objects.get(team_id=TEAM_ID).community
        cls.user = SlackUser.objects.get(username=USERNAME)

    def setUp(self):
        self.client.force_login(
            self.user, backend="integrations.slack.auth_backends.SlackBackend"
        )
        self.example = json.loads((EXAMPLES / "01-reports.json").read_text())
        self.payload = {
            key: self.example[key] for key in ("policy_text", "script", "scenarios")
        }
        self.payload["mode"] = "supplied"

    def create_run(self):
        return AgentRun.objects.create(
            community=self.community,
            creator=self.user,
            mode="supplied",
            policy_text=self.payload["policy_text"],
            script_code=self.payload["script"],
            scenarios=self.payload["scenarios"],
        )

    def test_submission_queues_after_commit_and_report_persists(self):
        with patch("coding_agent.tasks.execute_run.apply_async") as dispatch:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    "/api/app/agent/runs", self.payload, content_type="application/json"
                )
                dispatch.assert_not_called()
            self.assertEqual(response.status_code, 202)
            run_id = response.json()["id"]
            dispatch.assert_called_once_with(
                args=[run_id], task_id=run_id, queue="coding_agent", retry=False
            )
        report = {
            "status": "completed",
            "stages": {"report": {"output": {"all_passed": True}}},
        }
        with patch("coding_agent.tasks.execute", return_value=report) as runner:
            execute_run(run_id)
            execute_run(run_id)
            runner.assert_called_once_with(self.payload)
        self.assertEqual(
            self.client.get(f"/api/app/agent/runs/{run_id}").json()["result"], report
        )
        other = SlackCommunity.objects.create(
            team_id="OTHER-AGENT", community_name="Other"
        )
        foreign = AgentRun.objects.create(
            community=other.community, mode="supplied", policy_text="Private"
        )
        self.assertEqual(
            self.client.get(f"/api/app/agent/runs/{foreign.pk}").status_code, 404
        )
        self.assertEqual(len(self.client.get("/api/app/agent/runs").json()), 1)

    def test_invalid_and_disabled_generation_requests_do_not_queue(self):
        with patch("coding_agent.views.enqueue") as dispatch:
            for payload in (
                {**self.payload, "aws_secret_access_key": "test-only"},
                {**self.payload, "scenarios": []},
                {**self.payload, "policy_text": " "},
                {"mode": "generate", "policy_text": "Generate a policy"},
            ):
                with self.captureOnCommitCallbacks(execute=True):
                    self.assertEqual(
                        self.client.post(
                            "/api/app/agent/runs",
                            payload,
                            content_type="application/json",
                        ).status_code,
                        400,
                    )
            dispatch.assert_not_called()
        self.assertFalse(AgentRun.objects.exists())

    def test_authentication_permissions_and_csrf(self):
        member = SlackUser.objects.get(username="demo-alex")
        self.client.force_login(
            member, backend="integrations.slack.auth_backends.SlackBackend"
        )
        self.assertEqual(
            self.client.post(
                "/api/app/agent/runs", self.payload, content_type="application/json"
            ).status_code,
            403,
        )
        self.client.logout()
        self.assertEqual(self.client.get("/api/app/agent/runs").status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(
            self.user, backend="integrations.slack.auth_backends.SlackBackend"
        )
        self.assertEqual(
            client.post(
                "/api/app/agent/runs", self.payload, content_type="application/json"
            ).status_code,
            403,
        )

    def test_queue_failure_and_worker_failure_are_saved(self):
        run = self.create_run()
        with patch(
            "coding_agent.tasks.execute_run.apply_async",
            side_effect=RuntimeError("private detail"),
        ):
            enqueue(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertNotIn("private detail", json.dumps(run.result))
        run = self.create_run()
        with patch(
            "coding_agent.tasks.execute", side_effect=RuntimeError("private detail")
        ):
            execute_run(str(run.pk))
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertNotIn("private detail", json.dumps(run.result))

    def test_failed_scenario_report_and_stale_runs_are_terminal(self):
        run = self.create_run()
        with patch(
            "coding_agent.tasks.execute",
            return_value={
                "status": "failed",
                "stages": {"report": {"output": {"all_passed": False}}},
            },
        ):
            execute_run(str(run.pk))
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertFalse(run.result["stages"]["report"]["output"]["all_passed"])
        stale = self.create_run()
        AgentRun.objects.filter(pk=stale.pk).update(
            status="running", started_at=timezone.now() - timedelta(minutes=20)
        )
        self.assertEqual(
            self.client.get(f"/api/app/agent/runs/{stale.pk}").json()["status"],
            "failed",
        )

    def test_examples_execute_without_loading_the_replica_into_django(self):
        import policyengine.models

        original = policyengine.models
        if not Path(SOURCE).is_dir():
            self.skipTest("Brian's temporary runner checkout is not present")
        for path in EXAMPLES.glob("*.json"):
            example = json.loads(path.read_text())
            payload = {
                key: example[key] for key in ("policy_text", "script", "scenarios")
            }
            payload["mode"] = "supplied"
            result = execute(payload)
            self.assertEqual(result["status"], "completed", result)
            self.assertTrue(result["stages"]["report"]["output"]["all_passed"])
        self.assertIs(policyengine.models, original)
        payload["scenarios"][0]["assertions"] = [
            {"type": "store_equals", "expected": {"key": "missing", "value": 999}}
        ]
        result = execute(payload)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["stages"]["report"]["output"]["all_passed"])

    def test_supplied_runner_receives_no_provider_or_database_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "AWS_SECRET_ACCESS_KEY": "test-only",
                "SLACK_BOT_TOKEN": "test-only",
                "DATABASE_URL": "test-only",
            },
        ):
            with patch(
                "coding_agent.runner.capabilities",
                return_value={"source_available": True},
            ), patch("coding_agent.runner.subprocess.run") as child:
                child.return_value.returncode = 1
                execute(self.payload)
                self.assertEqual(
                    set(child.call_args.kwargs["env"])
                    - {"PATH", "LANG", "POLICYKIT_SANDBOX_SOURCE"},
                    set(),
                )

    @override_settings(POLICYKIT_AGENT_LIVE_ENABLED=True)
    def test_generation_is_backend_configured_and_uses_the_same_job_path(self):
        payload = {
            "mode": "generate",
            "policy_text": "Generate and test a reporting policy",
        }
        with patch(
            "coding_agent.views.capabilities",
            return_value={"source_available": True, "live_generation": True},
        ), patch("coding_agent.views.enqueue"):
            response = self.client.post(
                "/api/app/agent/runs", payload, content_type="application/json"
            )
        self.assertEqual(response.status_code, 202)
        with patch(
            "coding_agent.tasks.execute",
            return_value={"status": "completed", "stages": {}},
        ) as runner:
            execute_run(response.json()["id"])
            runner.assert_called_once_with({**payload, "script": "", "scenarios": []})


class AgentRunMigrationTests(TransactionTestCase):
    def test_existing_history_survives_the_app_move(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [
            (app, name) for app, name in latest if app not in ("webapi", "coding_agent")
        ]
        before.append(("webapi", "0001_initial"))
        try:
            executor.migrate(before + [("coding_agent", None)])
            apps = executor.loader.project_state(before).apps
            community = apps.get_model("policyengine", "Community").objects.create()
            ContentType = apps.get_model("contenttypes", "ContentType")
            content_type, _ = ContentType.objects.get_or_create(
                app_label="webapi", model="agentrun"
            )
            OldRun = apps.get_model("webapi", "AgentRun")
            saved = OldRun.objects.create(
                community=community,
                mode="supplied",
                policy_text="Saved example",
                status="completed",
                result={"status": "completed", "report": "keep this"},
            )
            pending = OldRun.objects.create(
                community=community, mode="supplied", policy_text="Interrupted"
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            restored = AgentRun.objects.get(pk=saved.pk)
            self.assertEqual(
                restored.result, {"status": "completed", "report": "keep this"}
            )
            self.assertEqual(restored.community_id, community.pk)
            self.assertEqual(restored.created_at, saved.created_at)
            from django.contrib.contenttypes.models import ContentType

            self.assertEqual(
                ContentType.objects.get(app_label="coding_agent", model="agentrun").pk,
                content_type.pk,
            )
            self.assertEqual(AgentRun.objects.get(pk=pending.pk).status, "failed")
        finally:
            MigrationExecutor(connection).migrate(latest)
