from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("webapi", "0002_move_agent_run"), ("policyengine", "0029_remove_pika_authoring")]
    operations = [migrations.CreateModel(
        name="PolicyAuthoringState",
        fields=[("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("data", models.JSONField(default=dict)),
                ("policy", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="authoring_state", to="policyengine.basepolicy"))],
    )]
