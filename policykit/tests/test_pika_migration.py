from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class RemovePikaMigrationTests(TransactionTestCase):
    """An installed compiled policy must outlive its authoring template."""

    def test_upgrade_preserves_executable_policies_and_script_state(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [(app, name) for app, name in latest if app not in ("policyengine", "webapi", "coding_agent")]
        before.append(("policyengine", "0028_basepolicy"))
        try:
            executor.migrate(before + [("webapi", None), ("coding_agent", None)])
            apps = executor.loader.project_state(before).apps
            community = apps.get_model("policyengine", "Community").objects.create()
            action_type = apps.get_model("policyengine", "ActionType").objects.create(codename="slackpostmessage")
            procedure = apps.get_model("policyengine", "Procedure").objects.create(name="Voting")
            template = apps.get_model("policyengine", "PolicyTemplate").objects.create(
                name="Saved authoring form", procedure=procedure,
            )
            custom_action = apps.get_model("policyengine", "CustomAction").objects.create()
            custom_action.action_types.add(action_type)
            template.custom_actions.add(custom_action)
            template.action_types.add(action_type)
            transformer = apps.get_model("policyengine", "Transformer").objects.create(name="Deadline")
            procedure.transformers.add(transformer)
            apps.get_model("policyengine", "FilterModule").objects.create(kind="Text", name="Contains")

            ContentType = apps.get_model("contenttypes", "ContentType")
            legacy = apps.get_model("policyengine", "Policy").objects.create(
                community=community, kind="platform", name="Compiled policy", policy_template=template,
                filter="return True", check="return PASSED", success="pass",
                polymorphic_ctype=ContentType.objects.get(app_label="policyengine", model="policy"),
            )
            legacy.action_types.add(action_type)
            platform = apps.get_model("policyengine", "CommunityPlatform").objects.create(
                community=community, community_name="Migration test",
            )
            action = apps.get_model("policyengine", "BaseAction").objects.create(community=platform)
            proposal = apps.get_model("policyengine", "Proposal").objects.create(
                policy=legacy, action=action, status="proposed",
            )
            variable = apps.get_model("policyengine", "PolicyVariable").objects.create(
                policy=legacy, name="threshold", value="2", type="number",
            )
            generated = apps.get_model("policyengine", "GeneratedPolicy").objects.create(
                community=community, kind="trigger", name="Script policy", script_code="def setup(ctx): pass",
                initialized=True, handler_registry={"slack.message": ["on_message"]},
                polymorphic_ctype=ContentType.objects.get(app_label="policyengine", model="generatedpolicy"),
            )
            apps.get_model("policyengine", "PolicyStoreEntry").objects.create(
                policy=generated, key="stage", value="review",
            )
            callback = apps.get_model("policyengine", "ScheduledCallback").objects.create(
                policy=generated, run_at=timezone.now(), function_name="finish", args=["report-1"],
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)

            from policyengine.models import BasePolicy, GeneratedPolicy, Policy, PolicyVariable, Proposal, ScheduledCallback

            restored = Policy.objects.get(pk=legacy.pk)
            self.assertEqual(restored.name, "Compiled policy")
            self.assertEqual(restored.community_id, community.pk)
            self.assertEqual((restored.filter, restored.check, restored.success), ("return True", "return PASSED", "pass"))
            self.assertEqual(list(restored.action_types.values_list("pk", flat=True)), [action_type.pk])
            self.assertEqual(PolicyVariable.objects.get(pk=variable.pk).value, "2")
            self.assertEqual(Proposal.objects.get(pk=proposal.pk).policy_id, legacy.pk)
            self.assertEqual(Proposal.objects.get(pk=proposal.pk).status, "proposed")
            script = GeneratedPolicy.objects.get(pk=generated.pk)
            self.assertEqual(script.script_code, "def setup(ctx): pass")
            self.assertTrue(script.initialized)
            self.assertEqual(script.handler_registry, {"slack.message": ["on_message"]})
            self.assertEqual(script.store_entries.get(key="stage").value, "review")
            self.assertEqual(ScheduledCallback.objects.get(pk=callback.pk).args, ["report-1"])
            self.assertEqual(BasePolicy.objects.count(), 2)
            tables = connection.introspection.table_names()
            for model in ("customaction", "filtermodule", "policytemplate", "procedure", "transformer"):
                self.assertNotIn(f"policyengine_{model}", tables)
        finally:
            # Restore the current schema even if fixture creation or assertions fail.
            MigrationExecutor(connection).migrate(latest)
