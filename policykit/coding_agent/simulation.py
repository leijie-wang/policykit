"""Run real PolicyKit scripts against a fake Slack adapter in a disposable DB.

Invoked only as a subprocess by runner.py. No replica policy engine is imported.
"""
import json
import sys
from pathlib import Path


def initialize():
    # The parent supplies a clean environment. Do not load the checkout's .env.
    import os

    os.environ.update(
        DJANGO_SETTINGS_MODULE="policykit.local_settings",
        POLICYKIT_LOCAL_DATABASE_URL="sqlite://:memory:",
        POLICYKIT_AGENT_LIVE_ENABLED="0",
        POLICYKIT_IGNORE_DOTENV="1",
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import socket

    def no_network(*args, **kwargs):
        raise RuntimeError("Network access is disabled during scenario tests")

    socket.socket.connect = no_network
    socket.socket.connect_ex = no_network
    socket.create_connection = no_network
    import django

    django.setup()
    from django.apps import apps
    from django.conf import settings
    from django.core.management import call_command

    # Build the current actual model schema, not historical PostgreSQL migrations.
    settings.MIGRATION_MODULES = {app.label: None for app in apps.get_app_configs()}
    call_command("migrate", run_syncdb=True, verbosity=0)


def simulate(script, scenarios, configuration=None):
    from contextlib import ExitStack
    from datetime import datetime, timedelta, timezone as dt_timezone
    from types import SimpleNamespace
    from unittest.mock import patch
    from django.db import transaction
    from django.db.models import Q
    from policyengine import engine, script_runtime
    from policyengine.models import Policy, PolicyRun, EventDelivery, ScheduledCallback, CommunityRole
    from policyengine.features.models import Vote
    from policyengine.state import StateStore
    from policyengine.capabilities import requested_capabilities
    from policyengine.tasks import fire_due_scheduled_callbacks
    from integrations.slack.models import (
        SlackCommunity,
        SlackUser,
        SlackPostMessage,
        SlackJoinConversation,
    )
    from integrations.slack.runtime import SlackPlatformAdapter
    from coding_agent.contract import validate_scenarios

    validate_scenarios(scenarios)
    reports = []
    for scenario in scenarios:
        with transaction.atomic():
            messages, actions, proposals, errors = [], [], {}, []
            private = []
            channels = []
            setup = scenario.get("community_setup", {})
            clock = [datetime(2026, 1, 1, tzinfo=dt_timezone.utc)]
            start = clock[0]
            slack = SlackCommunity.objects.create(
                team_id="SCENARIO", community_name="Scenario community"
            )
            users = {}
            for member in setup.get("users", []):
                user = SlackUser.objects.create(
                    community=slack,
                    username=member["id"],
                    readable_name=member.get("name", member["id"]),
                )
                users[user.username] = user
                for name in member.get("roles", []):
                    role, _ = CommunityRole.objects.get_or_create(
                        community=slack.community, role_name=name
                    )
                    user.groups.add(role)

            class Adapter(script_runtime.PlatformAdapter):
                platform = "slack"
                reactions = {}
                community_platform = slack

                def voting_provider(self):
                    from integrations.slack.voting import SlackVotingProvider

                    return SlackVotingProvider(slack)

                def platform_call(self, method, values):
                    # Slack is reached through a form-encoded transport, so a
                    # block kit payload must already be a JSON string. Check it
                    # here or rehearsal will pass payloads Slack rejects.
                    if "blocks" in values:
                        if not isinstance(values["blocks"], str):
                            raise ValueError(
                                "blocks must be a JSON string, got "
                                f"{type(values['blocks']).__name__}"
                            )
                        decoded = json.loads(values["blocks"])
                        if not isinstance(decoded, list):
                            raise ValueError("blocks must encode a JSON array")
                        for block in decoded:
                            if not isinstance(block, dict) or "type" not in block:
                                raise ValueError("each block needs a 'type'")
                    if method == "chat.postMessage":
                        if "blocks" in values:
                            # Already recorded by the caller (post_message or
                            # the voting provider); only the shape is checked.
                            return {
                                "ts": f"bot-{len(messages)+1}",
                                "channel": values["channel"],
                            }
                        return {
                            "ts": self.post_message(values["channel"], values["text"]),
                            "channel": values["channel"],
                        }
                    if method == "chat.update":
                        return {"ts": values["ts"], "channel": values["channel"]}
                    if method == "chat.postEphemeral":
                        # Seen by one member only. Kept apart from messages so
                        # a scenario cannot accidentally assert that the
                        # channel saw somebody's ballot.
                        private.append(
                            {
                                "channel_id": values["channel"],
                                "user_id": values["user"],
                                "text": values["text"],
                            }
                        )
                        return {"message_ts": f"private-{len(private)}"}
                    raise ValueError("Unexpected platform method in voting simulation")

                @classmethod
                def action_classes(cls):
                    return SlackPlatformAdapter.action_classes()

                def get_channels(self):
                    # Channels the policy opened during this scenario count as
                    # real: a case channel exists from the moment the policy
                    # makes it, and a scenario has to be able to speak in it.
                    return [SimpleNamespace(**c) for c in setup.get("channels", [])] + [
                        SimpleNamespace(id=c["id"], name=c["name"]) for c in channels
                    ]

                def get_user(self, user_id):
                    user = users.get(user_id)
                    return (
                        SimpleNamespace(
                            id=user_id,
                            roles=[role.role_name for role in user.get_roles()],
                        )
                        if user
                        else None
                    )

                def count_members(self):
                    return len(users)

                def get_message_reactions(self, channel_id, timestamp):
                    return self.reactions.get((channel_id, str(timestamp)), [])

                def post_message(self, target_id, text, blocks=None, thread_id=None):
                    timestamp = f"bot-{len(messages)+1}"
                    rendered = None
                    if blocks:
                        # Render through the real Slack translator, so a block
                        # the deployment would reject fails here too.
                        from integrations.slack.runtime import SlackPlatformAdapter

                        rendered = SlackPlatformAdapter.render_blocks(blocks)
                        self.platform_call(
                            "chat.postMessage",
                            {
                                "channel": target_id,
                                "text": text,
                                "blocks": json.dumps(rendered),
                            },
                        )
                    messages.append(
                        {
                            "channel_id": target_id,
                            "text": text,
                            "timestamp": timestamp,
                            "thread_id": thread_id,
                            "blocks": blocks or [],
                            "rendered": rendered or [],
                        }
                    )
                    return timestamp

                def create_channel(self, name, members=(), private=True):
                    # Same rule the real adapter enforces: rehearsal must not
                    # pass a channel name Slack would reject.
                    from integrations.slack.runtime import SlackPlatformAdapter

                    if not SlackPlatformAdapter.CHANNEL_NAME.match(name):
                        raise ValueError(
                            f"Slack would reject the channel name {name!r}"
                        )
                    if any(c["name"] == name for c in channels):
                        raise ValueError(f"A channel named {name!r} already exists")
                    channel = {
                        "id": f"CSIM{len(channels)+1}",
                        "name": name,
                        "private": private,
                        "members": list(members),
                    }
                    channels.append(channel)
                    return {"id": channel["id"], "name": name}

                def execute_action(self, action):
                    values = {
                        key: getattr(action, key) for key in action.EXECUTE_PARAMETERS
                    }
                    actions.append(
                        {"action_type": action.action_type, "parameters": values}
                    )

                def revert(self, action):
                    actions.append(
                        {
                            "action_type": "revert:" + action.action_type,
                            "parameters": {
                                "channel": getattr(action, "channel", None),
                                "timestamp": getattr(action, "timestamp", None),
                            },
                        }
                    )

            adapter = Adapter()
            callback_count = [0]

            def advance(seconds):
                target = start + timedelta(seconds=seconds)
                while True:
                    row = (
                        ScheduledCallback.objects.filter(
                            fired_at__isnull=True,
                            cancelled_at__isnull=True,
                            run_at__lte=target,
                        )
                        .filter(Q(run__isnull=True) | Q(run__status="active"))
                        .order_by("run_at")
                        .first()
                    )
                    if row is None:
                        break
                    callback_count[0] += 1
                    if callback_count[0] > 200:
                        raise ValueError("More than 200 callbacks in one scenario")
                    clock[0] = max(clock[0], row.run_at)
                    fire_due_scheduled_callbacks(now=clock[0], platform=adapter)
                clock[0] = target

            policy = Policy.objects.create(
                community=slack.community,
                name="Scenario policy",
                kind="platform",
                script_code=script,
                capabilities=requested_capabilities(script),
                configuration=configuration or {},
            )
            with ExitStack() as patches:
                patches.enter_context(
                    patch.object(
                        SlackCommunity,
                        "_make_generic_api_call",
                        side_effect=adapter.platform_call,
                    )
                )
                patches.enter_context(
                    patch("django.utils.timezone.now", side_effect=lambda: clock[0])
                )
                patches.enter_context(
                    patch(
                        "policyengine.integration_registry.adapter_for",
                        return_value=adapter,
                    )
                )
                for cls in adapter.action_classes().values():
                    patches.enter_context(
                        patch.object(
                            cls,
                            "execute",
                            lambda action: adapter.execute_action(action),
                        )
                    )
                    patches.enter_context(
                        patch.object(
                            cls, "_revert", lambda action: adapter.revert(action)
                        )
                    )
                try:
                    script_runtime.install_script_policy(policy, platform=adapter)
                    indexed = sorted(
                        enumerate(scenario.get("events", [])),
                        key=lambda pair: pair[1].get("at", 0),
                    )
                    for index, event in indexed:
                        advance(event.get("at", 0))
                        data = event.get("data", {})
                        channel = data.get("channel_id")
                        if channel and channel not in [
                            c.id for c in adapter.get_channels()
                        ]:
                            raise ValueError(
                                f"Event {index} uses channel {channel!r}, which is "
                                "neither in community_setup nor created by the policy"
                            )
                        timestamp = str(
                            data.get("timestamp")
                            or data.get("message_id")
                            or f"event-{index}"
                        )
                        if event["type"] in (
                            "reaction_added",
                            "reaction_removed",
                            "slack.reaction_added",
                            "slack.reaction_removed",
                        ):
                            adapter.reactions[(channel, timestamp)] = [
                                {
                                    "name": data["reaction"],
                                    "count": data.get("count", 1),
                                }
                            ]
                        if event["type"] == "vote_cast":
                            from integrations.slack.voting import (
                                handle_interaction,
                                handle_submission,
                                PREFIX,
                            )

                            vote = list(
                                Vote.objects.filter(policy=policy).order_by(
                                    "created_at"
                                )
                            )[data.get("vote", 0)]
                            if "scores" in data or "score" in data:
                                # A scored vote is cast by submitting the
                                # ballot form, which is what the Rate button
                                # opens -- so the fixture submits one too,
                                # through the same code Slack reaches.
                                scores = data.get("scores") or {
                                    data["value"]: data["score"]
                                }
                                values = {
                                    f"option.{vote.options.index(option)}": {
                                        "score": {
                                            "selected_option": {"value": str(score)}
                                        }
                                    }
                                    for option, score in scores.items()
                                }
                                handle_submission(
                                    slack,
                                    {
                                        "event_id": f"fixture-{index}",
                                        "view": {
                                            "callback_id": f"{PREFIX}{vote.pk}",
                                            "private_metadata": str(vote.pk),
                                            "values": values,
                                        },
                                    },
                                    event.get("actor_id", ""),
                                )
                            else:
                                handle_interaction(
                                    slack,
                                    {
                                        **vote.binding,
                                        "event_id": f"fixture-{index}",
                                        "actions": [
                                            {
                                                "action_id": f"{PREFIX}{vote.pk}.0",
                                                "value": data["value"],
                                                "action_ts": str(index),
                                            }
                                        ],
                                    },
                                    event.get("actor_id", ""),
                                )
                        else:
                            from integrations.slack.handlers import normalize_event

                            engine.receive_event(
                                slack.community,
                                event["type"],
                                normalize_event(event["type"], {**data, "timestamp": timestamp}),
                                platform=slack,
                                actor_id=event.get("actor_id", ""),
                                source_id=f"fixture:{index}",
                                adapter=adapter,
                            )
                    advance(
                        scenario.get(
                            "time_limit",
                            max(
                                [e.get("at", 0) for e in scenario.get("events", [])],
                                default=0,
                            ),
                        )
                    )
                except Exception as exc:
                    errors.append(f"{type(exc).__name__}: {exc}")
            # Prefer the engine's own records: they carry the traceback through
            # the policy's lines, which is what makes a failing rehearsal
            # actionable rather than just red.
            from policyengine.models import PolicyDiagnostic

            recorded = list(
                PolicyDiagnostic.objects.filter(
                    policy=policy, status=PolicyDiagnostic.ERROR
                ).order_by("created_at")
            )
            errors += [row.traceback or row.error for row in recorded]
            diagnostics = [
                {
                    "phase": row.phase,
                    "handler": row.handler,
                    "error": row.error,
                    "traceback": row.traceback,
                    "source": row.source,
                }
                for row in recorded
            ]
            near_misses = [
                {
                    "handler": row.handler,
                    "event_type": row.detail.get("event_type"),
                    "failed": row.detail.get("failed"),
                }
                for row in PolicyDiagnostic.objects.filter(
                    policy=policy, status=PolicyDiagnostic.SKIPPED
                ).order_by("created_at")
            ]
            # Callbacks that never reached the script -- an archived revision,
            # say -- have no diagnostic because no script ran.
            seen = {row.error for row in recorded}
            errors += [
                text
                for text in ScheduledCallback.objects.filter(policy=policy)
                .exclude(error="")
                .values_list("error", flat=True)
                if text not in seen
            ]
            store = dict(
                policy.store_entries.filter(
                    run__isnull=True, namespace="script"
                ).values_list("key", "value")
            )
            runs = list(policy.runs.order_by("created_at"))
            votes = list(Vote.objects.filter(policy=policy).order_by("created_at"))
            checks = []
            for assertion in scenario["assertions"]:
                expected, kind = assertion["expected"], assertion["type"]
                if kind == "store_equals":
                    actual = store.get(expected.get("key"))
                    passed = actual == expected.get("value")
                elif kind == "message_block":
                    found = [
                        block
                        for m in messages
                        if not expected.get("channel_id")
                        or m["channel_id"] == expected["channel_id"]
                        for block in m.get("blocks", [])
                        if block["type"] == expected.get("type")
                        and expected.get("contains", "")
                        in (
                            block.get("text", "")
                            if "text" in block
                            else json.dumps(block.get("fields", {}))
                        )
                    ]
                    actual = len(found)
                    passed = actual >= expected.get("count", 1)
                elif kind in ("channel_created", "channel_count"):
                    made = [
                        c
                        for c in channels
                        if expected.get("name", "") in c["name"]
                        and (
                            "private" not in expected
                            or c["private"] == expected["private"]
                        )
                        and all(
                            m in c["members"] for m in expected.get("members", [])
                        )
                    ]
                    actual = len(made) if kind == "channel_count" else [
                        c["name"] for c in made
                    ]
                    passed = (
                        actual == expected.get("count")
                        if kind == "channel_count"
                        else bool(made)
                    )
                elif kind == "private_message":
                    # What ONE voter was told, which the channel never saw.
                    # The only way to test per-person feedback, and the only
                    # place a vote can show somebody their own ballot.
                    actual = [
                        m["text"]
                        for m in private
                        if m["user_id"] == expected.get("user_id")
                    ]
                    passed = any(expected.get("contains", "") in t for t in actual)
                elif kind in ("message_posted", "message_count"):
                    actual = len(
                        [
                            m
                            for m in messages
                            if (
                                not expected.get("channel_id")
                                or m["channel_id"] == expected["channel_id"]
                            )
                            and expected.get("contains", "") in m["text"]
                            and (
                                "thread_id" not in expected
                                or m.get("thread_id") == expected["thread_id"]
                            )
                        ]
                    )
                    passed = (
                        actual > 0
                        if kind == "message_posted"
                        else actual == expected.get("count")
                    )
                elif kind in ("action_taken", "action_not_taken", "action_count"):
                    actual = len(
                        [
                            a
                            for a in actions
                            if a["action_type"] == expected.get("action_type")
                            and all(
                                a["parameters"].get(k) == v
                                for k, v in expected.get("parameters", {}).items()
                            )
                        ]
                    )
                    passed = (
                        actual > 0
                        if kind == "action_taken"
                        else actual
                        == (expected.get("count") if kind == "action_count" else 0)
                    )
                elif kind == "run_count":
                    actual = len(runs)
                    passed = actual == expected.get("count")
                elif kind == "vote_results":
                    from policyengine.features.voting import tally

                    index = expected.get("vote", 0)
                    actual = tally(votes[index]) if index < len(votes) else None
                    passed = actual == expected.get("counts")
                else:
                    index = expected.get("run", 0)
                    run = runs[index] if index < len(runs) else None
                    actual = (
                        (
                            run.status
                            if kind == "run_status"
                            else StateStore(policy, run).get(expected["key"])
                        )
                        if run
                        else None
                    )
                    passed = actual == expected.get(
                        "status" if kind == "run_status" else "value"
                    )
                checks.append(
                    {
                        "type": kind,
                        "expected": expected,
                        "actual": actual,
                        "passed": passed,
                    }
                )
            reports.append(
                {
                    "name": scenario["name"],
                    "passed": not errors and all(c["passed"] for c in checks),
                    "assertions": checks,
                    "errors": errors,
                    "diagnostics": diagnostics,
                    # Subscriptions that were one condition away from firing.
                    # When an assertion fails because nothing happened, this is
                    # usually the line that says why.
                    "near_misses": near_misses,
                    "messages": messages,
                    "private_messages": private,
                    "actions": actions,
                    "channels": channels,
                    "store": store,
                    "runs": [
                        {"id": str(r.pk), "status": r.status, "label": r.label}
                        for r in runs
                    ],
                }
            )
            transaction.set_rollback(True)
    return {"all_passed": all(r["passed"] for r in reports), "scenarios": reports}


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    initialize()
    try:
        result = simulate(
            payload["script"], payload["scenarios"], payload.get("configuration", {})
        )
    except Exception as exc:
        result = {
            "all_passed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "scenarios": [],
        }
    Path(sys.argv[1]).write_text(json.dumps(result))
