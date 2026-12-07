"""Translate each Slack occurrence once; feature implementations stay in this integration."""
import hashlib
import json
import logging
from django.dispatch import receiver
from metagov.core.signals import platform_event_created
from metagov.plugins.slack.models import Slack
from integrations.slack.models import SlackCommunity
from policyengine.engine import receive_event

logger = logging.getLogger(__name__)


def normalize_event(event_type, data):
    value = dict(data)
    item = value.get("item", {})
    channel = value.get("channel_id") or value.get("channel") or item.get("channel")
    timestamp = value.get("message_id") or value.get("ts") or item.get("ts") or value.get("timestamp")
    if channel:
        value["channel_id"] = channel
    if timestamp:
        value.update(message_id=timestamp, timestamp=timestamp)
    if value.get("thread_ts"):
        value["thread_id"] = value["thread_ts"]
    # Say what the platform means, once, here. Slack signals "a bot wrote
    # this" by setting bot_id, or by a bot_message subtype -- both are Slack
    # trivia, and a policy that has to know them is a policy that can get
    # them wrong. The engine turns this into event.author; see events.py.
    value["is_bot"] = bool(value.get("bot_id")) or value.get("subtype") == "bot_message"
    value["scope"] = "platform"
    return value


@receiver(platform_event_created, sender=Slack)
def slack_event_receiver(sender, instance, event_type, data, initiator, **kwargs):
    if initiator.get("is_metagov_bot"):
        return
    try:
        slack = SlackCommunity.objects.get(
            team_id=instance.community_platform_id,
            community__metagov_slug=instance.community.slug,
        )
    except SlackCommunity.DoesNotExist:
        logger.warning("No SlackCommunity matches plugin %s", instance.pk)
        return
    data = normalize_event(event_type, data)
    actor = initiator.get("user_id") or ""
    if event_type == "block_actions":
        from integrations.slack.voting import handle_interaction

        handle_interaction(slack, data, actor)
    if event_type == "view_submission":
        # A modal this integration opened. Private to the owning policy, like
        # every other feature interaction: it emits vote events, not a public
        # slack.* event other policies could listen to.
        from integrations.slack.voting import handle_submission

        handle_submission(slack, data, actor)
        return
    source = (
        data.get("event_id")
        or hashlib.sha256(
            json.dumps([event_type, data, actor], sort_keys=True).encode()
        ).hexdigest()
    )
    if event_type == "block_actions":
        for index, action in enumerate(data.get("actions", [])):
            from integrations.slack.voting import PREFIX

            if action.get("action_id", "").startswith(PREFIX):
                continue  # Private feature interactions emit only owner-scoped vote events.
            receive_event(
                slack.community,
                "slack.block_actions",
                {
                    **data,
                    "actions": [action],
                    "action_id": action.get("action_id"),
                    "value": action.get("value"),
                },
                platform=slack,
                actor_id=actor,
                source_id=f"slack:{slack.pk}:{source}:{index}",
            )
    else:
        receive_event(
            slack.community,
            f"slack.{event_type}",
            data,
            platform=slack,
            actor_id=actor,
            source_id=f"slack:{slack.pk}:{source}",
        )
