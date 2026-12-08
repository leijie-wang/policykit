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
            blocks.append(
                {
                    "type": "actions",
                    "elements": [self._button(vote, "open", "Rate each option", "open")],
                }
            )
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
        if vote.ballot_format == Vote.SCORE_EACH:
            # The form is its own receipt: reopening it shows every score.
            return ""
        return f"Recorded: you chose *{ballot.value}*."


    def modal(self, vote, voter):
        """A private form, one radio row per option, showing what this voter chose.

        Buttons in the channel could not do this. A vote is one message the
        whole workspace shares, so a pressed button cannot look pressed for
        one person -- rating five options meant fifteen buttons and no way to
        see your own answers. A modal is per-person by construction: it opens
        with the ballot already on record selected, and submitting replaces
        it. Rows are optional, so a partly filled form is still a ballot.
        """
        scale = vote.scale or 5
        ballot = vote.ballots.filter(voter=voter).first()
        scored = (ballot.value if ballot and isinstance(ballot.value, dict) else {}) or {}
        blocks = []
        for index, option in enumerate(vote.options):
            choices = [
                {"text": {"type": "plain_text", "text": str(score)}, "value": str(score)}
                for score in range(1, scale + 1)
            ]
            element = {
                "type": "radio_buttons",
                "action_id": "score",
                "options": choices,
            }
            if option in scored:
                current = str(scored[option])
                initial = next((c for c in choices if c["value"] == current), None)
                if initial:
                    element["initial_option"] = initial
            blocks.append(
                {
                    "type": "input",
                    "block_id": f"option.{index}",
                    "label": {"type": "plain_text", "text": option[:150]},
                    "element": element,
                    "optional": True,
                }
            )
        return {
            "type": "modal",
            "callback_id": f"{PREFIX}{vote.pk}",
            # Which vote this form belongs to, carried by Slack and read back
            # on submission; it is the voter's own id that authorises them.
            "private_metadata": str(vote.pk),
            # Slack allows 24 characters here, so the real title goes in the
            # channel message and this says what the form is.
            "title": {"type": "plain_text", "text": "Rate each option"},
            "submit": {"type": "plain_text", "text": "Save ballot"},
            "close": {"type": "plain_text", "text": "Cancel"},
            "blocks": blocks,
        }

    def open_modal(self, vote, voter, trigger_id):
        """Slack gives three seconds to use a trigger, so this does nothing else."""
        return self.slack._make_generic_api_call(
            "views.open",
            {"trigger_id": trigger_id, "view": json.dumps(self.modal(vote, voter))},
        )

    def scores_from(self, vote, values):
        """Read a submitted modal into the ballot the feature stores.

        A skipped row submits nothing for that option, which is how a partly
        filled form stays a real ballot rather than a rejected one.
        """
        scores = {}
        for index, option in enumerate(vote.options):
            chosen = (values.get(f"option.{index}", {}).get("score") or {}).get(
                "selected_option"
            )
            if not chosen:
                continue
            value = str(chosen.get("value", ""))
            if value.isdigit():
                scores[option] = int(value)
        return scores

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


def handle_submission(slack, data, actor_id):
    """A submitted ballot form. One write, one event, one message refresh.

    Slack closes the modal when this returns 200, so it has to be the whole
    answer: the ballot replaces whatever that voter had, which is what a form
    means, as against the merge-per-click a single button had to do.
    """
    view = data.get("view") or {}
    callback = str(view.get("callback_id") or "")
    if not callback.startswith(PREFIX):
        return
    try:
        vote_id = uuid.UUID(str(view.get("private_metadata")))
    except (ValueError, TypeError):
        return
    vote = Vote.objects.filter(
        pk=vote_id, platform=slack, provider=SlackVotingProvider.name
    ).first()
    if vote is None:
        return
    provider = SlackVotingProvider(slack)
    # An empty mapping is a real submission: every row was cleared, which
    # withdraws the ballot. Returning early here was what made clearing the
    # whole form keep the voter's previous scores.
    scores = provider.scores_from(vote, view.get("values") or {})
    source_id = f"vote:{vote.pk}:{actor_id}:{data.get('event_id')}"
    with transaction.atomic():
        Policy.objects.select_for_update().get(pk=vote.policy_id)
        if PolicyEvent.objects.filter(
            community=slack.community, source_id=source_id
        ).exists():
            return
        if not record_ballot(vote, actor_id, scores, replace=True):
            return
        emit_vote_event(vote, "vote.changed", actor_id=actor_id, source_id=source_id)
        vote.refresh_from_db()
        try:
            provider.update(vote)
        except Exception:
            logger.warning("Could not refresh Slack vote %s", vote.pk, exc_info=True)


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
        if action_id.endswith(".open"):
            # Opening the form is not a ballot: no event, no lock, and it must
            # happen inside Slack's three-second trigger window.
            try:
                SlackVotingProvider(slack).open_modal(
                    vote, actor_id, data.get("trigger_id")
                )
            except Exception:
                logger.warning("Could not open the ballot form", exc_info=True)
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
                # and must not depend on the policy succeeding. A scored vote
                # needs no such message -- its form reopens showing the ballot.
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
