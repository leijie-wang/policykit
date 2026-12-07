from __future__ import absolute_import, unicode_literals

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def clean_up_logs():
    from django_db_logger.models import EvaluationLog
    from policykit.settings import DB_MAX_LOGS_TO_KEEP

    expired_logs = EvaluationLog.objects.filter(
        pk__in=EvaluationLog.objects.all()
        .order_by("-create_datetime")
        .values_list("pk")[DB_MAX_LOGS_TO_KEEP:]
    )

    if expired_logs.exists():
        # logger.debug(f"Deleting {expired_logs.count()} EvaluationLogs")
        expired_logs.delete()


@shared_task
def trim_diagnostics():
    from django.conf import settings
    from policyengine import diagnostics

    return diagnostics.trim(settings.DIAGNOSTICS_TO_KEEP_PER_POLICY)


@shared_task
def fire_due_scheduled_callbacks(now=None, platform=None):
    """Timers are claimed once; paused/ended runs cannot execute scheduled work."""
    from django.utils import timezone
    from django.db import transaction
    from django.db.models import Q
    from policyengine import script_runtime
    from policyengine.models import ScheduledCallback, Policy

    now = now or timezone.now()
    fired, failed = 0, 0
    ids = list(
        ScheduledCallback.objects.filter(
            fired_at__isnull=True,
            cancelled_at__isnull=True,
            revision__isnull=False,
            run_at__lte=now,
            policy__is_active=True,
            policy__initialized=True,
        )
        .filter(Q(run__isnull=True) | Q(run__status="active"))
        .order_by("run_at", "pk")
        .values_list("pk", flat=True)
    )
    for pk in ids:
        with transaction.atomic():
            row = ScheduledCallback.objects.select_related(
                "policy", "revision", "run", "request"
            ).get(pk=pk)
            Policy.objects.select_for_update().get(pk=row.policy_id)
            row.refresh_from_db()
            if row.fired_at or row.cancelled_at or not row.policy.is_active:
                continue
            if row.run_id and row.run.status != "active":
                continue
            row.fired_at = timezone.now()
            row.save(update_fields=["fired_at"])
            try:
                script_runtime.run_scheduled_callback(row, platform=platform)
                fired += 1
            except Exception as exc:
                failed += 1
                row.error = f"{type(exc).__name__}: {exc}"
                row.save(update_fields=["error"])
    return {"fired": fired, "failed": failed}
