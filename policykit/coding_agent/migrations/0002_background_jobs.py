from django.db import migrations, models


def move_history(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    ContentType.objects.filter(app_label="webapi", model="agentrun").update(
        app_label="coding_agent"
    )
    # Old in-memory service jobs have no durable script/scenarios to resume.
    Run = apps.get_model("coding_agent", "AgentRun")
    Run.objects.filter(status__in=["queued", "running"]).update(
        status="failed",
        result={
            "status": "failed",
            "error": "This run predates the Django job queue. Submit it again.",
        },
    )


def restore_content_type(apps, schema_editor):
    apps.get_model("contenttypes", "ContentType").objects.filter(
        app_label="coding_agent", model="agentrun"
    ).update(app_label="webapi")


class Migration(migrations.Migration):
    dependencies = [
        ("coding_agent", "0001_move_agent_run"),
        ("webapi", "0002_move_agent_run"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]
    operations = [
        migrations.AddField(
            "agentrun", "script_code", models.TextField(blank=True, default="")
        ),
        migrations.AddField("agentrun", "scenarios", models.JSONField(default=list)),
        migrations.AddField("agentrun", "started_at", models.DateTimeField(null=True)),
        migrations.RemoveField("agentrun", "upstream_id"),
        migrations.RunPython(move_history, restore_content_type),
    ]
