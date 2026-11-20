from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("django_db_logger", "0003_auto_20261119_2227"),
        ("policyengine", "0036_mark_historical_links"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RenameField("evaluationlog", "proposal", "legacy_proposal"),
                migrations.AlterField(
                    "evaluationlog",
                    "legacy_proposal",
                    models.ForeignKey(
                        "policyengine.Proposal",
                        models.SET_NULL,
                        blank=True,
                        null=True,
                        db_column="proposal_id",
                    ),
                ),
            ]
        )
    ]
