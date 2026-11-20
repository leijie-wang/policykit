"""Keep records, but never reinterpret an old pending decision as a runnable workflow."""
from django.db import migrations
from django.utils import timezone


def archive(apps, schema_editor):
    Policy = apps.get_model("policyengine", "Policy")
    Archive = apps.get_model("policyengine", "PolicyMigrationArchive")
    for policy in Policy.objects.all():
        Archive.objects.get_or_create(source_model="pre_run_policy", source_pk=policy.pk, defaults={"data": {
            "kind": policy.kind, "is_active": policy.is_active, "initialized": policy.initialized,
            "handler_registry": policy.handler_registry, "script_code": policy.script_code,
            "reason": "Review and reinstall against the explicit-run runtime; setup is never replayed by a migration.",
        }})
    Policy.objects.filter(kind="trigger").update(kind="platform")
    Policy.objects.update(initialized=False, is_active=False, handler_registry={})
    apps.get_model("policyengine", "ScheduledCallback").objects.filter(fired_at__isnull=True).update(cancelled_at=timezone.now())
    apps.get_model("policyengine", "Proposal").objects.filter(status="proposed").update(
        status="cancelled", evaluation_error="Archived during explicit-run migration; no platform action was executed.")


class Migration(migrations.Migration):
    dependencies = [("policyengine", "0033_auto_20261119_1851")]
    operations = [migrations.RunPython(archive, migrations.RunPython.noop)]
