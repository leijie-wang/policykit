from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("webapi", "0004_script_policy_relations"),
        ("policyengine", "0036_mark_historical_links"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RenameField("demoevent", "proposal", "legacy_proposal"),
                migrations.AlterField(
                    "demoevent",
                    "legacy_proposal",
                    models.ForeignKey(
                        "policyengine.Proposal",
                        models.SET_NULL,
                        null=True,
                        db_column="proposal_id",
                    ),
                ),
            ]
        )
    ]
