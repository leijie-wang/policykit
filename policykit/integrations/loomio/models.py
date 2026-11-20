import datetime
import logging

from django.db import models
from policyengine.metagov_app import metagov
from policyengine.models import CommunityPlatform, CommunityUser

logger = logging.getLogger(__name__)


class LoomioUser(CommunityUser):
    pass


class LoomioCommunity(CommunityPlatform):
    platform = "loomio"

    team_id = models.CharField("team_id", max_length=150, unique=True)
