Voting feature
==============

Scripts use ``ctx.votes`` or ``run.votes`` to create independent polls. A run may
have several polls; thresholds and outcomes belong to the script.

.. automodule:: policyengine.features.models
   :members: Vote, Ballot
   :exclude-members: DoesNotExist, MultipleObjectsReturned

The old BooleanVote, NumberVote, ChoiceVote and SelectVote tables are read-only
historical mappings in ``policyengine.history.models``. They are not script APIs.
See ``docs/script-policies.md`` for the current voting contract.
