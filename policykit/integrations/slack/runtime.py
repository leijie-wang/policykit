"""Slack implementation of the script runtime platform interface."""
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

    def post_message(self, target_id, text):
        # chat.postMessage takes a user id in `channel` and delivers a DM, so one
        # call covers both "post to a channel" and "DM a user" -- which is why
        # this goes through _make_generic_api_call() rather than
        # SlackCommunity.post_message(), whose post_type/users signature is
        # built around a Proposal a script doesn't have.
        #
        # _make_generic_api_call() itself is what records the call via
        # LogAPICall: is_policykit_action() matches incoming Slack events
        # against recent LogAPICalls by text, which is what stops a message
        # this policy just posted from coming back as an event and
        # re-triggering it.
        response = (
            self.slack._make_generic_api_call(
                "chat.postMessage", {"channel": target_id, "text": text}
            )
            or {}
        )
        return response.get("ts")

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
