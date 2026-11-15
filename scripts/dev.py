#!/usr/bin/env python3
"""Own an isolated local stack: python scripts/dev.py setup|up|down|status."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
LOCAL.mkdir(exist_ok=True)
PYTHON = LOCAL / "venv/bin/python"
STATE = LOCAL / "processes.json"
CONFIG = LOCAL / "config.json"


def pg_binary(name):
    candidates = [shutil.which(name), f"/opt/homebrew/opt/postgresql@17/bin/{name}",
                  f"/opt/homebrew/opt/postgresql@16/bin/{name}", f"/usr/local/opt/postgresql@17/bin/{name}"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("PostgreSQL tools are required. Install PostgreSQL 16 or 17 and add its bin directory to PATH.")


def environment():
    if not CONFIG.exists():
        CONFIG.write_text(json.dumps({"POLICYKIT_LOCAL_SECRET": secrets.token_urlsafe(48),
                                      "POLICYKIT_AGENT_TOKEN": secrets.token_urlsafe(48)}))
        CONFIG.chmod(0o600)
    env = {**os.environ, **json.loads(CONFIG.read_text())}
    env.update({"DJANGO_SETTINGS_MODULE": "policykit.local_settings",
                "POLICYKIT_LOCAL_DATABASE_URL": f"postgres://{getpass.getuser()}@127.0.0.1:55440/policykit_local",
                "POLICYKIT_LOCAL_BROKER_URL": "redis://127.0.0.1:56379/0",
                "POLICYKIT_AGENT_URL": "http://127.0.0.1:8001",
                "POLICYKIT_FRONTEND_URL": "http://localhost:5173",
                "LOG_FILE": str(LOCAL / "django.log"),
                "POLICYKIT_SANDBOX_SOURCE": os.environ.get("POLICYKIT_SANDBOX_SOURCE", str(ROOT.parent / "pk-sandbox"))})
    return env


def command(args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def database_start():
    data = LOCAL / "postgres"
    if not (data / "PG_VERSION").exists():
        command([pg_binary("initdb"), "-D", data, "-A", "trust", "--no-locale", "--encoding=UTF8"], stdout=subprocess.DEVNULL)
    status = subprocess.run([pg_binary("pg_ctl"), "-D", str(data), "status"], capture_output=True)
    if status.returncode:
        command([pg_binary("pg_ctl"), "-D", data, "-l", LOCAL / "postgres.log", "-o",
                 f"-p 55440 -h 127.0.0.1 -k {LOCAL}", "start"])
    exists = subprocess.check_output([pg_binary("psql"), "-h", "127.0.0.1", "-p", "55440", "-d", "postgres", "-Atc",
                                      "SELECT 1 FROM pg_database WHERE datname='policykit_local'"], text=True).strip()
    if not exists:
        command([pg_binary("createdb"), "-h", "127.0.0.1", "-p", "55440", "--template=template0", "--encoding=UTF8", "policykit_local"])


def setup():
    if not PYTHON.exists():
        python = shutil.which("python3.11")
        if not python:
            raise SystemExit("Python 3.11 is required for the existing Django dependency set.")
        command([python, "-m", "venv", LOCAL / "venv"])
    command([PYTHON, "-m", "pip", "install", "-r", ROOT / "requirements-local.txt"])
    command(["npm", "ci"], cwd=ROOT / "frontend")
    database_start()
    manage("migrate", "--noinput")
    manage("seed_local_demo")


def manage(*args):
    command([PYTHON, ROOT / "policykit/manage.py", *args], cwd=ROOT / "policykit", env=environment())


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def running(entry):
    try:
        args = subprocess.check_output(["ps", "-p", str(entry["pid"]), "-o", "command="], text=True).strip()
        if entry.get("started"):
            started = subprocess.check_output(["ps", "-p", str(entry["pid"]), "-o", "lstart="], text=True).strip()
            return started == entry["started"] and bool(args)
        return entry["marker"] in args
    except subprocess.CalledProcessError:
        return False


def launch(name, args, cwd, marker):
    state = load_state()
    if name in state and running(state[name]):
        return
    with open(LOCAL / f"{name}.log", "a") as log:
        process = subprocess.Popen([str(arg) for arg in args], cwd=cwd, env=environment(),
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    started = subprocess.check_output(["ps", "-p", str(process.pid), "-o", "lstart="], text=True).strip()
    state[name] = {"pid": process.pid, "marker": marker, "started": started}
    STATE.write_text(json.dumps(state, indent=2))


def wait_for_port(port):
    for _ in range(80):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.3):
                return
        except OSError:
            time.sleep(.25)
    raise SystemExit(f"Service on port {port} did not start. See {LOCAL}/*.log")


def up():
    if not PYTHON.exists():
        raise SystemExit("Run python3 scripts/dev.py setup first.")
    if not Path(environment()["POLICYKIT_SANDBOX_SOURCE"]).joinpath("sandboxengine/policyengine/tasks.py").exists():
        raise SystemExit("Set POLICYKIT_SANDBOX_SOURCE to Brian's pk-sandbox checkout.")
    database_start()
    manage("migrate", "--noinput")
    manage("seed_local_demo")
    redis = shutil.which("redis-server")
    if not redis:
        raise SystemExit("Install redis-server before starting the local worker.")
    launch("redis", [redis, "--bind", "127.0.0.1", "--port", "56379", "--dir", LOCAL, "--appendonly", "yes"], ROOT, "56379")
    launch("agent", [PYTHON, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8001"], ROOT / "agent", "uvicorn app:app")
    launch("backend", [PYTHON, "manage.py", "runserver", "127.0.0.1:8000", "--noreload"], ROOT / "policykit", "manage.py runserver")
    launch("worker", [PYTHON, "-m", "celery", "-A", "policykit", "worker", "--pool=solo", "--loglevel=info"], ROOT / "policykit", "celery -A policykit worker")
    launch("beat", [PYTHON, "-m", "celery", "-A", "policykit", "beat", "--loglevel=info", "--schedule", LOCAL / "celerybeat", "--pidfile", LOCAL / "beat.pid"], ROOT / "policykit", "celery -A policykit beat")
    launch("frontend", ["node", "node_modules/vite/bin/vite.js"], ROOT / "frontend", "node_modules/vite/bin/vite.js")
    for port in (56379, 8000, 8001, 5173):
        wait_for_port(port)
    time.sleep(1)
    stopped = [name for name, entry in load_state().items() if not running(entry)]
    if stopped:
        raise SystemExit(f"Services failed to start: {', '.join(stopped)}. See {LOCAL}/*.log")
    print("PolicyKit is running at http://localhost:5173\nChoose 'Open local playground'.")


def stop_services():
    for name, entry in reversed(list(load_state().items())):
        if running(entry):
            os.killpg(entry["pid"], signal.SIGTERM)
            print(f"Stopped {name}")
    STATE.write_text("{}")


def down():
    stop_services()
    if (LOCAL / "postgres/postmaster.pid").exists():
        command([pg_binary("pg_ctl"), "-D", LOCAL / "postgres", "stop", "-m", "fast"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["setup", "up", "down", "status", "seed", "restart"])
    args = parser.parse_args()
    if args.action == "setup": setup()
    elif args.action == "up": up()
    elif args.action == "down": down()
    elif args.action == "restart":
        stop_services()
        up()
    elif args.action == "seed": manage("seed_local_demo")
    else:
        for name, entry in load_state().items():
            print(f"{name}: {'running' if running(entry) else 'stopped'}")
