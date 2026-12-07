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
        blocks = [
            {"type": "section", "text": {"type": "plain_text", "text": vote.title}},
            {
                "type": "context",
                "elements": [{"type": "plain_text", "text": self.standing(vote)}],
            },
        ]
        if vote.status != "open":
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "plain_text", "text": "Voting closed"}],
                }
            )
        elif vote.ballot_format == Vote.SCORE_EACH:
            blocks += self._score_blocks(vote)
        else:
            # Slack allows 25 elements per action block; the contract permits at most 20.
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        self._button(vote, index, option, option)
                        for index, option in enumerate(vote.options)
                    ],
                }
            )
        return blocks

    def standing(self, vote):
        """What the CHANNEL is allowed to see right now.

        With reveal="at_close" an open vote shows turnout and nothing else, so
        nobody votes with the count in front of them; the breakdown appears
        when the vote closes, in the same message.
        """
        totals = tally(vote)
        if vote.reveal == Vote.AT_CLOSE and vote.status == "open":
            voters = vote.ballots.count()
            return f"{voters} ballot(s) cast · results when voting closes"
        return " · ".join(f"{option}: {totals[option]}" for option in vote.options)

    def confirm(self, vote, voter):
        """Tell one voter what they now have on record, and nobody else.

        chat.postEphemeral is visible to one member, in the channel where they
        clicked, and is not stored. A vote is a single channel message, so it
        cannot show each person their own selection -- without this, pressing
        a score button gives no feedback at all.
        """
        text = self.confirmation(vote, voter)
        if not text:
            return None
        return self.slack._make_generic_api_call(
            "chat.postEphemeral",
            {"channel": vote.binding["channel_id"], "user": voter, "text": text},
        )

    def confirmation(self, vote, voter):
        """What ONE voter is told they have on record, after pressing a button.

        A Slack vote is a single channel message, so it cannot show each person
        their own selection -- which is why pressing a score button used to
        give no feedback at all. This text goes back to that voter only.
        """
        ballot = vote.ballots.filter(voter=voter).first()
        if ballot is None:
            return ""
        if vote.ballot_format != Vote.SCORE_EACH:
            return f"Recorded: you chose *{ballot.value}*."
        scored = ballot.value if isinstance(ballot.value, dict) else {}
        listed = ", ".join(
            f"{option} {scored[option]}" for option in vote.options if option in scored
        )
        missing = [option for option in vote.options if option not in scored]
        return (
            f"Recorded so far: {listed}."
            + (f" Still to rate: {', '.join(missing)}." if missing else " All rated.")
        )

    def _score_blocks(self, vote):
        """One row of 1..scale buttons per option.

        A scored ballot is built one click at a time, because that is all a
        Slack button can say. The feature merges each click into the voter's
        existing ballot, so "ana: 4" then "ben: 2" is one ballot, not two.
        """
        scale = vote.scale or 5
        blocks = []
        for index, option in enumerate(vote.options):
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "plain_text", "text": option},
                }
            )
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        self._button(
                            vote,
                            f"{index}.{score}",
                            str(score),
                            f"{index}:{score}",
                        )
                        for score in range(1, scale + 1)
                    ],
                }
            )
        return blocks

    def _button(self, vote, suffix, label, value):
        return {
            "type": "button",
            "action_id": f"{PREFIX}{vote.pk}.{suffix}",
            "text": {"type": "plain_text", "text": label},
            "value": value,
        }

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


def ballot_value(vote, raw):
    """Turn one button's value into the ballot the feature stores.

    A single-choice button carries its option. A score button carries
    "<option index>:<score>", because a Slack button value is one string --
    decoded here, so the platform-independent feature never has to know how
    this platform packs two values into one.
    """
    if vote.ballot_format != Vote.SCORE_EACH or not isinstance(raw, str) or ":" not in raw:
        return raw
    index, _, score = raw.partition(":")
    if not index.isdigit() or not score.isdigit():
        return raw
    position = int(index)
    if position >= len(vote.options):
        return raw
    return {vote.options[position]: int(score)}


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
            if record_ballot(vote, actor_id, ballot_value(vote, action.get("value"))):
                provider = SlackVotingProvider(slack)
                # Tell the voter what they now have on record, before any
                # handler runs: feedback for the press is not the policy's job
                # and must not depend on the policy succeeding.
                try:
                    provider.confirm(vote, actor_id)
                except Exception:
                    logger.warning(
                        "Could not confirm the ballot to %s", actor_id, exc_info=True
                    )
                emit_vote_event(
                    vote, "vote.changed", actor_id=actor_id, source_id=source_id,
                )
                # The handler may close this vote. Render its final state, and
                # never let a display failure discard an accepted ballot/event.
                vote.refresh_from_db()
                try:
                    provider.update(vote)
                except Exception:
                    logger.warning("Could not refresh Slack vote %s", vote.pk, exc_info=True)
