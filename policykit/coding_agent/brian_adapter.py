"""Temporary generation/testing adapter for Brian's existing pipeline.

This script runs in a child process. Replace its testing implementation with the
PolicyKit engine/Kevin runtime integration later; do not grow another engine here.
"""
import json
import os
from pathlib import Path
import sys


def execute(payload):
    source = Path(os.environ["POLICYKIT_SANDBOX_SOURCE"]).resolve()
    sys.path.insert(0, str(source / "sandboxengine"))
    from policyengine.tasks import PipelineOrchestrator
    from policyengine.engine import Scenario, ScenarioEvent, Assertion

    runner = PipelineOrchestrator()
    run = runner.create_run(payload["policy_text"])
    if payload["mode"] == "supplied":
        scenarios = [
            Scenario(
                name=s["name"],
                description=s.get("description", ""),
                community_setup=s.get("community_setup", {}),
                events=[ScenarioEvent(**e) for e in s.get("events", [])],
                assertions=[Assertion(**a) for a in s["assertions"]],
                time_limit=s.get("time_limit", 3600),
            )
            for s in payload["scenarios"]
        ]
        runner.execute_with_script(run.id, payload["script"], scenarios)
    else:
        from sandboxengine import settings

        settings.LLM_MODEL = os.environ.get("POLICYKIT_AGENT_MODEL", settings.LLM_MODEL)
        from policyengine import llm

        # Brian moved this document in 6889d02; its old default path is stale.
        llm.API_REFERENCE_PATH = source / "docs/guides/api_reference.md"
        credentials = None
        if os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
            credentials = {
                "bearer_token": os.environ["AWS_BEARER_TOKEN_BEDROCK"],
                "region": os.environ.get("AWS_REGION", "us-east-1"),
            }
        elif os.environ.get("AWS_ACCESS_KEY_ID"):
            credentials = {
                "access_key_id": os.environ["AWS_ACCESS_KEY_ID"],
                "secret_access_key": os.environ["AWS_SECRET_ACCESS_KEY"],
                "region": os.environ.get("AWS_REGION", "us-east-1"),
            }
            if os.environ.get("AWS_SESSION_TOKEN"):
                credentials["session_token"] = os.environ["AWS_SESSION_TOKEN"]
        runner.execute_full_sync(run.id, credentials, timeout=580)
    result = run.to_dict()
    result["runtime"] = "brian-sandbox-v1"
    return result


if __name__ == "__main__":
    request = json.load(sys.stdin)
    result = execute(request)
    Path(sys.argv[1]).write_text(json.dumps(result))
