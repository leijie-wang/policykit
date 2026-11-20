from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("policyengine", "0035_policyevent_owner_policy")]

    operations = [
        # Preserve existing columns and every historical relationship. Only the
        # Python field names change; new runtime code does not use these links.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RenameField("logapicall", "proposal_time", "created_at"),
                migrations.AlterField(
                    "logapicall",
                    "created_at",
                    models.DateTimeField(auto_now_add=True, db_column="proposal_time"),
                ),
                migrations.RenameField("baseaction", "data_store", "legacy_data_store"),
                migrations.AlterField(
                    "baseaction",
                    "legacy_data_store",
                    models.OneToOneField(
                        "policyengine.DataStore",
                        models.CASCADE,
                        null=True,
                        blank=True,
                        db_column="data_store_id",
                    ),
                ),
                migrations.RenameField(
                    "scheduledcallback", "proposal", "legacy_proposal"
                ),
                migrations.AlterField(
                    "scheduledcallback",
                    "legacy_proposal",
                    models.ForeignKey(
                        "policyengine.Proposal",
                        models.SET_NULL,
                        null=True,
                        blank=True,
                        db_column="proposal_id",
                    ),
                ),
            ]
        ),
    ]
