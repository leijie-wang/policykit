from __future__ import absolute_import, unicode_literals

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def clean_up_logs():
    from django_db_logger.models import EvaluationLog
    from policykit.settings import DB_MAX_LOGS_TO_KEEP

    expired_logs = EvaluationLog.objects.filter(
        pk__in=EvaluationLog.objects.all().order_by("-create_datetime").values_list("pk")[DB_MAX_LOGS_TO_KEEP:]
    )

    if expired_logs.exists():
        # logger.debug(f"Deleting {expired_logs.count()} EvaluationLogs")
        expired_logs.delete()


@shared_task
def fire_due_scheduled_callbacks(now=None, platform=None):
    """Claim due callbacks once. Inactive policies pause their scheduled work."""
    from django.utils import timezone

    from policyengine import script_runtime
    from policyengine.models import ScheduledCallback

    now = now or timezone.now()
    fired, failed = 0, 0

    due_ids = list(
        ScheduledCallback.objects.filter(fired_at__isnull=True, run_at__lte=now, policy__is_active=True, policy__initialized=True)
        .order_by("run_at")
        .values_list("pk", flat=True)
    )

    for pk in due_ids:
        claimed = ScheduledCallback.objects.filter(pk=pk, fired_at__isnull=True).update(
            fired_at=timezone.now()
        )
        if not claimed:
            # Another poller run got there first.
            continue

        row = ScheduledCallback.objects.get(pk=pk)
        try:
            script_runtime.run_scheduled_callback(row, platform=platform)
            fired += 1
        except Exception as e:
            failed += 1
            logger.error(f"Scheduled callback {row.pk} ({row.function_name}) failed: {repr(e)}")
            ScheduledCallback.objects.filter(pk=pk).update(error=f"{type(e).__name__}: {e}")

    if fired or failed:
        logger.debug(f"fire_due_scheduled_callbacks: {fired} fired, {failed} failed")
    return {"fired": fired, "failed": failed}
