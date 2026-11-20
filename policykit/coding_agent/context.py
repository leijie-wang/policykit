"""Community facts are resolved by the backend, never supplied as credentials."""
from django.conf import settings
from django.core.cache import cache
from integrations.slack.models import SlackCommunity
from integrations.slack.runtime import SlackPlatformAdapter
from policyengine.models import CommunityUser


def for_community(community, *, refresh=False):
    platforms = list(SlackCommunity.objects.filter(community=community))
    if len(platforms) != 1:
        raise ValueError(
            "Generation and installation currently require one connected Slack workspace"
        )
    slack = platforms[0]
    from webapi.demo import TEAM_ID, LocalDemoAdapter

    demo = bool(settings.POLICYKIT_LOCAL_DEMO and slack.team_id == TEAM_ID)
    key = f"authoring-channels:{community.pk}:{slack.team_id}"
    channels = None if refresh else cache.get(key)
    if channels is None:
        adapter = LocalDemoAdapter() if demo else SlackPlatformAdapter(community)
        channels = [{"id": c.id, "name": c.name} for c in adapter.get_channels()]
        cache.set(key, channels, 30)
    return {
        "name": community.community_name,
        "platform": "slack",
        "team_id": slack.team_id,
        "channels": channels,
        "roles": list(community.get_roles().values_list("role_name", flat=True)),
        "member_count": CommunityUser.objects.filter(
            community__community=community
        ).count(),
        "description": "",
        "demo": demo,
    }
