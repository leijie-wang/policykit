from datetime import timedelta
import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from coding_agent.models import AgentRun
from coding_agent.runner import TIMEOUTS, execute

logger = logging.getLogger(__name__)
QUEUE = "coding_agent"


def enqueue(run_id):
    """Called after the run's database transaction commits."""
    try:
        execute_run.apply_async(
            args=[str(run_id)], task_id=str(run_id), queue=QUEUE, retry=False
        )
    except Exception:
        logger.error("Could not queue coding-agent run %s", run_id)
        AgentRun.objects.filter(pk=run_id, status="queued").update(
            status="failed",
            updated_at=timezone.now(),
            result={
                "status": "failed",
                "error": "The coding-agent job could not be queued. Try again when the worker is available.",
            },
        )


@shared_task(name="coding_agent.execute_run", ignore_result=True)
def execute_run(run_id):
    with transaction.atomic():
        run = (
            AgentRun.objects.select_for_update()
            .filter(pk=run_id, status="queued")
            .first()
        )
        if run is None:
            return
        run.status = "running"
        run.started_at = timezone.now()
        run.save(update_fields=["status", "started_at", "updated_at"])
        payload = {
            "mode": run.mode,
            "policy_text": run.policy_text,
            "script": run.script_code,
            "configuration": run.configuration,
            "scenarios": run.scenarios,
            "community_context": run.community_context,
        }
    try:
        result = execute(payload)
    except Exception:
        logger.error("Coding-agent run %s failed", run_id)
        result = {"status": "failed", "error": "The coding-agent job could not finish."}
    result["id"] = str(run_id)
    AgentRun.objects.filter(pk=run_id, status="running").update(
        status=result["status"], result=result, updated_at=timezone.now()
    )


def expire_stale_runs(community):
    """Report interrupted/undelivered jobs instead of polling indefinitely."""
    now = timezone.now()
    stale = AgentRun.objects.filter(
        community=community, status="queued", created_at__lt=now - timedelta(minutes=30)
    )
    stale.update(
        status="failed",
        updated_at=now,
        result={
            "status": "failed",
            "error": "The job was not picked up by the worker. Submit it again.",
        },
    )
    for mode, timeout in TIMEOUTS.items():
        AgentRun.objects.filter(
            community=community,
            mode=mode,
            status="running",
            started_at__lt=now - timedelta(seconds=timeout + 60),
        ).update(
            status="failed",
            updated_at=now,
            result={
                "status": "failed",
                "error": "The job was interrupted before its report was saved. Submit it again.",
            },
        )
