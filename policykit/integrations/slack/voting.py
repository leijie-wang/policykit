"""PolicyKit's Slack voting feature. Metagov only transports API calls/events."""
import json
import logging
import uuid
from django.db import transaction
from policyengine.models import Policy, PolicyEvent
from policyengine.features.models import Vote
from policyengine.features.voting import (
    VotingProvider,
    tally,
    record_ballot,
    emit_vote_event,
)

PREFIX = "policykit.vote."
logger = logging.getLogger(__name__)


class SlackVotingProvider(VotingProvider):
    name = "slack.buttons"

    def __init__(self, slack):
        self.slack = slack

    def blocks(self, vote):
        counts = tally(vote)
        blocks = [
            {"type": "section", "text": {"type": "plain_text", "text": vote.title}}
        ]
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "plain_text",
                        "text": " · ".join(
                            f"{option}: {counts[option]}" for option in vote.options
                        ),
                    }
                ],
            }
        )
        if vote.status == "open":
            # Slack allows 25 elements per action block; the contract permits at most 20.
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "action_id": PREFIX + str(vote.pk) + "." + str(index),
                            "text": {"type": "plain_text", "text": option},
                            "value": option,
                        }
                        for index, option in enumerate(vote.options)
                    ],
                }
            )
        else:
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "plain_text", "text": "Voting closed"}],
                }
            )
        return blocks

    def open(self, vote, target):
        result = self.slack._make_generic_api_call(
            "chat.postMessage",
            {
                "channel": target,
                "text": vote.title,
                # Metagov form-encodes the payload, so blocks must be a JSON
                # string -- a bare list reaches Slack as a Python repr.
                "blocks": json.dumps(self.blocks(vote)),
            },
        )
        if not result or not result.get("ts"):
            raise ValueError("Slack did not return a message ID for the vote")
        return {"channel_id": result.get("channel", target), "message_id": result["ts"]}

    def update(self, vote):
        self.slack._make_generic_api_call(
            "chat.update",
            {
                "channel": vote.binding["channel_id"],
                "ts": vote.binding["message_id"],
                "text": vote.title,
                "blocks": json.dumps(self.blocks(vote)),
            },
        )


def handle_interaction(slack, data, actor_id):
    """Validate owner, workspace, channel and message before interpreting a button."""
    for action in data.get("actions", []):
        action_id = action.get("action_id", "")
        if not action_id.startswith(PREFIX):
            continue
        try:
            vote_id = uuid.UUID(action_id[len(PREFIX) :].split(".")[0])
        except (ValueError, TypeError):
            continue
        vote = Vote.objects.filter(
            pk=vote_id, platform=slack, provider=SlackVotingProvider.name
        ).first()
        if vote is None or vote.binding != {
            "channel_id": data.get("channel_id"),
            "message_id": data.get("message_id"),
        }:
            continue
        occurrence = action.get("action_ts") or data.get("event_id")
        source_id = f"vote:{vote.pk}:{actor_id}:{occurrence}" if occurrence else ""
        with transaction.atomic():
            # A retried old click must not undo the voter's newer choice. Keep
            # ballot mutation and its event receipt under the same owner lock.
            Policy.objects.select_for_update().get(pk=vote.policy_id)
            if source_id and PolicyEvent.objects.filter(
                community=slack.community, source_id=source_id
            ).exists():
                continue
            if record_ballot(vote, actor_id, action.get("value")):
                emit_vote_event(
                    vote, "vote.changed", actor_id=actor_id, source_id=source_id,
                )
                # The handler may close this vote. Render its final state, and
                # never let a display failure discard an accepted ballot/event.
                vote.refresh_from_db()
                try:
                    SlackVotingProvider(slack).update(vote)
                except Exception:
                    logger.warning("Could not refresh Slack vote %s", vote.pk, exc_info=True)
