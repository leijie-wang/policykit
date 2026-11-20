"""Executed in a disposable PostgreSQL database by the migration regression test."""
import os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import django

django.setup()
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from datetime import timedelta

assert connection.settings_dict["NAME"].startswith(
    "test_"
), "Only disposable test databases are allowed"
executor = MigrationExecutor(connection)
before = [
    ("policyengine", "0028_basepolicy"),
    ("constitution", "0007_retarget_policy_fks_to_basepolicy"),
    ("django_db_logger", "0002_initial"),
]
executor.migrate(before)
apps = executor.loader.project_state(before).apps
Community = apps.get_model("policyengine", "Community")
community = Community.objects.create()
ContentType = apps.get_model("contenttypes", "ContentType")
edit_type = ContentType.objects.get_or_create(
    app_label="constitution", model="policykitchangeconstitutionpolicy"
)[0]
platform = apps.get_model("policyengine", "CommunityPlatform").objects.create(
    community=community, community_name="Migration fixture"
)
legacy = apps.get_model("policyengine", "Policy").objects.create(
    community=community,
    name="Old staged",
    kind="constitution",
    filter="return True",
    initialize="threshold = 2",
    check="return PROPOSED",
    notify="notify_members()",
    success="done()",
    fail="reject()",
)
variable = apps.get_model("policyengine", "PolicyVariable").objects.create(
    policy=legacy, name="threshold", value="2", type="number"
)
source = 'def setup(ctx):\n    ctx.on("message_posted", message)\n\ndef message(event, ctx):\n    ctx.store["count"] = 1\n'
script = apps.get_model("policyengine", "GeneratedPolicy").objects.create(
    community=community,
    name="Existing script",
    kind="platform",
    script_code=source,
    initialized=True,
    handler_registry={"message_posted": ["message"]},
)
action_type = apps.get_model("policyengine", "ActionType").objects.create(
    codename="slackpostmessage"
)
legacy.action_types.add(action_type)
script.action_types.add(action_type)
store = apps.get_model("policyengine", "PolicyStoreEntry").objects.create(
    policy=script, key="count", value=7
)
callback = apps.get_model("policyengine", "ScheduledCallback").objects.create(
    policy=script,
    run_at=timezone.now() + timedelta(days=1),
    function_name="message",
    args=[],
)
action = apps.get_model("policyengine", "BaseAction").objects.create(community=platform)
old_proposal = apps.get_model("policyengine", "Proposal").objects.create(
    policy=legacy, action=action, status="proposed"
)
script_proposal = apps.get_model("policyengine", "Proposal").objects.create(
    policy=script, action=action, status="proposed"
)
# Real historical records must survive the move out of the active models module.
Store = apps.get_model("policyengine", "DataStore")
action_data = Store.objects.create(data_store='{"action_note": "preserve me"}')
proposal_data = Store.objects.create(data_store='{"case_note": "preserve me too"}')
action.data_store = action_data
action.save()
old_proposal.data = proposal_data
old_proposal.save()
voter = apps.get_model("policyengine", "CommunityUser").objects.create(
    username="historical-voter", community=platform
)
ballots = {}
for model_name, values in (
    ("BooleanVote", {"boolean_value": True}),
    ("ChoiceVote", {"value": "retain"}),
    ("NumberVote", {"number_value": 7}),
    ("SelectVote", {"candidate": "A", "option": "first"}),
):
    row = apps.get_model("policyengine", model_name).objects.create(
        proposal=old_proposal, user=voter, **values
    )
    ballots[model_name] = (row.pk, values)
old_log = apps.get_model("django_db_logger", "EvaluationLog").objects.create(
    community=community,
    proposal=old_proposal,
    logger_name="migration",
    level=10,
    msg="Historical record",
)
edit = apps.get_model(
    "constitution", "PolicykitChangeConstitutionPolicy"
).objects.create(
    polymorphic_ctype_id=edit_type.pk,
    policy=legacy,
    community=platform,
    name="Old edit",
    filter="return True",
    check="return PASSED",
)
edit_proposal = apps.get_model("policyengine", "Proposal").objects.create(
    policy=script, action=edit, status="proposed"
)
# Exercise retirement of Pika authoring tables in the same forward chain.
apps.get_model("policyengine", "FilterModule").objects.create(
    kind="Text", name="Contains"
)
executor = MigrationExecutor(connection)
middle = [
    ("webapi", "0001_initial"),
    ("constitution", "0007_retarget_policy_fks_to_basepolicy"),
]
executor.migrate(middle)
apps = executor.loader.project_state(middle).apps
run = apps.get_model("webapi", "AgentRun").objects.create(
    community_id=community.pk,
    mode="supplied",
    policy_text="Saved run",
    status="completed",
    result={"preserved": True},
)
executor = MigrationExecutor(connection)
ready = [
    ("webapi", "0003_policyauthoringstate"),
    ("constitution", "0007_retarget_policy_fks_to_basepolicy"),
]
executor.migrate(ready)
apps = executor.loader.project_state(ready).apps
authoring = apps.get_model("webapi", "PolicyAuthoringState").objects.create(
    policy_id=script.pk, data={"messages": [{"role": "user", "text": "Saved draft"}]}
)
demo = apps.get_model("webapi", "DemoEvent").objects.create(
    community_id=community.pk,
    policy_id=script.pk,
    proposal_id=script_proposal.pk,
    event={},
    result={"status": "passed"},
)
executor = MigrationExecutor(connection)
previous = {
    "policyengine": "0035_policyevent_owner_policy",
    "django_db_logger": "0003_auto_20261119_2227",
    "webapi": "0004_script_policy_relations",
}
before_cleanup = [
    (app, previous.get(app, name)) for app, name in executor.loader.graph.leaf_nodes()
]
executor.migrate(before_cleanup)
apps = executor.loader.project_state(before_cleanup).apps
apps.get_model("policyengine", "ScheduledCallback").objects.filter(
    pk=callback.pk
).update(proposal_id=script_proposal.pk)
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
from policyengine.history.models import Proposal
from policyengine.models import (
    Policy,
    PolicyMigrationArchive,
    ScheduledCallback,
    StateEntry,
)
from constitution.models import PolicykitChangeConstitutionPolicy
from webapi.models import PolicyAuthoringState, DemoEvent
from coding_agent.models import AgentRun

