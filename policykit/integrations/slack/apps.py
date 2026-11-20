from django.apps import AppConfig


class slackIntegrationConfig(AppConfig):
    name = 'integrations.slack'

    def ready(self):
        import integrations.slack.handlers
        from policyengine.integration_registry import register_adapter
        from integrations.slack.runtime import SlackPlatformAdapter
        register_adapter("slack", SlackPlatformAdapter)
        from policyengine.events import ALIASES
        ALIASES.update({"message_posted": "slack.message", "member_joined_channel": "slack.member_joined_channel",
                        "reaction_added": "slack.reaction_added", "reaction_removed": "slack.reaction_removed"})

        from actstream import registry
        registry.register(self.get_model('SlackUser'))
