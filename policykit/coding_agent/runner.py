"""Replaceable execution boundary for generating and testing policy scripts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from django.conf import settings

TIMEOUTS = {"supplied": 45, "generate": 600}


def capabilities():
    source = Path(settings.POLICYKIT_SANDBOX_SOURCE)
    return {
        "status": "ok",
        "source_available": (source / "sandboxengine/policyengine/tasks.py").is_file(),
        "live_generation": settings.POLICYKIT_AGENT_LIVE_ENABLED,
        "runtime": "brian-sandbox-v1",
    }


def execute(payload):
    """Return a report; never install a policy or contact a community platform."""
    if payload["mode"] == "generate" and not settings.POLICYKIT_AGENT_LIVE_ENABLED:
        return {
            "status": "failed",
            "error": "Live generation is disabled in backend configuration.",
        }
    if not capabilities()["source_available"]:
        return {
            "status": "failed",
            "error": "The temporary sandbox runner is unavailable.",
        }
    names = ["PATH", "LANG"]
    if payload["mode"] == "generate":
        names += [
            "HOME",
            "AWS_PROFILE",
            "AWS_REGION",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_SESSION_TOKEN",
            "AWS_BEARER_TOKEN_BEDROCK",
            "POLICYKIT_AGENT_MODEL",
        ]
    env = {name: os.environ[name] for name in names if name in os.environ}
    env["POLICYKIT_SANDBOX_SOURCE"] = str(
        Path(settings.POLICYKIT_SANDBOX_SOURCE).resolve()
    )
    try:
        with tempfile.TemporaryDirectory(prefix="policykit-agent-") as directory:
            output = Path(directory) / "result.json"
            with open(Path(directory) / "output.log", "w+") as log:
                process = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).with_name("brian_adapter.py")),
                        str(output),
                    ],
                    input=json.dumps(payload),
                    text=True,
                    stdout=log,
                    stderr=log,
                    cwd=directory,
                    env=env,
                    timeout=TIMEOUTS[payload["mode"]],
                )
            if process.returncode or not output.exists():
                return {
                    "status": "failed",
                    "error": "The pipeline could not finish. Check the script and scenario format.",
                }
            result = json.loads(output.read_text())
            if not isinstance(result, dict) or result.get("status") not in (
                "completed",
                "failed",
            ):
                return {
                    "status": "failed",
                    "error": "The pipeline returned an incomplete report.",
                }
            return result
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": "The pipeline exceeded its time limit."}
    except (OSError, ValueError):
        # Do not expose credentials or arbitrary child-process output.
        return {"status": "failed", "error": "The pipeline could not produce a report."}