new = Policy.objects.get(pk=script.pk)
assert new.script_code == source and not new.initialized and not new.is_active
assert new.handler_registry == {}
assert PolicyMigrationArchive.objects.get(
    source_model="pre_run_policy", source_pk=new.pk
).data["handler_registry"] == {"message_posted": ["message"]}
assert list(new.action_types.values_list("codename", flat=True)) == ["slackpostmessage"]
assert StateEntry.objects.get(pk=store.pk).policy_id == script.pk
assert StateEntry.objects.get(pk=store.pk).value == 7
assert ScheduledCallback.objects.get(pk=callback.pk).policy_id == script.pk
assert PolicyAuthoringState.objects.get(pk=authoring.pk).policy_id == script.pk
assert DemoEvent.objects.get(pk=demo.pk).policy_id == script.pk
assert DemoEvent.objects.get(pk=demo.pk).legacy_proposal_id == script_proposal.pk
assert (
    ScheduledCallback.objects.get(pk=callback.pk).legacy_proposal_id
    == script_proposal.pk
)
from django_db_logger.models import EvaluationLog
from policyengine.models import BaseAction
from policyengine.history import models as history

assert EvaluationLog.objects.get(pk=old_log.pk).legacy_proposal_id == old_proposal.pk
assert (
    BaseAction.objects.non_polymorphic().get(pk=action.pk).legacy_data_store.data_store
    == action_data.data_store
)
assert (
    Proposal.objects.get(pk=old_proposal.pk).data.data_store == proposal_data.data_store
)
for model_name, (pk, values) in ballots.items():
    row = getattr(history, model_name).objects.get(pk=pk)
    assert row.proposal_id == old_proposal.pk and row.user_id == voter.pk
    assert all(getattr(row, field) == value for field, value in values.items())
assert AgentRun.objects.get(pk=run.pk).result == {"preserved": True}
retired = Policy.objects.get(pk=legacy.pk)
assert not retired.is_active and not retired.initialized and retired.script_code == ""
archive = PolicyMigrationArchive.objects.get(
    source_model="policyengine.Policy", source_pk=legacy.pk
)
assert archive.data["policy"]["initialize"] == "threshold = 2"
assert archive.data["variables"][0]["value"] == "2"
assert archive.data["pending_proposals"][0]["id"] == old_proposal.pk
assert Proposal.objects.get(pk=old_proposal.pk).status == "cancelled"
assert Proposal.objects.get(pk=script_proposal.pk).status == "cancelled"
assert ScheduledCallback.objects.get(pk=callback.pk).cancelled_at is not None
assert Proposal.objects.get(pk=script_proposal.pk).dispatched_at is not None
assert Proposal.objects.get(pk=edit_proposal.pk).status == "cancelled"
assert PolicykitChangeConstitutionPolicy.objects.get(pk=edit.pk).policy_id == legacy.pk
assert (
    PolicyMigrationArchive.objects.get(
        source_model="constitution.PolicykitChangeConstitutionPolicy", source_pk=edit.pk
    ).data["check"]
    == "return PASSED"
)
assert Policy.objects.create(
    community_id=community.pk, kind="platform", name="Next"
).pk > max(legacy.pk, script.pk)
tables = set(connection.introspection.table_names())
assert (
    not {
        "policyengine_basepolicy",
        "policyengine_generatedpolicy",
        "policyengine_policyvariable",
        "policyengine_filtermodule",
    }
    & tables
)
assert not {f.name for f in Policy._meta.fields} & {
    "filter",
    "initialize",
    "check",
    "notify",
    "success",
    "fail",
    "polymorphic_ctype",
}
print(
    "Migration preserves script IDs, state, callbacks, proposals, edits, authoring and agent history; staged source is archived."
)
