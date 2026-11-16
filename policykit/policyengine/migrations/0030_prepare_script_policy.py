"""Copy both historical policy tables into one script model without changing IDs."""
import json
from django.core.serializers.json import DjangoJSONEncoder
from django.core.management.color import no_style
from django.db import migrations, models
import django.db.models.deletion


def copy_policies(apps, schema_editor):
    db = schema_editor.connection.alias
    Base = apps.get_model("policyengine", "BasePolicy")
    Staged = apps.get_model("policyengine", "Policy")
    Generated = apps.get_model("policyengine", "GeneratedPolicy")
    Script = apps.get_model("policyengine", "ScriptPolicy")
    Archive = apps.get_model("policyengine", "PolicyMigrationArchive")
    Proposal = apps.get_model("policyengine", "Proposal")
    scripts = {p.pk: p for p in Generated.objects.using(db).all()}
    for base in Base.objects.using(db).all():
        source = scripts.get(base.pk)
        policy = Script.objects.using(db).create(
            id=base.pk,
            kind=base.kind,
            community_id=base.community_id,
            name=base.name,
            description=base.description,
            is_active=base.is_active if source else False,
            script_code=source.script_code if source else "",
            initialized=source.initialized if source else False,
            handler_registry=source.handler_registry if source else {},
        )
        Script.objects.using(db).filter(pk=base.pk).update(modified_at=base.modified_at)
        policy.action_types.set(
            base.action_types.using(db).values_list("pk", flat=True)
        )
        if not source:
            staged = Staged.objects.using(db).filter(pk=base.pk).values().first()
            variables = (
                apps.get_model("policyengine", "PolicyVariable")
                .objects.using(db)
                .filter(policy_id=base.pk)
            )
            payload = {
                "policy": staged
                or Base.objects.using(db).filter(pk=base.pk).values().get(),
                "variables": list(variables.values()),
                "action_types": list(
                    base.action_types.using(db).values_list("codename", flat=True)
                ),
                "bundled_policy_ids": list(
                    Staged.objects.using(db)
                    .get(pk=base.pk)
                    .bundled_policies.using(db)
                    .values_list("pk", flat=True)
                )
                if staged
                else [],
                "pending_proposals": list(
                    Proposal.objects.using(db)
                    .filter(policy_id=base.pk, status="proposed")
                    .values("id", "status")
                ),
            }
            Archive.objects.using(db).create(
                source_model="policyengine.Policy",
                source_pk=base.pk,
                data=json.loads(json.dumps(payload, cls=DjangoJSONEncoder)),
            )
            Proposal.objects.using(db).filter(
                policy_id=base.pk, status="proposed"
            ).update(
                status="cancelled",
                evaluation_error="Staged policy retired; source preserved in PolicyMigrationArchive.",
            )
    # Existing events have already been delivered. Migration must never replay them.
    from django.db.models import F

    Proposal.objects.using(db).update(dispatched_at=F("proposal_time"))
    for name in (
        "PolicykitAddPlatformPolicy",
        "PolicykitAddConstitutionPolicy",
        "PolicykitAddTriggerPolicy",
        "PolicykitChangePlatformPolicy",
        "PolicykitChangeConstitutionPolicy",
        "PolicykitChangeTriggerPolicy",
    ):
        Model = apps.get_model("constitution", name)
        for action in Model.objects.using(db).all():
            payload = Model.objects.using(db).filter(pk=action.pk).values().get()
            payload["action_types"] = list(
                action.action_types.using(db).values_list("codename", flat=True)
            )
            Archive.objects.using(db).create(
                source_model="constitution." + name,
                source_pk=action.pk,
                data=json.loads(json.dumps(payload, cls=DjangoJSONEncoder)),
            )
            Proposal.objects.using(db).filter(
                action_id=action.pk, status="proposed"
            ).update(
                status="cancelled",
                evaluation_error="Staged policy edit retired; resubmit a complete script.",
            )
    for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [Script]):
        schema_editor.execute(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("policyengine", "0029_remove_pika_authoring"),
        ("constitution", "0007_retarget_policy_fks_to_basepolicy"),
        ("webapi", "0003_policyauthoringstate"),
    ]
    operations = [
        migrations.CreateModel(
            name="ScriptPolicy",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("platform", "platform"),
                            ("constitution", "constitution"),
                            ("trigger", "trigger"),
                        ],
                        max_length=30,
                    ),
                ),
                ("name", models.CharField(max_length=100)),
                ("description", models.TextField(null=True, blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("modified_at", models.DateTimeField(auto_now=True)),
                ("script_code", models.TextField(blank=True, default="")),
                ("initialized", models.BooleanField(default=False)),
                ("handler_registry", models.JSONField(default=dict, blank=True)),
                (
                    "community",
                    models.ForeignKey(
                        "policyengine.Community",
                        on_delete=django.db.models.deletion.CASCADE,
                        null=True,
                    ),
                ),
                (
                    "action_types",
                    models.ManyToManyField("policyengine.ActionType", related_name="+"),
                ),
            ],
        ),
        migrations.CreateModel(
            name="PolicyMigrationArchive",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("source_model", models.CharField(max_length=100)),
                ("source_pk", models.PositiveIntegerField()),
                ("data", models.JSONField(default=dict)),
            ],
            options={"unique_together": {("source_model", "source_pk")}},
        ),
        migrations.AddField(
            "proposal", "dispatched_at", models.DateTimeField(null=True, blank=True)
        ),
        migrations.AddField(
            "proposal", "evaluation_error", models.TextField(blank=True, default="")
        ),
        migrations.AlterField(
            "proposal",
            "status",
            models.CharField(
                max_length=10,
                choices=[
                    ("proposed", "proposed"),
                    ("failed", "failed"),
                    ("passed", "passed"),
                    ("cancelled", "cancelled"),
                    ("error", "error"),
                ],
            ),
        ),
        migrations.AddField(
            "scheduledcallback",
            "proposal",
            models.ForeignKey(
                "policyengine.Proposal",
                on_delete=django.db.models.deletion.SET_NULL,
                null=True,
                blank=True,
            ),
        ),
        # Intentionally irreversible: rollback requires a database backup, never silent source/data loss.
        migrations.RunPython(copy_policies),
    ]
