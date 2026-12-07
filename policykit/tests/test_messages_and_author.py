"""The two readability changes, pinned: event.author and structured messages.

Both exist because a policy had to know platform trivia to say something
simple -- that a message came from a person, or that a decision has parts.
"""
from django.test import TestCase

from policyengine import messages
from policyengine.events import author_of, failures, validate_conditions
from policyengine.models import Policy, PolicyEvent
from policyengine.engine import record_event, deliver_event
from policyengine.script_runtime import install_script_policy
from integrations.slack.handlers import normalize_event
from integrations.slack.runtime import SlackPlatformAdapter
from tests.utils import create_slack_community_and_user
from tests.test_script_runtime import FakePlatformAdapter


class AuthorTests(TestCase):
    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = FakePlatformAdapter()

    def event(self, **data):
        return record_event(
            self.slack.community,
            "slack.message",
            {"channel_id": "C1", "text": "hello", **data},
            platform=self.slack,
            actor_id=data.pop("actor_id", "U1") if "actor_id" in data else "U1",
        )

    def test_slack_bot_signals_become_one_neutral_field(self):
        """Both of Slack's ways of saying "a bot wrote this" land in one place."""
        self.assertTrue(normalize_event("message_posted", {"bot_id": "B1"})["is_bot"])
        self.assertTrue(
            normalize_event("message_posted", {"subtype": "bot_message"})["is_bot"]
        )
        self.assertFalse(normalize_event("message_posted", {"text": "hi"})["is_bot"])

    def test_author_is_member_bot_or_system(self):
        member = record_event(
            self.slack.community, "slack.message", {"text": "hi"},
            platform=self.slack, actor_id="U1",
        )
        bot = record_event(
            self.slack.community, "slack.message", {"text": "hi", "is_bot": True},
            platform=self.slack, actor_id="U1", source_id="b",
        )
        system = record_event(
            self.slack.community, "slack.message", {"text": "hi"},
            platform=self.slack, actor_id="", source_id="s",
        )
        self.assertEqual(author_of(member), "member")
        # A bot with a user id is still a bot: "bot" wins over "member".
        self.assertEqual(author_of(bot), "bot")
        self.assertEqual(author_of(system), "system")

    def test_author_filters_and_explains_itself(self):
        bot = record_event(
            self.slack.community, "slack.message", {"text": "hi", "is_bot": True},
            platform=self.slack, actor_id="U1",
        )
        reports = failures(bot, {"author": "member"})
        self.assertEqual(reports[0]["expected"], "member")
        self.assertEqual(reports[0]["actual"], "bot")

    def test_author_is_an_accepted_filter_field(self):
        validate_conditions({"author": "member"})
        with self.assertRaisesMessage(ValueError, "path on the event"):
            validate_conditions({"nonsense": 1})

    def test_a_field_missing_its_data_prefix_is_told_what_to_write(self):
        """The one mistake the engine/platform split invites, fixed in the error."""
        with self.assertRaisesMessage(ValueError, "Did you mean 'data.channel_id'?"):
            validate_conditions({"channel_id": "C1"})

    def test_a_policy_filtering_on_author_ignores_its_own_output(self):
        policy = Policy.objects.create(
            community=self.slack.community, kind="platform", name="Echo",
            script_code=(
                'def setup(ctx):\n'
                '    ctx.on(event_type="slack.message", handler=echo,'
                ' where={"data.channel_id": "C1", "author": "member"})\n'
                'def echo(event, ctx):\n'
                '    ctx.store.increment("heard")\n'
            ),
        )
        install_script_policy(policy, platform=self.adapter)
        for index, data in enumerate(
            [{"text": "hi"}, {"text": "bot card", "is_bot": True}]
        ):
            deliver_event(
                record_event(
                    self.slack.community, "slack.message",
                    {"channel_id": "C1", **data},
                    platform=self.slack, actor_id="U1", source_id=f"e{index}",
                ),
                adapter=self.adapter,
            )
        from policyengine.state import StateStore

        self.assertEqual(StateStore(policy).get("heard"), 1)

    def test_author_is_an_indexed_equality_not_an_exists_check(self):
        """The readability win is also a performance win: this prunes in SQL."""
        from policyengine import events

        policy = Policy.objects.create(
            community=self.slack.community, kind="platform", name="Indexed",
            script_code=(
                'def setup(ctx):\n'
                '    ctx.on(event_type="slack.message", handler=note,'
                ' where={"data.channel_id": "C1", "author": "member"})\n'
                'def note(event, ctx):\n    pass\n'
            ),
        )
        install_script_policy(policy, platform=self.adapter)
        indexed = set(
            policy.subscriptions.get().exact_filters.values_list("field", flat=True)
        )
        self.assertEqual(indexed, {"data.channel_id", "author"})
        bot = record_event(
            self.slack.community, "slack.message",
            {"channel_id": "C1", "text": "x", "is_bot": True},
            platform=self.slack, actor_id="U1",
        )
        # Pruned by the database, so it never reaches matches() in Python.
        self.assertEqual(list(events.candidates(bot)), [])


