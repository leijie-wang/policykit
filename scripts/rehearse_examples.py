"""Rehearse the policy_examples/live ladder in the sandbox, before Slack.

Every example ships with a scenario file beside it. This runs each script in
the isolated runtime -- in-memory database, no credentials, no network -- and
prints, for anything that fails, the failed assertion AND the engine's own
diagnostic: the traceback through the policy's own lines, and any subscription
that was one filter condition away from firing.

    python scripts/rehearse_examples.py            # the whole ladder
    python scripts/rehearse_examples.py 06_report_review
"""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "policykit"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "policykit.local_settings")

import django

django.setup()

from coding_agent.runner import rehearse

EXAMPLES = ROOT / "policy_examples/live"
SCENARIOS = EXAMPLES / "scenarios"


# The sandbox's one channel. Supplied as configuration, exactly as the live
# installer supplies the real channel id, so no example has to be rewritten
# between rehearsal and deployment.
CHANNEL = "C1"


def groups(scenarios):
    """Scenarios sharing one configuration, since a policy is installed once.

    Configuration is pinned to a revision, so two scenarios that need
    different settings are two installations; grouping them keeps each
    scenario file self-contained.
    """
    ordered = {}
    for scenario in scenarios:
        configuration = {"channel": CHANNEL, **scenario.pop("configuration", {})}
        ordered.setdefault(json.dumps(configuration, sort_keys=True), []).append(
            scenario
        )
    return [(json.loads(key), group) for key, group in ordered.items()]


def report_failure(scenario):
    for check in scenario["assertions"]:
        if not check["passed"]:
            print(f"       {check['type']}: expected {check['expected']}")
            print(f"       {' ' * len(check['type'])}  actual   {check['actual']!r}")
    for trace in scenario.get("diagnostics", []):
        print(f"       {trace['phase']}/{trace['handler'] or '-'}: {trace['traceback']}")
    for miss in scenario.get("near_misses", []):
        print(f"       did not fire: {miss['handler']} -- {miss['failed']}")
    for text in scenario.get("errors", []):
        if not any(text == t["traceback"] for t in scenario.get("diagnostics", [])):
            print(f"       error: {text}")


def main(names):
    names = names or sorted(path.stem for path in EXAMPLES.glob("*.py"))
    passed = failed = 0
    for name in names:
        scenario_path = SCENARIOS / f"{name}.json"
        if not scenario_path.exists():
            print(f"  --   {name}: no scenario file")
            continue
        script = (EXAMPLES / f"{name}.py").read_text()
        for configuration, scenarios in groups(json.loads(scenario_path.read_text())):
            result = rehearse(script, scenarios, configuration=configuration)
            if result.get("error"):
                failed += 1
                print(f"  FAIL {name}: {result['error']}")
            for scenario in result.get("scenarios", []):
                if scenario["passed"]:
                    passed += 1
                    print(f"  ok   {name}: {scenario['name']}")
                    continue
                failed += 1
                print(f"  FAIL {name}: {scenario['name']}")
                report_failure(scenario)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
