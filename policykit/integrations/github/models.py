import logging

from django.db import models
from policyengine.models import CommunityPlatform, CommunityUser

logger = logging.getLogger(__name__)


class GithubUser(CommunityUser):
    pass


class GithubCommunity(CommunityPlatform):
    platform = "github"

    team_id = models.CharField("team_id", max_length=150, unique=True)
