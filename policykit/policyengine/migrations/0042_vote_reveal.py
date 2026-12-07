"""When the channel sees a vote's breakdown.

Every vote so far showed a running tally, which is one of two defensible
designs and was never a choice anybody made. reveal="at_close" shows turnout
only until voting ends. Existing votes keep the behaviour they had.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("policyengine", "0041_named_filter_operators")]

    operations = [
        migrations.AddField(
            model_name="vote",
            name="reveal",
            field=models.CharField(
                choices=[("live", "live"), ("at_close", "at_close")],
                default="live",
                max_length=20,
            ),
        )
    ]
