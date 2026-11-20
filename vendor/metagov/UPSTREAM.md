Vendored from https://github.com/metagov/gateway at 41f4f3507c9e7c320f6eaad9a07b0879323340c9.

PolicyKit changes: deliver verified Slack block interactions as platform events. New PolicyKit voting uses its integration-owned provider; upstream governance-process classes remain for historical data and other gateway consumers.


Slack request verification follows https://docs.slack.dev/authentication/verifying-requests-from-slack/
(raw body, HMAC-SHA256 and a five-minute timestamp window). Interactions forward only
public fields; response URLs and tokens are excluded. Original upstream process
classes are retained for old records and other gateway consumers. PolicyKit's new
polls use `policykit.vote.<uuid>.<option>` IDs and its own Slack provider.

Includes the missing Django state migration for the existing `SlackAdvancedVote`
proxy model. This creates no additional table.
