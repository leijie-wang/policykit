"""The policy in README.md must actually run.

An external audit found the headline example broken: it read a vote id out of
run state that nothing had put there. It is the first code anyone reads, so it
is worth a test rather than a careful proofread -- this extracts the python
block from README.md and drives it end to end.
"""
import pathlib
import re
from unittest.mock import patch

from django.test import TestCase

from integrations.slack.models import SlackCommunity
from integrations.slack.runtime import SlackPlatformAdapter
from policyengine.engine import deliver_event, record_event
from policyengine.features.models import Vote
from policyengine.features.voting import emit_vote_event, record_ballot
from policyengine.models import Policy
from policyengine.script_runtime import install_script_policy
from tests.utils import create_slack_community_and_user

README = pathlib.Path(__file__).resolve().parents[2] / "README.md"


def readme_policy():
    blocks = re.findall(r"```python\n(.*?)```", README.read_text(), re.S)
    assert blocks, "README.md has no python block"
    return blocks[0]


class ReadmeExampleTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user(username="U1")
        self.adapter = SlackPlatformAdapter(self.slack.community)
        transport = patch.object(
            SlackCommunity,
            "_make_generic_api_call",
            side_effect=lambda method, values: {
                "channel": values.get("channel"),
                "ts": "bot-1",
            },
        )
        transport.start()
        self.addCleanup(transport.stop)

    def test_the_readme_policy_installs_votes_and_completes(self):
        policy = Policy.objects.create(
            community=self.slack.community,
            name="README example",
            kind="platform",
            script_code=readme_policy(),
            configuration={"threshold": 1},
        )
        install_script_policy(policy, platform=self.adapter)
        self.assertEqual(
            list(policy.subscriptions.filter(active=True).values_list("event_type", "handler")),
            [("slack.message", "start")],
        )

        deliver_event(
            record_event(
                self.slack.community,
                "slack.message",
                {"channel_id": "C1", "text": "pk vote"},
                actor_id=self.user.username,
            ),
            adapter=self.adapter,
            raise_errors=True,
        )
        vote = Vote.objects.get(policy=policy)
        self.assertEqual(vote.options, ["yes", "no"])

        # One ballot meets the configured threshold, so the run finishes.
        self.assertTrue(record_ballot(vote, "U2", "yes"))
        emit_vote_event(vote, "vote.changed", actor_id="U2", source_id="s1", adapter=self.adapter)

        vote.refresh_from_db()
        run = policy.runs.get()
        self.assertEqual(vote.status, "closed")
        self.assertEqual(run.status, "completed")
