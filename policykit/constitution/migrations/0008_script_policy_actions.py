from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("constitution", "0007_retarget_policy_fks_to_basepolicy"),
        ("policyengine", "0030_prepare_script_policy"),
    ]
    operations = [
        migrations.AlterField(
            "policykitchangeplatformpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitchangeconstitutionpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitchangetriggerpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitremoveplatformpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitremoveconstitutionpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitremovetriggerpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitrecoverplatformpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitrecoverconstitutionpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.AlterField(
            "policykitrecovertriggerpolicy",
            "policy",
            models.ForeignKey(
                "policyengine.ScriptPolicy",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
            ),
        ),
        migrations.RemoveField("policykitaddplatformpolicy", "filter"),
        migrations.RemoveField("policykitaddplatformpolicy", "initialize"),
        migrations.RemoveField("policykitaddplatformpolicy", "check"),
        migrations.RemoveField("policykitaddplatformpolicy", "notify"),
        migrations.RemoveField("policykitaddplatformpolicy", "success"),
        migrations.RemoveField("policykitaddplatformpolicy", "fail"),
        migrations.RemoveField("policykitaddplatformpolicy", "variables"),
        migrations.AddField(
            "policykitaddplatformpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
        migrations.RemoveField("policykitaddconstitutionpolicy", "filter"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "initialize"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "check"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "notify"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "success"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "fail"),
        migrations.RemoveField("policykitaddconstitutionpolicy", "variables"),
        migrations.AddField(
            "policykitaddconstitutionpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
        migrations.RemoveField("policykitaddtriggerpolicy", "filter"),
        migrations.RemoveField("policykitaddtriggerpolicy", "initialize"),
        migrations.RemoveField("policykitaddtriggerpolicy", "check"),
        migrations.RemoveField("policykitaddtriggerpolicy", "notify"),
        migrations.RemoveField("policykitaddtriggerpolicy", "success"),
        migrations.RemoveField("policykitaddtriggerpolicy", "fail"),
        migrations.RemoveField("policykitaddtriggerpolicy", "variables"),
        migrations.AddField(
            "policykitaddtriggerpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
        migrations.RemoveField("policykitchangeplatformpolicy", "filter"),
        migrations.RemoveField("policykitchangeplatformpolicy", "initialize"),
        migrations.RemoveField("policykitchangeplatformpolicy", "check"),
        migrations.RemoveField("policykitchangeplatformpolicy", "notify"),
        migrations.RemoveField("policykitchangeplatformpolicy", "success"),
        migrations.RemoveField("policykitchangeplatformpolicy", "fail"),
        migrations.RemoveField("policykitchangeplatformpolicy", "variables"),
        migrations.AddField(
            "policykitchangeplatformpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "filter"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "initialize"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "check"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "notify"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "success"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "fail"),
        migrations.RemoveField("policykitchangeconstitutionpolicy", "variables"),
        migrations.AddField(
            "policykitchangeconstitutionpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
        migrations.RemoveField("policykitchangetriggerpolicy", "filter"),
        migrations.RemoveField("policykitchangetriggerpolicy", "initialize"),
        migrations.RemoveField("policykitchangetriggerpolicy", "check"),
        migrations.RemoveField("policykitchangetriggerpolicy", "notify"),
        migrations.RemoveField("policykitchangetriggerpolicy", "success"),
        migrations.RemoveField("policykitchangetriggerpolicy", "fail"),
        migrations.RemoveField("policykitchangetriggerpolicy", "variables"),
        migrations.AddField(
            "policykitchangetriggerpolicy",
            "script_code",
            models.TextField(blank=True, default=""),
        ),
    ]
