import logging
from policyengine.models import PolicyActionKind

logger = logging.getLogger(__name__)


def avatar_url(user_info):
    if not user_info["avatar"]:
        return None
    return f"https://cdn.discordapp.com/avatars/{user_info['id']}/{user_info['avatar']}.png"


def get_discord_user_fields(user_info):
    """
    Get DiscordUser fields from Discord's User object
    """
    return {
        "readable_name": user_info["username"],
        "avatar": avatar_url(user_info),
    }
