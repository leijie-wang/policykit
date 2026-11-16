from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("policyengine", "0030_prepare_script_policy"),
        ("constitution", "0008_script_policy_actions"),
        ("webapi", "0004_script_policy_relations"),
    ]
    operations = [
        migrations.AlterField(
            "proposal",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
                blank=True,
                editable=False,
            ),
        ),
        migrations.AlterField(
            "policystoreentry",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="store_entries",
            ),
        ),
        migrations.AlterField(
            "scheduledcallback",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="scheduled_callbacks",
            ),
        ),
        migrations.RemoveField("baseaction", "is_bundled"),
        migrations.DeleteModel("PolicyVariable"),
        migrations.DeleteModel("GeneratedPolicy"),
        migrations.DeleteModel("Policy"),
        migrations.DeleteModel("BasePolicy"),
        migrations.RenameModel("ScriptPolicy", "Policy"),
        migrations.AlterField(
            "policy",
            "action_types",
            models.ManyToManyField(
                "policyengine.ActionType", related_name="policy_set"
            ),
        ),
    ]
