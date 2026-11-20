from django.contrib.auth.models import Permission
from integrations.slack.models import SlackCommunity, SlackUser
from policyengine.models import CommunityRole

def decision_policy(decision):
    body = f'ctx.{decision}()' if decision else 'pass'
    return {"name": f"all actions {decision or 'pending'}", "initialized": True,
            "handler_registry": {"*": ["decide"]},
            "script_code": f'def setup(ctx):\n    ctx.on("*", decide)\n\ndef decide(event, ctx):\n    {body}\n'}

ALL_ACTIONS_PASS = {**decision_policy('approve'), "name": "all actions pass"}
ALL_ACTIONS_PROPOSED = decision_policy(None)
ALL_ACTIONS_FAIL = decision_policy('reject')


def create_no_platform_community():
    from constitution.models import ConstitutionCommunity

    comm = ConstitutionCommunity.objects.create(community_name="my community")
    print("it worked!")


def create_slack_community_and_user(team_id = "ABC", username="user1"):
    # create initial community
    slack_community = SlackCommunity.objects.create(community_name="slack test community", team_id=team_id)

    # create a base role with permission to propose any action
    user_group = CommunityRole.objects.create(
        role_name="fake role", community=slack_community.community, is_base_role=True
    )
    propose_perms = Permission.objects.filter(name__startswith="Can add")
    user_group.permissions.add(*propose_perms)

    # create a user
    user = SlackUser.objects.create(username=username, community=slack_community)

    return slack_community, user


def create_slack_and_discord_community():
    slack_comm, _ = create_slack_community_and_user()
    from integrations.discord.models import DiscordCommunity

    DiscordCommunity.objects.create(
        community_name="discord test community", community=slack_comm.community, team_id="123"
    )

def create_user_in_slack_community(community: SlackCommunity, username: str):
    return SlackUser.objects.create(username=username, community=community)


def installed_decision_policy(**fields):
    """An explicit configured authority, not an implicit first matching policy."""
    from policyengine.models import Policy, ActionAuthority
    from policyengine.runtime_models import default_capabilities
    from policyengine.script_runtime import install_script_policy
    from tests.test_script_runtime import FakePlatformAdapter
    fields.update(initialized=False, capabilities=default_capabilities() + ["governance.decide"])
    fields["script_code"] = fields["script_code"].replace('ctx.on("*", decide)', 'ctx.on("*", decide, where={"mode": "requested"})')
    policy = Policy.objects.create(**fields)
    install_script_policy(policy, platform=FakePlatformAdapter())
    ActionAuthority.objects.create(community=policy.community, action_type=f"{policy.kind}.*", policy=policy)
    return policy
