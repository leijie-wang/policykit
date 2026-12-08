# Known issues

Open problems that are understood but not fixed. Each names the code and what
goes wrong, so nobody builds on top of one by accident. Fix or delete an entry;
do not let it rot.

## Security

These three are inherited from the pre-refactor codebase, not introduced by the
script-policy work. All three are reachable on any deployment that exposes the
app to the internet, which the ngrok development profile does. **Take the tunnel
down when you are not actively testing** (`.local/script-policy-dev down`) until
they are fixed.

### 1. Slack login trusts an unverified token (critical)

`integrations/slack/auth_backends.py` — `SlackBackend.authenticate` reads
`user_token`, `user_id` and `team_id` from the query string and never checks the
token with Slack. It looks the user up with the *community's* bot token, so any
real member id works:

```
GET /authenticate_user/?user_token=anything&user_id=<a real member>&team_id=<the workspace>
```

logs the caller in as that member. Every member of a workspace knows other
members' ids, so this is not a theoretical attack.

Fix direction: verify the token with Slack (`auth.test`) and require that the
token's own user matches `user_id`, before `authenticate()` returns a user. The
`# TODO(issue): stop passing user id and token` comment in
`integrations/slack/views.py` is about the same design.

### 2. Installation callback grants admin without proving the install (critical)

`integrations/slack/views.py`, in `slack_install` — the callback sets
`is_community_admin = True` and stores an access token for whoever `user_id`
names, using a `user_token` taken from the request. Nothing proves the request
completed the OAuth flow, so a direct or replayed request can create a
community, overwrite tokens, or make a member an administrator.

Fix direction: bind the finish step to a verified OAuth state parameter and to
the installation result Slack returns, then confirm that user is a workspace
admin.

### 3. Community documents bypass governance (moderate)

`policyengine/api_views.py` — `community_doc` is guarded by `IsAuthenticated`
and nothing else, so any signed-in member can create or overwrite any of their
community's documents. `constitution/models.py` defines
`PolicykitAddCommunityDoc` and `PolicykitChangeCommunityDoc` as governable
actions precisely so document changes can be subject to policy; this endpoint
goes around them.

Fix direction: decide who may edit a document directly, then enforce it — or
route edits through the constitution actions so a policy can decide.

## Engine

### No per-run handler serialisation

Two near-simultaneous events for one run can both execute its handler, so both
can observe "threshold not yet reached" and act on it. `record_ballot` is safe
under concurrency; the *handler* is not. This is why `04_deadline_vote` treats
its status check as a check rather than a lock.

Fix direction: take the run's row lock for the duration of a delivery, the way
`record_ballot` takes the policy's.

## Tooling

- `npm run lint` reports 13 errors in bundled React Aria code. That is vendored
  third-party source; configure lint to ignore it rather than editing it.
- Two browser tests assert behaviour that changed in this refactor. They need
  rewriting, not fixing in the app.
