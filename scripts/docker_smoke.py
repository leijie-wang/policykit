#!/usr/bin/env python3
"""Check the local container stack through its browser-facing HTTP origin.

Tests the supplied examples and a failing script in the demo database. Refuses non-demo servers
before logging in or submitting work. Uses no platform or model credentials.
"""
import argparse
from http.cookiejar import CookieJar
import json
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:5173")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    address = urlsplit(base)
    if address.scheme != "http" or address.hostname not in ("localhost", "127.0.0.1"):
        parser.error("Use the loopback HTTP URL of the local playground.")
    browser = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(path, data=None, token=None, raw=False, expected=200):
        headers = {"Origin": base, "Referer": base + "/"}
        if token:
            headers["X-CSRFToken"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                      headers=headers)
        try:
            response = browser.open(req, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            assert response.status == expected, f"{path}: expected {expected}, got {response.status}"
            return body if raw else json.loads(body)

    session = request("/api/app/session")
    if not session.get("local_demo"):
        raise SystemExit("This is not a demo server; no login or work was submitted.")

    for path in ("/login", "/members", "/workbench"):
        assert b'<div id="root">' in request(path, raw=True), path
    assert request("/static/policyengine/pdf/policykit_uist2020.pdf", raw=True).startswith(b"%PDF")
    assert b"/backend-static/admin/css/base.css" in request("/admin/login/", raw=True)
    assert b"DJANGO" in request("/backend-static/admin/css/base.css", raw=True)
    request("/assets/missing-smoke-test.js", raw=True, expected=404)
    request("/api/app/agent/runs", expected=403)
    request("/api/app/session/demo", data={}, raw=True, expected=403)
    request("/api/app/session/demo", data={}, token=session["csrf_token"])
    session = request("/api/app/session")
    assert session["authenticated"] and session["user"]["is_admin"]
    token = session["csrf_token"]
    assert request("/api/app/policies"), "Demo policies were not seeded"
    assert request("/api/app/agent/health")["runtime"] == "policykit-script-v2"
    print("React routes, paper, admin assets, session login, CSRF, and seed data passed.", flush=True)

    examples = request("/api/app/agent/examples")
    assert len(examples) == 3
    payloads = [{**{key: example[key] for key in ("policy_text", "script", "scenarios")},
                 "configuration": example.get("configuration", {})}
                for example in examples]
    payloads.append({**payloads[0], "script": 'def setup(ctx):\n    raise ValueError("smoke test")\n'})
    for index, payload in enumerate(payloads):
        expected = "failed" if index == len(payloads) - 1 else "completed"
        payload.update(mode="supplied", policy_text="Docker smoke: " + payload["policy_text"])
        run = request("/api/app/agent/runs", data=payload, token=token, expected=202)
        deadline = time.monotonic() + 60
        while run["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(.5)
            run = request("/api/app/agent/runs/" + run["id"])
        assert run["status"] == expected, run
        assert run["result"]["stages"]["report"]["output"]["all_passed"] == (expected == "completed")
        assert request("/api/app/agent/runs/" + run["id"])["result"] == run["result"]
        print(f"Coding-agent run {index + 1}: {expected}; report saved ({run['id']}).", flush=True)
    request("/api/app/session/logout", data={}, token=token)
    assert not request("/api/app/session")["authenticated"]
    print("Container smoke checks passed.")


if __name__ == "__main__":
    main()
