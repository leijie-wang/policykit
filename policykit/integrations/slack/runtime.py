"""Slack implementation of the script runtime platform interface."""
import json
import re

from policyengine.script_runtime import PlatformAdapter, PolicyScriptError, _namespace


class SlackPlatformAdapter(PlatformAdapter):
    """
    Real adapter, backed by this community's SlackCommunity. Translates
    between ctx methods and SlackCommunity's own methods -- it does not
    reimplement Slack API calls itself. Where SlackCommunity doesn't already
    expose what a ctx method needs (reactions.get has no wrapper of its own,
    and post_message's signature is proposal-shaped, not a bare target+text),
    this goes through SlackCommunity._make_generic_api_call() -- the same
    LogAPICall-wrapped call SlackCommunity's own methods use internally -- so
    there's exactly one place that makes a raw Slack call, not two.
    """

    platform = "slack"

    @classmethod
    def action_events(cls):
        return {
            "slackpostmessage": "message_posted",
            "slackjoinconversation": "member_joined_channel",
        }

    @classmethod
    def event_specs(cls):
        return [
            {
                "type": "slack.message",
                "data_fields": [
                    "text",
                    "channel_id",
                    "message_id",
                    "thread_id",
                    "timestamp",
                ],
            },
            {"type": "slack.member_joined_channel", "data_fields": ["channel_id"]},
            {
                "type": "slack.reaction_added",
                "data_fields": ["channel_id", "message_id", "reaction"],
            },
            {
                "type": "slack.reaction_removed",
                "data_fields": ["channel_id", "message_id", "reaction"],
            },
            {
                "type": "slack.block_actions",
                "data_fields": [
                    "channel_id",
                    "message_id",
                    "action_id",
                    "value",
                    "actions",
                ],
            },
        ]

    def __init__(self, community, platform=None):
        self.community = community
        self._selected_platform = platform

    @property
    def slack(self):
        from integrations.slack.models import SlackCommunity

        choices = SlackCommunity.objects.filter(community=self.community)
        if self._selected_platform:
            choices = choices.filter(pk=self._selected_platform.pk)
        if choices.count() > 1:
            raise PolicyScriptError("Select a Slack workspace explicitly")
        slack = choices.first()
        if slack is None:
            raise PolicyScriptError(
                f"No SlackCommunity configured for community {self.community.pk}"
            )
        return slack

    def get_channels(self):
        return [
            _namespace(c, id=c.get("id"), name=c.get("name"))
            for c in self.slack.get_conversations()
        ]

    def get_user(self, user_id):
        from policyengine.models import CommunityUser

        user = CommunityUser.objects.filter(
            community__community=self.community, username=user_id
        ).first()
        if user is None:
            return None
        # Scripts check `r.lower() in {...}` against .roles, so hand back role
        # NAMES, not the CommunityRole objects get_roles() returns.
        return _namespace(
            user, id=user.username, roles=[r.role_name for r in user.get_roles()]
        )

    def get_message_reactions(self, channel_id, timestamp):
        response = (
            self.slack._make_generic_api_call(
                "reactions.get", {"channel": channel_id, "timestamp": str(timestamp)}
            )
            or {}
        )
        message = response.get("message") or {}
        return [
            {"name": r.get("name"), "count": r.get("count", 0)}
            for r in message.get("reactions", [])
        ]

    BLOCK_RENDERERS = {
        "heading": lambda b: {
            "type": "header",
            "text": {"type": "plain_text", "text": b["text"][:150]},
        },
        "text": lambda b: {
            "type": "section",
            "text": {"type": "mrkdwn", "text": b["text"]},
        },
        "fields": lambda b: {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*{label}*\n{value}"}
                for label, value in b["fields"].items()
            ],
        },
        "divider": lambda b: {"type": "divider"},
        "note": lambda b: {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": b["text"]}],
        },
    }

    @classmethod
    def render_blocks(cls, blocks):
        """Neutral blocks to Block Kit. The only place Slack's format appears."""
        return [cls.BLOCK_RENDERERS[block["type"]](block) for block in blocks]

    def post_message(self, target_id, text, blocks=None, thread_id=None):
        # Slack accepts a channel ID or a user ID here, so this operation
        # supports both channel messages and direct messages.
        #
        # NOTE: nothing here stops this message from coming back as an event.
        # Slack will deliver it, and the engine will offer it to every matching
        # subscription -- including the policy that just posted it. A script
        # must reject its own output itself, by checking event.data["bot_id"].
        # Omitting that check is an infinite loop. (The retired staged engine
        # guessed at this by matching LogAPICall text within 2 seconds.)
        payload = {"channel": target_id, "text": text}
        if thread_id:
            payload["thread_ts"] = str(thread_id)
        if blocks:
            # Metagov form-encodes the call, so this must already be JSON text
            # -- a bare list reaches Slack as a Python repr. Same trap the vote
            # payload fell into.
            payload["blocks"] = json.dumps(self.render_blocks(blocks))
        response = self.slack._make_generic_api_call("chat.postMessage", payload) or {}
        return response.get("ts")

    CHANNEL_NAME = re.compile(r"^[a-z0-9_-]{1,80}$")

    def create_channel(self, name, members=(), private=True):
        """conversations.create, then one invite for everybody named.

        Slack's naming rules are strict and its error for breaking them
        ("invalid_name_specials") does not say which character was wrong, so
        check here and say so in terms the script's author can act on.
        """
        if not self.CHANNEL_NAME.match(name):
            raise PolicyScriptError(
                f"Slack channel names are 1-80 characters of lowercase letters, "
                f"digits, hyphens and underscores; got {name!r}"
            )
        response = (
            self.slack._make_generic_api_call(
                "conversations.create",
                {"name": name, "is_private": "true" if private else "false"},
            )
            or {}
        )
        channel = response.get("channel") or {}
        channel_id = channel.get("id")
        if not channel_id:
            raise PolicyScriptError(f"Slack did not return a channel for {name!r}")
        people = [u for u in dict.fromkeys(members) if u]
        if people:
            # One call for all of them: Slack reports already_in_channel as an
            # error for the whole batch, so the policy's own bot is excluded by
            # the caller, not here.
            self.slack._make_generic_api_call(
                "conversations.invite",
                {"channel": channel_id, "users": ",".join(people)},
            )
        return {"id": channel_id, "name": channel.get("name", name)}

    def count_members(self):
        # Every non-bot member of the workspace, from Slack itself
        return len(self.slack.get_real_users())

    @classmethod
    def action_classes(cls):
        from policyengine.utils import get_action_classes

        return {c._meta.model_name: c for c in get_action_classes("slack") if c.ACTION}

    def execute_action(self, action):
        # Attaches slack community and runs legacy actions
        slack = self.slack
        action.community = slack
        slack._execute_platform_action(action)

    @property
    def community_platform(self):
        return self.slack

    def voting_provider(self):
        from integrations.slack.voting import SlackVotingProvider

        return SlackVotingProvider(self.slack)
