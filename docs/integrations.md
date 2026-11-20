# Platform integrations

Metagov handles platform authentication, API transport and incoming webhook
verification. PolicyKit integrations normalize those occurrences into script
events and provide explicit platform operations. Observing an action does not
implicitly approve, reject or revert it; scripts need the corresponding operation
grant to moderate existing content.

Shared features can define a contract and their own records under
`policyengine/features/`. Each integration can supply a concrete provider. The
current voting feature has one `Vote`/`Ballot` pair; Slack renders the poll and
handles its interactions in `integrations/slack/voting.py`. A run can own multiple
polls, and the script determines their outcomes. Integration-specific features
need not be generalized across all platforms.

The old proposal vote helpers, typed ballot writers and pollers are retired.
Historical tables live only under `policyengine/history/`; scripts cannot access
them. A new provider must use the current feature contract rather than the
historical Proposal model. Discord integration development remains separate from
this cleanup; no stashed integration work was applied.
