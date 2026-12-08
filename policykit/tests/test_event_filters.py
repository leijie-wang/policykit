"""Filter semantics, and the invariant that database pruning stays conservative."""
import itertools
from unittest.mock import patch

from django.test import TestCase

from integrations.slack.models import SlackCommunity
from integrations.slack.runtime import SlackPlatformAdapter
from policyengine import events
from policyengine.engine import record_event
from policyengine.models import Policy, SubscriptionFilter
from policyengine.runtime_context import PolicyRuntimeContext
from policyengine.runtime_models import EventDelivery, EventSubscription
from policyengine.script_runtime import install_script_policy
from tests.utils import create_slack_community_and_user


def fake_event(data=None, actor_id="U1", mode="observed"):
    """Enough of an event for matches(); no database row needed."""
    from types import SimpleNamespace

    return SimpleNamespace(
        data=data if data is not None else {},
        actor_id=actor_id,
        mode=mode,
        platform_id=None,
        event_type="slack.message",
    )


class FilterSemanticsTests(TestCase):
    def assertMatch(self, conditions, data, expected, **kwargs):
        events.validate_conditions(conditions)
        self.assertIs(
            events.matches(fake_event(data, **kwargs), conditions),
            expected,
            f"{conditions} against {data}",
        )

    def test_an_unknown_operator_fails_its_condition_rather_than_passing(self):
        """A filter nobody can evaluate must not become a filter that matches all.

        validate_conditions refuses an unknown operator at registration, so
        this is about stored JSON: conditions written by an older engine, or
        hand-edited. Before, the matching chain simply had no branch for them
        and fell through to "nothing rejected it", which is fail-open on the
        one code path that decides whether a policy runs.
        """
        stale = {"data.text": {"iprefix": "pk vote"}}
        with self.assertRaises(ValueError):
            events.validate_conditions(stale)
        self.assertIs(events.matches(fake_event({"text": "pk vote"}), stale), False)
        self.assertEqual(
            events.failures(fake_event({"text": "pk vote"}), stale)[0]["operator"],
            "iprefix",
        )

    def test_equality_is_type_strict(self):
        self.assertMatch({"data.n": 1}, {"n": 1}, True)
        self.assertMatch({"data.n": 1}, {"n": 1.0}, False)
        self.assertMatch({"data.n": 1}, {"n": "1"}, False)
        self.assertMatch({"data.n": 1}, {"n": True}, False)
        self.assertMatch({"data.flag": True}, {"flag": 1}, False)
        self.assertMatch({"data.missing": None}, {}, False)

    def test_nested_paths_and_absent_fields(self):
        self.assertMatch({"data.a.b": "x"}, {"a": {"b": "x"}}, True)
        self.assertMatch({"data.a.b": "x"}, {"a": {}}, False)
        self.assertMatch({"data.a.b": "x"}, {"a": "not a dict"}, False)

    def test_in(self):
        self.assertMatch({"data.c": {"one_of": ["a", "b"]}}, {"c": "b"}, True)
        self.assertMatch({"data.c": {"one_of": ["a", "b"]}}, {"c": "z"}, False)
        self.assertMatch({"data.c": {"one_of": [1]}}, {"c": True}, False)
        self.assertMatch({"data.c": {"one_of": ["a"]}}, {}, False)

    def test_prefix_and_contains(self):
        self.assertMatch({"data.t": {"starts_with": "report:"}}, {"t": "report: x"}, True)
        self.assertMatch({"data.t": {"starts_with": "report:"}}, {"t": "a report:"}, False)
        # Case-sensitive on purpose: routing does not silently fold case.
        self.assertMatch({"data.t": {"starts_with": "report:"}}, {"t": "Report: x"}, False)
        self.assertMatch({"data.t": {"contains": "@here"}}, {"t": "hi @here!"}, True)
        self.assertMatch({"data.t": {"contains": "@here"}}, {"t": "hi"}, False)
        # A non-string value never matches a text operator.
        self.assertMatch({"data.t": {"starts_with": "1"}}, {"t": 123}, False)

    def test_case_insensitive_text_operators(self):
        self.assertMatch({"data.t": {"starts_with_any_case": "pk ping"}}, {"t": "PK Ping"}, True)
        self.assertMatch({"data.t": {"starts_with_any_case": "pk ping"}}, {"t": "pk pong"}, False)
        self.assertMatch({"data.t": {"contains_any_case": "@HERE"}}, {"t": "hi @here"}, True)
        self.assertMatch({"data.t": {"contains_any_case": "@here"}}, {"t": "hi"}, False)
        self.assertMatch({"data.t": {"starts_with_any_case": "a"}}, {"t": 1}, False)

    def test_exists(self):
        self.assertMatch({"data.bot_id": {"exists": False}}, {"text": "hi"}, True)
        self.assertMatch({"data.bot_id": {"exists": False}}, {"bot_id": "B1"}, False)
        self.assertMatch({"data.bot_id": {"exists": True}}, {"bot_id": "B1"}, True)
        # exists is about presence, so a null value is still present.
        self.assertMatch({"data.x": {"exists": True}}, {"x": None}, True)

    def test_not(self):
        self.assertMatch({"data.sub": {"is_not": "bot_message"}}, {"sub": "x"}, True)
        self.assertMatch({"data.sub": {"is_not": "bot_message"}}, {"sub": "bot_message"}, False)
        self.assertMatch({"data.sub": {"is_not": ["a", "b"]}}, {"sub": "c"}, True)
        self.assertMatch({"data.sub": {"is_not": ["a", "b"]}}, {"sub": "a"}, False)
        # `not` still requires the field to be present; use exists for absence.
        self.assertMatch({"data.sub": {"is_not": "a"}}, {}, False)

    def test_top_level_fields(self):
        self.assertMatch({"actor_id": "U1"}, {}, True)
        self.assertMatch({"actor_id": "U2"}, {}, False)
        self.assertMatch({"mode": {"one_of": ["observed", "requested"]}}, {}, True)

    def test_rejected_filters(self):
        for bad in [
            {"data.t": {"regex": ".*"}},
            {"data.t": {"gt": 3}},
            {"data.t": {"starts_with": "a", "contains": "b"}},
            {"data.t": {"exists": "yes"}},
            {"data.t": {"starts_with": ""}},
            {"data.t": {"starts_with": "x" * 256}},
            {"data.t": {"one_of": "notalist"}},
            {"data.t": {"is_not": {"nested": 1}}},
            {"data.t": [1, 2]},
            {"data._secret": "x"},
            {"other": "x"},
        ]:
            with self.assertRaises(ValueError, msg=f"accepted {bad}"):
                events.validate_conditions(bad)


