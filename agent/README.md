# Coding agent backend

This internal service wraps Brian's `gobrianyu/pk-sandbox` pipeline (tested at
`6889d02`). `POLICYKIT_SANDBOX_SOURCE` points to that checkout. We reuse its
orchestrator, scenario runner, generation, and revision code without copying
the repository or importing its `policyengine` into Django's Python process.

The React app calls authenticated Django endpoints. Django records runs under
their community and contacts this service with `POLICYKIT_AGENT_TOKEN`.
Credentials stay in backend environment variables. Completed results are
stored in Django; an unfinished run is marked failed if this service restarts.

Each run executes in a separate process with a time limit. This is a local,
trusted-development setup, not isolation for hostile Python code: Brian's
runner uses ordinary `exec`. Do not expose it publicly. Supplied-script runs
receive no credential environment; live generation is disabled unless
`POLICYKIT_AGENT_LIVE_ENABLED=1`.

To enable generation, configure the service with an AWS profile, IAM environment
credentials, or `AWS_BEARER_TOKEN_BEDROCK`; optionally set `AWS_REGION` and
`POLICYKIT_AGENT_MODEL`. No credentials are accepted from the browser. Live
generation uses Brian's sandbox contract. A passing sandbox run does not certify
compatibility with Kevin's deployed script runtime.
