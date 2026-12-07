"""Installation can discover a platform but cannot send or moderate in setup()."""
from policyengine.script_runtime import PlatformAdapter, PolicyScriptError


class InstallationAdapter(PlatformAdapter):
    def __init__(self, adapter):
        self.adapter = adapter
        self.platform = adapter.platform

    def get_channels(self):
        return self.adapter.get_channels()

    def get_user(self, user_id):
        return self.adapter.get_user(user_id)

    def get_message_reactions(self, channel_id, timestamp):
        return self.adapter.get_message_reactions(channel_id, timestamp)

    def count_members(self):
        return self.adapter.count_members()

    def action_classes(self):
        return self.adapter.action_classes()

    def post_message(self, target_id, text, blocks=None, thread_id=None):
        raise PolicyScriptError("Put messaging in an event handler, not setup(ctx)")

    def create_channel(self, name, members=(), private=True):
        raise PolicyScriptError(
            "Open channels in an event handler, not setup(ctx): installation runs "
            "on every reinstall and would leave a new channel behind each time"
        )

    def execute_action(self, action):
        raise PolicyScriptError(
            "Put platform actions in an event handler, not setup(ctx)"
        )
