"""Delete pruning rows belonging to subscriptions that were already retired.

events.retire() now removes them as a subscription is retired, but every
install before this left a generation behind: 146 rows for 14 that could
still match anything, on the workspace this was written against.
"""
from django.db import migrations


def drop(apps, schema_editor):
    apps.get_model("policyengine", "SubscriptionFilter").objects.filter(
        subscription__active=False
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("policyengine", "0044_retire_handler_registry")]
    operations = [migrations.RunPython(drop, migrations.RunPython.noop)]