class PruningStaysConservativeTests(TestCase):
    """The database pass may be loose; it must never be wrong.

    Every combination below is evaluated twice: by matches(), which defines the
    semantics, and by the indexed pruning in candidates(). A subscription that
    matches() accepts must always survive pruning.
    """

    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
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
        self.policy = Policy.objects.create(
            community=self.slack.community,
            name="Filters",
            kind="platform",
            script_code="def setup(ctx):\n    pass\ndef h(event, ctx):\n    pass\n",
        )
        install_script_policy(self.policy, platform=self.adapter)

    def subscribe(self, conditions):
        return events.register(
            self.policy,
            self.policy.active_revision,
            None,
            "slack.message",
            "h",
            conditions,
        )

    def test_pruning_never_drops_a_real_match(self):
        filters = [
            {"data.channel_id": "C1"},
            {"data.channel_id": "C2"},
            {"data.channel_id": "C1", "actor_id": "U1"},
            {"data.channel_id": {"one_of": ["C1", "C9"]}},
            {"data.text": {"starts_with": "report:"}},
            {"data.bot_id": {"exists": False}},
            {"data.channel_id": "C1", "data.text": {"starts_with": "pk "}},
            {"data.n": 1},
            # At and past the index's depth. event_pairs only walks
            # INDEX_DEPTH levels, so anything deeper must not be indexed --
            # candidates() excludes on index rows and an exclusion is final.
            {"data.a.b.c": "deep"},
            {"data.a.b.c.d": "deeper"},
            {"data.a.b.c.d.e": "deepest"},
            {},
        ]
        by_id = {self.subscribe(f): f for f in filters}

        payloads = [
            {"channel_id": "C1", "text": "report: broken"},
            {"channel_id": "C2", "text": "pk ping"},
            {"channel_id": "C1", "text": "pk ping", "bot_id": "B1"},
            {"channel_id": "C3", "n": 1},
            {"channel_id": "C1", "n": 1.0},
            {"a": {"b": {"c": "deep"}}},
            {"a": {"b": {"c": {"d": "deeper"}}}},
            {"a": {"b": {"c": {"d": {"e": "deepest"}}}}},
            {},
        ]
        for payload, actor in itertools.product(payloads, ["U1", "U2"]):
            event = record_event(
                self.slack.community,
                "slack.message",
                payload,
                actor_id=actor,
            )
            survived = {str(row.pk) for row in events.candidates(event)}
            for sub_id, conditions in by_id.items():
                if events.matches(event, conditions):
                    self.assertIn(
                        sub_id,
                        survived,
                        f"pruning dropped {conditions} for {payload} / {actor}",
                    )

    def test_pruning_actually_reduces_the_candidate_set(self):
        for channel in [f"C{n}" for n in range(12)]:
            self.subscribe({"data.channel_id": channel})
        event = record_event(
            self.slack.community, "slack.message", {"channel_id": "C7"}, actor_id="U1"
        )
        self.assertEqual(len(list(events.candidates(event))), 1)

    def test_only_indexable_equality_reaches_the_index(self):
        """What is not indexed simply is not pruned, which stays correct."""
        self.subscribe({"data.channel_id": "C1"})
        self.assertEqual(
            set(SubscriptionFilter.objects.values_list("field", "value")),
            {("data.channel_id", '"C1"')},
        )
        # An operator is not equality, so it indexes nothing and is left to
        # matches(); the subscription must still receive its events.
        text_only = self.subscribe({"data.text": {"starts_with": "x"}})
        self.assertFalse(
            SubscriptionFilter.objects.filter(
                subscription_id=text_only, field="data.text"
            ).exists()
        )
        event = record_event(
            self.slack.community, "slack.message", {"text": "xyz"}, actor_id="U1"
        )
        self.assertIn(text_only, {str(r.pk) for r in events.candidates(event)})

    def test_an_unindexably_long_value_is_not_pruned_away(self):
        long_id = "C" * 300
        sub = self.subscribe({"data.channel_id": long_id})
        self.assertFalse(
            SubscriptionFilter.objects.filter(subscription_id=sub).exists()
        )
        event = record_event(
            self.slack.community,
            "slack.message",
            {"channel_id": long_id},
            actor_id="U1",
        )
        self.assertIn(sub, {str(r.pk) for r in events.candidates(event)})

    def test_a_filtered_out_event_creates_no_delivery(self):
        from policyengine.engine import deliver_event

        self.subscribe({"data.channel_id": "C1"})
        event = record_event(
            self.slack.community, "slack.message", {"channel_id": "C-other"},
            actor_id="U1",
        )
        deliver_event(event, adapter=self.adapter, raise_errors=True)
        self.assertEqual(EventDelivery.objects.filter(event=event).count(), 0)


