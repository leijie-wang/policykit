import logging

from django.dispatch import receiver
from integrations.github.models import GithubCommunity, GithubUser
from metagov.core.signals import platform_event_created
from metagov.plugins.github.models import Github

logger = logging.getLogger(__name__)


@receiver(platform_event_created, sender=Github)
def github_event_receiver(sender, instance, event_type, data, initiator, **kwargs):
    logger.debug(f"Received {event_type} event from {instance}")
