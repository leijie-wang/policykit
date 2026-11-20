from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from integrations.slack.models import SlackCommunity, SlackUser
from policyengine.models import ActionType, CommunityDoc, CommunityRole, Policy
from policyengine.script_runtime import install_script_policy
from webapi.demo import LocalDemoAdapter, SAMPLE_POLICIES, TEAM_ID, USERNAME, replay_event, require_demo


class Command(BaseCommand):
    help = "Create the isolated local demo community and executable sample policies (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        require_demo()
        platform, _ = SlackCommunity.objects.get_or_create(
            team_id=TEAM_ID, defaults={"community_name": "PolicyKit Playground"}
        )
        community = platform.community
        user, _ = SlackUser.objects.get_or_create(
            username=USERNAME, community=platform,
            defaults={"readable_name": "Demo administrator", "is_community_admin": True},
        )
        user.set_unusable_password()
        user.save()
        role, _ = CommunityRole.objects.get_or_create(
            community=community, is_base_role=True, defaults={"role_name": "Community member"}
        )
        role.permissions.add(*Permission.objects.filter(codename__startswith="add_"))
        role.user_set.add(user)
        for username, name in (("demo-alex", "Alex"), ("demo-sam", "Sam")):
            member, _ = SlackUser.objects.get_or_create(username=username, community=platform,
                                                       defaults={"readable_name": name})
            role.user_set.add(member)
        constitution, created = Policy.objects.get_or_create(
            community=community, kind="constitution", name="Local community changes",
            defaults={"description": "Allow proposed community changes in this local demo.",
                      "script_code": 'def setup(ctx):\n    ctx.on("*", decide, where={"mode": "requested"})\n\ndef decide(event, ctx):\n    ctx.approve()\n'},
        )
        if created or not constitution.initialized:
            from policyengine.runtime_models import default_capabilities
            from policyengine.models import ActionAuthority
            constitution.capabilities = default_capabilities() + ["governance.decide"]
            constitution.is_active = True
            constitution.save()
            ActionAuthority.objects.update_or_create(community=community, action_type="constitution.*", defaults={"policy": constitution})
            install_script_policy(constitution, platform=LocalDemoAdapter())
        CommunityDoc.objects.get_or_create(
            community=community, name="Welcome to the playground",
            defaults={"text": "Try a sample policy, replay a message, or test a script in the workbench. This community has no live platform connection."},
        )
        for sample in SAMPLE_POLICIES:
            policy, created = Policy.objects.get_or_create(
                community=community, name=sample["name"],
                defaults={**sample, "kind": "platform"},
            )
            if created or not policy.initialized:
                policy.script_code = sample["script_code"]
                policy.is_active = True
                policy.save()
                install_script_policy(policy, platform=LocalDemoAdapter())
                action_type, _ = ActionType.objects.get_or_create(codename="webhooktriggeraction")
                policy.action_types.add(action_type)
            if created:
                message = "spam promotion" if sample["name"] == "Message review" else "report: an example issue"
                replay_event(user, policy, message)
        self.stdout.write(self.style.SUCCESS("Local demo ready: 3 members and 3 executable policies."))
