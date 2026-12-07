#!/usr/bin/env python3
"""Own an isolated local stack: python scripts/dev.py setup|up|down|status."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path(os.environ.get("POLICYKIT_LOCAL_DIR", ROOT / ".local")).resolve()
LOCAL.mkdir(exist_ok=True)
PYTHON = LOCAL / "venv/bin/python"
STATE = LOCAL / "processes.json"
CONFIG = LOCAL / "config.json"
PROFILE = LOCAL / "profile.json"


def profile():
    return json.loads(PROFILE.read_text())["profile"] if PROFILE.exists() else "demo"


def database_name():
    import re
    config = json.loads(PROFILE.read_text()) if PROFILE.exists() else {}
    name = config.get("database") or ("policykit_slack_local" if profile() == "slack" else "policykit_local")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name):
        raise SystemExit("Choose a simple local PostgreSQL database name in .local/profile.json")
    return name


def broker_database():
    config = json.loads(PROFILE.read_text()) if PROFILE.exists() else {}
    value = config.get("broker_database", 1 if profile() == "slack" else 0)
    if not isinstance(value, int) or not 0 <= value <= 15:
        raise SystemExit("Redis database must be between 0 and 15")
    return value


def slack_configuration():
    """Read only the existing local Slack/tunnel configuration, never log it."""
    values = {}
    path = LOCAL.parent / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            key, separator, value = line.partition("=")
            key = key.strip()
            if separator and (key.startswith("SLACK_") or key in ("DOMAIN", "NGROK_AUTHTOKEN")):
                parts = shlex.split(value, comments=True)
                values[key] = parts[0] if parts else ""
    return values


def pg_binary(name):
    candidates = [shutil.which(name), f"/opt/homebrew/opt/postgresql@17/bin/{name}",
                  f"/opt/homebrew/opt/postgresql@16/bin/{name}", f"/usr/local/opt/postgresql@17/bin/{name}"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("PostgreSQL tools are required. Install PostgreSQL 16 or 17 and add its bin directory to PATH.")


def authoring_configuration():
    """Optional local provider configuration; never expose these values to Vite."""
    path = LOCAL / "authoring.env"
    allowed = {"AWS_BEARER_TOKEN_BEDROCK", "AWS_PROFILE", "AWS_REGION", "AWS_ACCESS_KEY_ID",
               "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "POLICYKIT_AGENT_LIVE_ENABLED",
               "POLICYKIT_AGENT_MODEL", "POLICYKIT_AUTHORING_MODEL"}
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() in allowed:
                parts = shlex.split(value, comments=True)
                if parts:
                    values[key.strip()] = parts[0]
    return values


def environment():
    if not CONFIG.exists():
        CONFIG.write_text(json.dumps({"POLICYKIT_LOCAL_SECRET": secrets.token_urlsafe(48)}))
        CONFIG.chmod(0o600)
    live_slack = profile() == "slack"
    env = {**(slack_configuration() if live_slack else {}), **json.loads(CONFIG.read_text()), **authoring_configuration(), **os.environ}
    database = database_name()
    frontend = "http://localhost:5173"
    if live_slack:
        frontend = env.get("POLICYKIT_PUBLIC_URL") or "https://" + env.get("DOMAIN", "")
        from urllib.parse import urlsplit
        parsed = urlsplit(frontend)
        if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/"):
            raise SystemExit("Set DOMAIN in .env or POLICYKIT_PUBLIC_URL to your HTTPS ngrok origin.")
        missing = [key for key in ("SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET", "SLACK_SIGNING_SECRET", "SLACK_APP_ID", "NGROK_AUTHTOKEN") if not env.get(key)]
        if missing:
            raise SystemExit("Missing local configuration: " + ", ".join(missing))
        frontend = frontend.rstrip("/")
        env["POLICYKIT_PUBLIC_URL"] = frontend
        env["POLICYKIT_PUBLIC_HOST"] = parsed.hostname
    env.update({"DJANGO_SETTINGS_MODULE": "policykit.slack_local_settings" if live_slack else "policykit.local_settings",
                "POLICYKIT_LOCAL_DATABASE_URL": f"postgres://{getpass.getuser()}@127.0.0.1:55440/{database}",
                "POLICYKIT_LOCAL_BROKER_URL": f"redis://127.0.0.1:56379/{broker_database()}",
                "POLICYKIT_FRONTEND_URL": frontend,
                "LOG_FILE": str(LOCAL / "django.log")})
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
    database = database_name()
    exists = subprocess.check_output([pg_binary("psql"), "-h", "127.0.0.1", "-p", "55440", "-d", "postgres", "-Atc",
                                      f"SELECT 1 FROM pg_database WHERE datname='{database}'"], text=True).strip()
    if not exists:
        command([pg_binary("createdb"), "-h", "127.0.0.1", "-p", "55440", "--template=template0", "--encoding=UTF8", database])


def setup():
    if not PYTHON.exists():
        python = shutil.which("python3.11")
        if not python:
            raise SystemExit("Python 3.11 is required for the existing Django dependency set.")
        command([python, "-m", "venv", LOCAL / "venv"])
    command([PYTHON, "-m", "pip", "install", "-r", ROOT / "requirements-local.txt"], cwd=ROOT)
    command([PYTHON, "-m", "pip", "install", "--no-deps", "-e", ROOT / "vendor/metagov"], cwd=ROOT)
    command(["npm", "ci"], cwd=ROOT / "frontend")
    database_start()
    manage("migrate", "--noinput")
    manage("collectstatic", "--noinput", "--verbosity", "0")
    if profile() == "demo":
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


def service_environment(name):
    env = environment()
    if name not in ("backend", "coding_agent"):
        for key in tuple(env):
            if key.startswith("AWS_") or key in ("POLICYKIT_AGENT_MODEL", "POLICYKIT_AUTHORING_MODEL"):
                env.pop(key)
    return env


# The services that execute policy code, as opposed to serving assets.
CODE_SERVICES = ("backend", "coding_agent", "worker", "beat")


def stale_services():
    """Running services that started before the code they are running was written.

    A long-running worker holds imported modules in memory, so editing the
    engine and then installing policies leaves new data being read by old
    code. That is not a theoretical hazard: renaming the filter operators and
    reinstalling, without a restart, made every policy in the channel answer
    one command, because the old process did not recognise the new operator
    names and its matcher failed open.
    """
    newest = max(
        (path.stat().st_mtime for path in (ROOT / "policykit").rglob("*.py")
         if "__pycache__" not in path.parts),
        default=0,
    )
    stale = []
    for name, entry in load_state().items():
        if name not in CODE_SERVICES or not running(entry) or not entry.get("started"):
            continue
        try:
            started = time.mktime(
                time.strptime(entry["started"], "%a %b %d %H:%M:%S %Y")
            )
        except ValueError:
            continue
        if started < newest:
            stale.append(name)
    return stale


def launch(name, args, cwd, marker):
    state = load_state()
    if name in state and running(state[name]):
        return
    with open(LOCAL / f"{name}.log", "a") as log:
        process = subprocess.Popen([str(arg) for arg in args], cwd=cwd, env=service_environment(name),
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


def wait_for_tunnel(public_url):
    for _ in range(60):
        if not running(load_state()["ngrok"]):
            break
        try:
            with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=1) as response:
                tunnels = json.load(response)["tunnels"]
            if any(tunnel["public_url"] == public_url for tunnel in tunnels):
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.25)
    raise SystemExit(f"The Slack tunnel did not connect. See {LOCAL}/ngrok.log")


def up():
    if not PYTHON.exists():
        raise SystemExit("Run python3 scripts/dev.py setup first.")
    database_start()
    manage("migrate", "--noinput")
    manage("collectstatic", "--noinput", "--verbosity", "0")
    if profile() == "demo":
        manage("seed_local_demo")
    if profile() == "slack":
        command(["npm", "run", "build"], cwd=ROOT / "frontend", env=service_environment("frontend"))
    redis = shutil.which("redis-server")
    if not redis:
        raise SystemExit("Install redis-server before starting the local worker.")
    launch("redis", [redis, "--bind", "127.0.0.1", "--port", "56379", "--dir", LOCAL, "--appendonly", "yes"], ROOT, "56379")
    launch("backend", [PYTHON, "manage.py", "runserver", "127.0.0.1:8000", "--noreload"], ROOT / "policykit", "manage.py runserver")
    launch("coding_agent", [PYTHON, "-m", "celery", "-A", "policykit", "worker", "--pool=solo", "--loglevel=info", "-Q", "coding_agent", "-n", "coding_agent@%h"], ROOT / "policykit", "celery -A policykit worker")
    launch("worker", [PYTHON, "-m", "celery", "-A", "policykit", "worker", "--pool=solo", "--loglevel=info"], ROOT / "policykit", "celery -A policykit worker")
    launch("beat", [PYTHON, "-m", "celery", "-A", "policykit", "beat", "--loglevel=info", "--schedule", LOCAL / "celerybeat", "--pidfile", LOCAL / "beat.pid"], ROOT / "policykit", "celery -A policykit beat")
    # Serve the build for a tunnel; the public endpoint does not need Vite's
    # source-file server or development websocket.
    frontend_args = ["node", "node_modules/vite/bin/vite.js"]
    if profile() == "slack":
        frontend_args.append("preview")
    launch("frontend", frontend_args, ROOT / "frontend", "node_modules/vite/bin/vite.js")
    for port in (56379, 8000, 5173):
        wait_for_port(port)
    time.sleep(1)
    stopped = [name for name, entry in load_state().items() if name != "ngrok" and not running(entry)]
    if stopped:
        raise SystemExit(f"Services failed to start: {', '.join(stopped)}. See {LOCAL}/*.log")
    if profile() == "slack":
        local_ngrok = LOCAL / "bin/ngrok"
        ngrok = str(local_ngrok) if local_ngrok.is_file() else shutil.which("ngrok")
        if not ngrok:
            raise SystemExit("Install ngrok to expose the Slack callback routes.")
        public_url = environment()["POLICYKIT_PUBLIC_URL"]
        launch("ngrok", [ngrok, "http", "http://127.0.0.1:5173", "--url", public_url,
                         "--inspect=false", "--log=stdout", "--log-format=json"], ROOT, "ngrok http")
        wait_for_tunnel(public_url)
        print(f"PolicyKit Slack test mode: {public_url}\nUse Connect a community for first installation, then Sign in with Slack.\nSee .local/ngrok.log for tunnel status.")
    else:
        print("PolicyKit is running at http://localhost:5173\nChoose 'Open local playground'.")


def stop_services():
    for name, entry in reversed(list(load_state().items())):
        if running(entry):
            os.killpg(entry["pid"], signal.SIGTERM)
            print(f"Stopped {name}")
    STATE.write_text("{}")


def restart_authoring():
    """Reload provider configuration without touching governance workers or the tunnel."""
    check = subprocess.run([str(PYTHON), "manage.py", "shell", "-c",
                            "from coding_agent.models import AgentRun; import sys; sys.exit(3 if AgentRun.objects.filter(status__in=['queued','running']).exists() else 0)"],
                           cwd=ROOT / "policykit", env=environment(), stdout=subprocess.DEVNULL)
    if check.returncode:
        raise SystemExit("Wait for queued/running coding-agent jobs to finish before restarting authoring services.")
    state = load_state()
    for name in ("backend", "coding_agent"):
        entry = state.get(name)
        if entry and running(entry):
            os.killpg(entry["pid"], signal.SIGTERM)
            for _ in range(50):
                if not running(entry):
                    break
                time.sleep(.1)
            else:
                raise SystemExit(f"{name} did not stop. No other services were changed.")
    launch("backend", [PYTHON, "manage.py", "runserver", "127.0.0.1:8000", "--noreload"], ROOT / "policykit", "manage.py runserver")
    launch("coding_agent", [PYTHON, "-m", "celery", "-A", "policykit", "worker", "--pool=solo", "--loglevel=info", "-Q", "coding_agent", "-n", "coding_agent@%h"], ROOT / "policykit", "celery -A policykit worker")
    wait_for_port(8000)
    print("Authoring services restarted. Governance workers and the tunnel were left running.")


def down():
    stop_services()
    if (LOCAL / "postgres/postmaster.pid").exists():
        command([pg_binary("pg_ctl"), "-D", LOCAL / "postgres", "stop", "-m", "fast"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["setup", "up", "down", "status", "seed", "restart", "restart-authoring"])
    parser.add_argument("--profile", choices=["demo", "slack"], help="Remember which isolated local environment to start")
    args = parser.parse_args()
    if args.profile:
        if args.action not in ("setup", "up", "restart"):
            parser.error("--profile is supported with setup, up, or restart")
        if args.action == "restart":
            stop_services()
        elif any(running(entry) for entry in load_state().values()):
            raise SystemExit("Stop the running services before selecting a profile, or use restart --profile.")
        PROFILE.write_text(json.dumps({"profile": args.profile}))
    if args.action == "setup": setup()
    elif args.action == "up": up()
    elif args.action == "down": down()
    elif args.action == "restart-authoring": restart_authoring()
    elif args.action == "restart":
        stop_services()
        up()
    elif args.action == "seed": manage("seed_local_demo")
    else:
        stale = stale_services()
        for name, entry in load_state().items():
            state = "running" if running(entry) else "stopped"
            if name in stale:
                state += "  (STALE: started before the current code was written)"
            print(f"{name}: {state}")
        if stale:
            print("\nRun `restart` before exercising policies: these services are "
                  "executing code older than the files on disk.")
