Scoped state
============

``ctx.store`` owns policy-wide JSON values; ``run.state`` owns one workflow's
values. Both use the same permission-scoped interface.

.. automodule:: policyengine.state
   :members: StateStore

The retired proposal DataStore is a read-only table mapping in
``policyengine.history.models``. New scripts cannot access it.