class RetirementTests(TestCase):
    """A retired subscription must not leave rows in the pruning index."""

    def setUp(self):
        self.slack, self.user = create_slack_community_and_user()
        self.adapter = SlackPlatformAdapter(self.slack.community)

    def _policy(self):
        policy = Policy.objects.create(
            community=self.slack.community,
            kind=Policy.PLATFORM,
            name="retirement",
            script_code=(
                'def setup(ctx):\n'
                '    ctx.on("slack.message", seen, where={"data.channel_id": "C1"})\n'
                '\n'
                'def seen(event, ctx):\n'
                '    pass\n'
            ),
        )
        install_script_policy(policy, platform=self.adapter)
        return policy

    def test_reinstalling_does_not_accumulate_filter_rows(self):
        policy = self._policy()
        self.assertEqual(SubscriptionFilter.objects.count(), 1)

        for _ in range(3):
            install_script_policy(policy, platform=self.adapter, force=True)

        # One live subscription, one live row -- not four rows and three
        # retired subscriptions' worth of index to scan on every event.
        self.assertEqual(
            EventSubscription.objects.filter(active=True).count(), 1
        )
        self.assertEqual(SubscriptionFilter.objects.count(), 1)
        self.assertEqual(
            SubscriptionFilter.objects.filter(subscription__active=False).count(), 0
        )

    def test_ctx_off_drops_the_rows_too(self):
        policy = self._policy()
        subscription = EventSubscription.objects.get(active=True)
        ctx = PolicyRuntimeContext(
            policy, platform=self.adapter, revision=policy.active_revision
        )
        ctx.off(str(subscription.pk))

        subscription.refresh_from_db()
        self.assertFalse(subscription.active)
        self.assertEqual(SubscriptionFilter.objects.count(), 0)