class MessageBlockTests(TestCase):
    def test_the_vocabulary_accepts_what_a_decision_needs(self):
        blocks = messages.validate([
            {"type": "heading", "text": "Timer fired"},
            {"type": "text", "text": "The follow-up is due."},
            {"type": "fields", "fields": {"Requested by": "<@U1>", "Waited": "10s"}},
            {"type": "divider"},
            {"type": "note", "text": "run 1"},
        ])
        self.assertEqual([b["type"] for b in blocks],
                         ["heading", "text", "fields", "divider", "note"])

    def test_validation_names_the_block_that_is_wrong(self):
        for bad, expected in [
            ([{"type": "marquee", "text": "x"}], "block 0 has type 'marquee'"),
            ([{"type": "text"}], "block 0 needs non-empty 'text'"),
            ([{"type": "heading", "text": "ok"}, {"type": "fields", "fields": []}],
             "block 1 needs a non-empty 'fields' object"),
            ([{"type": "fields", "fields": {"k": 2}}], "block 0 fields must be text"),
            ([], "non-empty list"),
        ]:
            with self.assertRaises(messages.MessageError) as caught:
                messages.validate(bad)
            self.assertIn(expected, str(caught.exception))

    def test_none_stays_none_so_a_plain_message_is_unchanged(self):
        self.assertIsNone(messages.validate(None))

    def test_slack_rendering_is_the_only_place_block_kit_appears(self):
        rendered = SlackPlatformAdapter.render_blocks(messages.validate([
            {"type": "heading", "text": "Decided"},
            {"type": "fields", "fields": {"Result": "warn", "Votes": "2 of 2"}},
            {"type": "divider"},
            {"type": "note", "text": "case 1"},
        ]))
        self.assertEqual([b["type"] for b in rendered],
                         ["header", "section", "divider", "context"])
        self.assertEqual(
            [f["text"] for f in rendered[1]["fields"]],
            ["*Result*\nwarn", "*Votes*\n2 of 2"],
        )

    def test_blocks_reach_slack_as_json_text_not_a_python_list(self):
        """The same trap the vote payload fell into: metagov form-encodes."""
        import json
        from unittest.mock import patch
        from integrations.slack.models import SlackCommunity

        slack, _ = create_slack_community_and_user()
        calls = []

        def api(method, values):
            calls.append((method, values))
            return {"channel": values["channel"], "ts": "1"}

        with patch.object(SlackCommunity, "_make_generic_api_call", side_effect=api):
            SlackPlatformAdapter(slack.community).post_message(
                "C1", "fallback",
                blocks=messages.validate([{"type": "heading", "text": "Hi"}]),
            )
        payload = calls[-1][1]
        self.assertIsInstance(payload["blocks"], str)
        self.assertEqual(json.loads(payload["blocks"])[0]["type"], "header")
        self.assertEqual(payload["text"], "fallback")

    def test_plain_renders_blocks_for_a_transport_without_them(self):
        text = messages.plain(messages.validate([
            {"type": "heading", "text": "Decided"},
            {"type": "fields", "fields": {"Result": "warn"}},
            {"type": "divider"},
        ]))
        self.assertEqual(text, "Decided\nResult: warn")
