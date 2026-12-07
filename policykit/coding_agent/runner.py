"""Generate against PolicyKit's manifest and rehearse with its actual runtime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from django.conf import settings
from coding_agent.contract import (
    RUNTIME,
    ROOT,
    SCENARIO_GUIDE,
    fingerprint,
    script_hash,
    validate_scenarios,
)

TIMEOUTS = {"supplied": 45, "generate": 600}


def capabilities():
    from coding_agent.authoring.views import provider_configured

    return {
        "status": "ok",
        "source_available": True,
        "live_generation": bool(
            settings.POLICYKIT_AGENT_LIVE_ENABLED and provider_configured()
        ),
        "runtime": RUNTIME,
    }


def rehearse(script, scenarios, configuration=None):
    validate_scenarios(scenarios)
    if not isinstance(script, str) or not 1 <= len(script) <= 100000:
        raise ValueError("A script of 1–100,000 characters is required")
    # Generated code receives neither provider credentials nor the live DB/Slack environment.
    env = {key: os.environ[key] for key in ("PATH", "LANG") if key in os.environ}
    with tempfile.TemporaryDirectory(prefix="policykit-rehearsal-") as directory:
        output = Path(directory) / "result.json"
        with open(Path(directory) / "execution.log", "w+") as log:
            process = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("simulation.py")),
                    str(output),
                ],
                input=json.dumps({"script": script, "scenarios": scenarios, "configuration": configuration or {}}),
                text=True,
                stdout=log,
                stderr=log,
                cwd=directory,
                env=env,
                timeout=TIMEOUTS["supplied"],
            )
        if process.returncode or not output.exists():
            return {
                "all_passed": False,
                "error": "The isolated runtime could not finish.",
                "scenarios": [],
            }
        result = json.loads(output.read_text())
        if not isinstance(result, dict) or not isinstance(
            result.get("all_passed"), bool
        ):
            raise ValueError("The runtime returned an incomplete report")
        return result


def generate(description, community, *, configuration=None, previous=None, report=None):
    from coding_agent.authoring.views import call_model

    manifest = json.loads(
        (ROOT / "policyengine/generated_policy_manifest.json").read_text()
    )
    system = (
        """You write complete PolicyKit Python scripts, not Brian sandbox scripts.
Return ONLY a JSON object with script (Python source) and scenarios (test fixtures).
Use only the attached PolicyKit runtime manifest. In particular, ctx.emit_action
DOES NOT EXIST. ctx.execute_action takes a codename string and named parameters.
Events are observations; never approve/reject an observed event. A script explicitly
starts a workflow with run = ctx.start_run(label). Use run.state for case data,
ctx.store for deliberately shared policy data, and ctx.config for read-only settings.
run.on(event_type, handler, where={"data.thread_id": ...}) binds future handlers to ctx.run.
run.schedule(delay_seconds, handler) pins a one-shot callback to that run. Complete it
with ctx.run.complete(). Domain outcomes (approved, rejected, winners) belong in run.state.
EVERY handler takes exactly (event, ctx) -- event handlers, vote handlers and timer
callbacks alike. A timer's event is the occurrence it was scheduled from, or None.
ctx.schedule takes no saved arguments; put what a callback needs in run.state.
ctx.open_vote(...) / run.open_vote(...) open a vote and ctx.get_vote(vote_id) reads one;
ballot_format="choose_one" asks each voter to pick one option; "score_each" asks for 1..scale per
option. vote.on(event_type, handler) subscribes to vote.changed or vote.closed for that
vote. vote.results() returns raw numbers with no majority rule; count in the handler and
close the vote explicitly. There is no past-run search API.
setup(ctx) may register handlers and read channels, but must not send messages or
perform moderation during installation. Use manifest event names and preliminary where
filters, then keep complex validation in handlers. Use literal operation names for grants.
Use the connected community's channel IDs, not synthetic IDs in policy code.
Scripts must ignore unrelated channels/events explicitly. Do not invent member IDs
or required roles. Do not access ORM objects, ctx.policy, ctx.action, ctx.proposal,
or adapter internals. Use the documented ctx API. No imports beyond allowed modules.
Keep side effects within the requested policy. The report is a simulation, not proof
that the intended governance design is correct. Include meaningful assertions of
both behavior and non-behavior. Scenario assertions cannot execute Python.
"""
        + SCENARIO_GUIDE
        + "\nRuntime manifest:\n"
        + json.dumps(manifest)
    )
    body = {"description": description, "community": community, "configuration": configuration or {}}
    if previous is not None:
        system += "\nRepair the script using the attached failed report. Return only {script:...}. The test scenarios are fixed and must not be weakened."
        body.update(previous_script=previous, test_report=report)
    return call_model(
        [{"role": "user", "content": [{"text": json.dumps(body)}]}],
        system,
        model=os.environ.get("POLICYKIT_AGENT_MODEL"),
    )


def execute(payload):
    """One requested run, with at most one repair. Never install or contact Slack."""
    stages = {}
    script, scenarios = payload.get("script", ""), payload.get("scenarios", [])
    try:
        if payload["mode"] == "generate":
            if not capabilities()["live_generation"]:
                raise ValueError("Live generation is disabled in backend configuration")
            artifact = generate(
                payload["policy_text"], payload.get("community_context", {}),
                configuration=payload.get("configuration", {}),
            )
            script, scenarios = artifact.get("script"), artifact.get("scenarios")
        validate_scenarios(scenarios)
        stages["script"] = {"status": "completed", "output": {"script": script}}
        stages["tests"] = {"status": "completed", "output": scenarios}
        report = rehearse(script, scenarios, payload.get("configuration", {}))
        stages["execute"] = {
            "status": "completed" if report["all_passed"] else "failed",
            "output": report,
        }
        if not report["all_passed"] and payload["mode"] == "generate":
            repaired = generate(
                payload["policy_text"],
                payload.get("community_context", {}),
                configuration=payload.get("configuration", {}),
                previous=script,
                report=report,
            )
            script = repaired.get("script")
            report = rehearse(script, scenarios, payload.get("configuration", {}))
            stages["revise"] = {
                "status": "completed" if report["all_passed"] else "failed",
                "output": {"final_script": script, "report": report},
            }
        stages["report"] = {"status": "completed", "output": report}
        from policyengine.capabilities import requested_capabilities
        return {
            "capabilities": requested_capabilities(script),
            "configuration": payload.get("configuration", {}),
            "status": "completed" if report["all_passed"] else "failed",
            "runtime": RUNTIME,
            "runtime_fingerprint": fingerprint(),
            "script_hash": script_hash(script),
            "script": script,
            "scenarios": scenarios,
            "stages": stages,
            "error": None
            if report["all_passed"]
            else "The script did not pass its scenarios. Review the report before installing.",
        }
    except subprocess.TimeoutExpired:
        error = "The isolated runtime exceeded its time limit."
    except (ValueError, TypeError, KeyError) as exc:
        error = str(exc)
    except Exception:
        error = "Generation or testing could not finish. Check the backend model configuration and retry."
    return {"status": "failed", "runtime": RUNTIME, "error": error, "stages": stages}
