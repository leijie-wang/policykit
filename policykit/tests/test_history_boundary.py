from django.test import TestCase
from policyengine import models
from policyengine.history.models import Proposal, BooleanVote


class HistoryBoundaryTests(TestCase):
    def test_historical_records_cannot_be_created_or_changed(self):
        for model in (Proposal, BooleanVote):
            with self.subTest(model=model.__name__):
                with self.assertRaisesMessage(RuntimeError, "read-only"):
                    model.objects.create()
                with self.assertRaisesMessage(RuntimeError, "read-only"):
                    model.objects.all().delete()
        with self.assertRaisesMessage(RuntimeError, "read-only"):
            Proposal.objects.update(status="passed")
        self.assertFalse(Proposal.objects.exists())

    def test_current_models_do_not_offer_retired_execution_helpers(self):
        for name in (
            "Proposal",
            "DataStore",
            "PolicyStoreEntry",
            "UserVote",
            "BooleanVote",
            "NumberVote",
            "ChoiceVote",
            "SelectVote",
        ):
            self.assertFalse(hasattr(models, name), name)
        self.assertFalse(hasattr(Proposal, "_pass_evaluation"))
        self.assertFalse(hasattr(Proposal, "get_yes_votes"))
