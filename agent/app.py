"""Internal coding-agent service. The browser talks to Django, not this port."""
from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, model_validator

app = FastAPI(title="PolicyKit coding agent", docs_url=None, redoc_url=None)
pool = ThreadPoolExecutor(max_workers=2)
jobs = {}
lock = Lock()


def authorize(x_agent_token: str = Header(default="")):
    token = os.environ.get("POLICYKIT_AGENT_TOKEN", "")
    if not token or not hmac.compare_digest(token, x_agent_token):
        raise HTTPException(403, "Invalid agent service token")


class RunRequest(BaseModel):
    model_config = {"extra": "forbid"}
    mode: Literal["supplied", "generate"] = "supplied"
    policy_text: str = Field(min_length=1, max_length=10000)
    script: str = Field(default="", max_length=100000)
    scenarios: list[dict[str, Any]] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_mode(self):
        if self.mode == "supplied":
            if not self.script.strip() or not self.scenarios:
                raise ValueError("A supplied script needs at least one scenario")
            for scenario in self.scenarios:
                if not scenario.get("name") or not scenario.get("assertions"):
                    raise ValueError("Each scenario needs a name and at least one assertion")
        return self


def run_job(job_id, payload):
    with lock:
        jobs[job_id] = {"id": job_id, "status": "running"}
    # Offline scripts receive no AWS, database, or service-token environment.
    names = ["PATH", "LANG", "POLICYKIT_SANDBOX_SOURCE"]
    if payload["mode"] == "generate":
        names += ["HOME", "AWS_PROFILE", "AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                  "AWS_SESSION_TOKEN", "AWS_BEARER_TOKEN_BEDROCK", "POLICYKIT_AGENT_MODEL"]
    env = {name: os.environ[name] for name in names if name in os.environ}
    try:
        with tempfile.TemporaryDirectory(prefix="policykit-agent-") as directory:
            result_path = Path(directory) / "result.json"
            with open(Path(directory) / "output.log", "w+") as log:
                completed = subprocess.run(
                    [sys.executable, str(Path(__file__).with_name("worker.py")), str(result_path)],
                    input=json.dumps(payload), text=True, stdout=log, stderr=log, cwd=directory,
                    env=env, timeout=600 if payload["mode"] == "generate" else 45,
                )
                if completed.returncode or not result_path.exists():
                    # Do not expose provider credentials or arbitrary process output.
                    raise RuntimeError("The pipeline could not finish. Check the script and scenario format.")
                result = json.loads(result_path.read_text())
                result["id"] = job_id
    except subprocess.TimeoutExpired:
        result = {"id": job_id, "status": "failed", "error": "The pipeline exceeded its time limit."}
    except Exception as exc:
        result = {"id": job_id, "status": "failed", "error": str(exc)}
    with lock:
        jobs[job_id] = result


@app.get("/health", dependencies=[Depends(authorize)])
def health():
    source = Path(os.environ.get("POLICYKIT_SANDBOX_SOURCE", ""))
    return {"status": "ok", "source_available": (source / "sandboxengine/policyengine/tasks.py").is_file(),
            "live_generation": os.environ.get("POLICYKIT_AGENT_LIVE_ENABLED") == "1",
            "runtime": "brian-sandbox-v1"}


@app.post("/runs", status_code=202, dependencies=[Depends(authorize)])
def start_run(body: RunRequest):
    if body.mode == "generate" and os.environ.get("POLICYKIT_AGENT_LIVE_ENABLED") != "1":
        raise HTTPException(409, "Live generation is disabled in the backend configuration")
    if not health()["source_available"]:
        raise HTTPException(503, "Brian's sandbox source is unavailable")
    with lock:
        if sum(run["status"] in ("queued", "running") for run in jobs.values()) >= 4:
            raise HTTPException(429, "The coding agent is busy. Try again after a run completes.")
        job_id = str(uuid4())
        jobs[job_id] = {"id": job_id, "status": "queued"}
    pool.submit(run_job, job_id, body.model_dump())
    return {"id": job_id, "status": "queued"}


@app.get("/runs/{job_id}", dependencies=[Depends(authorize)])
def get_run(job_id: str):
    with lock:
        if job_id not in jobs:
            raise HTTPException(404, "Run unavailable; the agent may have restarted")
        return jobs[job_id]
