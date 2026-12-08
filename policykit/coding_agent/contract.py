"""One runtime contract for generation, rehearsal, and installation."""
import hashlib
import json
import math
from pathlib import Path

RUNTIME = "policykit-script-v2"
ROOT = Path(__file__).resolve().parents[1]
ASSERTIONS = {
    "store_equals",
    "message_posted",
    "message_count",
    "action_taken",
    "action_not_taken",
    "action_count",
    "run_status",
    "run_state_equals",
    "run_count",
    "vote_results",
    "channel_created",
    "channel_count",
    "message_block",
    "private_message",
}
SCENARIO_GUIDE = """
Return scenarios as a nonempty JSON list. Each scenario has:
name; community_setup: {channels:[{id,name}],users:[{id,name,roles:[role names]}]};
events:[{type:'message_posted' or 'member_joined_channel' or 'reaction_added',
actor_id:'member ID', at:seconds, data:{channel_id, text, timestamp}}];
time_limit: seconds (advance the clock through this time after events);
assertions:[{type, expected}]. Supported assertions:
store_equals: {key,value}; message_posted: {channel_id,contains};
message_count: {channel_id,contains,count};
action_taken/action_not_taken: {action_type:'slackpinmessage',parameters:{...}};
action_count: {action_type, count};
run_status: {run:0,status:'active'/'paused'/'completed'/'cancelled'/'error'};
run_state_equals: {run:0,key,value}; run_count: {count}; vote_results: {vote:0,counts:{yes:2,no:1}};
channel_created: {name, members?, private?}; channel_count: {name, count};
message_block: {channel_id?, type:'heading'/'text'/'fields'/'divider'/'note', contains?, count?};
private_message: {user_id, contains} -- what one person was told and the channel
was not; a choose_one vote confirms each press this way, while a score_each vote
says nothing because reopening its form shows the ballot.
message_posted also accepts thread_id, to assert a reply under a given message
(pass vote.message_id to put an outcome in the vote's own thread).
Run and vote indexes are zero-based creation order. reaction_added/reaction_removed
update reaction fixtures AND dispatch their corresponding Slack event.
A vote_cast fixture uses {vote:0,value:'yes'} and actor_id to click the corresponding
real Slack provider button in the simulation. A ballot_format="score_each" vote
is cast by submitting its form: {vote:0,scores:{parks:4,roads:2}} submits those
rows and clears any others, exactly as the modal does. A form replaces that
voter's ballot, so a second submission is how somebody changes their mind. It is a test
fixture, not a script event.
Bot message timestamps are 'bot-1', 'bot-2', etc. Store the return value of
ctx.post_message in the script; never invent message IDs in policy code.
Use the real community channel IDs and role names in fixtures. Include a positive
case, an unrelated-message case, and permission/timer cases when relevant.
All scenarios run from a fresh install. Timers are explicitly one-shot.
Every handler in this runtime takes (event, ctx) -- a timer callback included.
A callback is handed the occurrence its timer was scheduled from, so there is
one handler shape and nothing to remember per phase.
"""


def fingerprint():
    digest = hashlib.sha256()
    for name in (
        "policyengine/script_runtime.py",
        "policyengine/script_guards.py",
        "policyengine/runtime_context.py",
        "policyengine/runtime_models.py",
        "policyengine/state.py",
        "policyengine/events.py",
        "policyengine/operations.py",
        "policyengine/capabilities.py",
        "policyengine/features/voting.py",
        "policyengine/features/models.py",
        "integrations/slack/voting.py",
        "integrations/slack/handlers.py",
        "policyengine/engine.py",
        "policyengine/tasks.py",
        "policyengine/models.py",
        "policyengine/generated_policy_manifest.json",
        "integrations/slack/runtime.py",
        "integrations/slack/models.py",
        "coding_agent/simulation.py",
        "coding_agent/contract.py",
    ):
        digest.update((ROOT / name).read_bytes())
    import metagov

    for name in ("handlers.py", "models.py"):
        digest.update(
            (Path(metagov.__file__).parent / "plugins/slack" / name).read_bytes()
        )
    return digest.hexdigest()


def script_hash(script):
    return hashlib.sha256(script.encode()).hexdigest()


def validate_scenarios(scenarios):
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 50:
        raise ValueError("Supply between 1 and 50 scenarios")
    if len(json.dumps(scenarios, allow_nan=False)) > 300000:
        raise ValueError("Scenarios are too large")
    for scenario in scenarios:
        if (
            not isinstance(scenario, dict)
            or not isinstance(scenario.get("name"), str)
            or not scenario["name"].strip()
        ):
            raise ValueError("Each scenario needs a name")
        events, assertions = scenario.get("events", []), scenario.get("assertions")
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError("A scenario supports at most 100 events")
        if not isinstance(assertions, list) or not 1 <= len(assertions) <= 100:
            raise ValueError("Each scenario needs between 1 and 100 assertions")
        for event in events:
            if not isinstance(event, dict) or event.get("type") not in (
                "message_posted",
                "member_joined_channel",
                "reaction_added",
                "reaction_removed",
                "vote_cast",
                "slack.message",
                "slack.member_joined_channel",
                "slack.reaction_added",
                "slack.reaction_removed",
                "slack.block_actions",
            ):
                raise ValueError("Choose a supported Slack scenario event")
            if not isinstance(event.get("data", {}), dict):
                raise ValueError("Event data must be an object")
            seconds = event.get("at", 0)
            if (
                not isinstance(seconds, (int, float))
                or not math.isfinite(seconds)
                or not 0 <= seconds <= 2592000
            ):
                raise ValueError("Event time must be within 30 simulated days")
        limit = scenario.get(
            "time_limit", max([e.get("at", 0) for e in events], default=0)
        )
        if (
            not isinstance(limit, (int, float))
            or not math.isfinite(limit)
            or not 0 <= limit <= 2592000
        ):
            raise ValueError("Scenario time limit must be within 30 simulated days")
        if any(event.get("at", 0) > limit for event in events):
            raise ValueError("An event is later than the scenario time limit")
        for assertion in assertions:
            if (
                not isinstance(assertion, dict)
                or assertion.get("type") not in ASSERTIONS
                or not isinstance(assertion.get("expected"), dict)
            ):
                raise ValueError("Choose a supported assertion with expected values")
    return scenarios
