from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("webapi", "0003_policyauthoringstate"),
        ("policyengine", "0030_prepare_script_policy"),
    ]
    operations = [
        migrations.AlterField(
            "policyauthoringstate",
            "policy",
            models.OneToOneField(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="authoring_state",
            ),
        ),
        migrations.AlterField(
            "demoevent",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
    ]
