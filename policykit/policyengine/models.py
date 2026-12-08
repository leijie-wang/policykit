import json
import logging

from actstream import action as actstream_action
from django.contrib.auth.models import Group, User, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.deletion import CASCADE
from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver
from django.forms import ModelForm
from polymorphic.models import PolymorphicManager, PolymorphicModel

import policyengine.utils as Utils
from policyengine.metagov_app import metagov

logger = logging.getLogger(__name__)


class PolicyActionKind:
    PLATFORM = "platform"
    CONSTITUTION = "constitution"
    TRIGGER = "trigger"


class Community(models.Model):
    """A Community represents a group of users. They may exist on one or more online platforms."""

    metagov_slug = models.SlugField(max_length=36, unique=True, null=True, blank=True)

    def __str__(self):
        prefix = super().__str__()
        return '{} {}'.format(prefix, self.community_name)

    @property
    def community_name(self):
        return self.constitution_community.community_name if self.constitution_community else ''

    def get_roles(self):
        """
        Returns a QuerySet of all roles in the community.
        """
        return self.communityrole_set.all()

    def get_policies(self, is_active=True):
        return Policy.objects.filter(community=self, is_active=is_active).order_by('-modified_at')

    def get_platform_policies(self, is_active=True):
        """
        Returns a QuerySet of all platform policies in the community.
        """
        return Policy.platform_policies.filter(community=self, is_active=is_active).order_by('-modified_at')

    def get_constitution_policies(self, is_active=True):
        """
        Returns a QuerySet of all constitution policies in the community.
        """
        return Policy.constitution_policies.filter(community=self, is_active=is_active).order_by('-modified_at')

    def get_documents(self, is_active=True):
        """
        Returns a QuerySet of all documents in the community.
        """
        return self.communitydoc_set.filter(is_active=is_active)

    @property
    def constitution_community(self):
        from constitution.models import ConstitutionCommunity
        return self.communityplatform_set.instance_of(ConstitutionCommunity).first()

    


    def get_platform_communities(self):
        constitution_community = self.constitution_community
        return CommunityPlatform.objects.filter(community=self).exclude(pk=constitution_community.pk)

    def get_platform_community(self, name: str):
        for p in CommunityPlatform.objects.filter(community=self):
            if p.platform == name:
                return p
        return None

    def get_members(self):
        return CommunityUser.objects.filter(community__community=self).order_by('readable_name')

    def save(self, *args, **kwargs):
        """
        Saves the Community. If community is new, creates it in Metagov and stores the Metagov-generated slug.

        :meta private:
        """
        is_new = True if not self.pk else False
        if is_new and not self.metagov_slug:
            # If this is the first save, create a corresponding community in Metagov
            mg_community = metagov.create_community()
            self.metagov_slug = mg_community.slug
            # logger.debug(f"Created new Metagov community '{self.metagov_slug}' Saving slug in model.")

        super(Community, self).save(*args, **kwargs)

    def get_governable_actions(self):
        # max get 10
        return self.constitution_community.get_governable_actions()[:20]

class CommunityPlatform(PolymorphicModel):
    """A CommunityPlatform represents a group of users on a single platform."""

    platform = None
    """The name of the platform ('Slack', 'Reddit', etc.)."""

    community_name = models.CharField('team_name', max_length=1000)
    """The name of the community."""

    community = models.ForeignKey(Community, on_delete=models.CASCADE)
    """The ``Community`` that this CommunityPlatform belongs to."""

    def __str__(self):
        return self.community_name

    @property
    def metagov_slug(self):
        return self.community.metagov_slug

    @property
    def metagov_plugin(self):
        mg_community = metagov.get_community(self.metagov_slug)
        team_id = getattr(self, "team_id", None)
        return mg_community.get_plugin(self.platform, community_platform_id=team_id)


    def get_governable_actions(self):
        """
        Returns a QuerySet of all governable actions in the community.
        """
        return GovernableAction.objects.filter(community=self)

    def get_roles(self):
        """
        Returns a QuerySet of all roles in the community.
        """
        return self.community.get_roles()

    def get_username_to_readable_name_dict(self):
        """
        Returns a dictionary mapping usernames to readable names.
        """
        return {u.username: str(u) for u in self.get_users()}

    def get_users(self, role_names=None):
        """
        Returns a QuerySet of all users in the community on this platform.
        """
        if role_names:
            # Not efficient, we are doing two queries in order to filter by 'role_name'
            # because it is a field on CommunityRole, but not on Group.
            roles = self.community.get_roles().filter(role_name__in=role_names)
            return CommunityUser.objects.filter(community=self, groups__in=roles).distinct()

        return CommunityUser.objects.filter(community=self)

    def get_users_with_permission(self, permission=None):
        """
        Returns a QuerySet of all users with the given permission
        """
        if permission:
            return CommunityUser.objects.filter(
                        Q(is_superuser=True) |
                        Q(user_permissions__codename=permission) |
                        Q(groups__permissions__codename=permission)
                ).distinct()
        return CommunityUser.objects.filter(community=self)

    def _execute_platform_action(self):
        pass

    def save(self, *args, **kwargs):
        if not self.pk and not hasattr(self, "community"):
            # This is the first platform, so create the parent Community
            self.community = Community.objects.create()

        if not self.pk and not self.platform == "constitution":
            from constitution.models import ConstitutionCommunity
            ConstitutionCommunity.objects.get_or_create(
                community=self.community,
                defaults={'community_name': self.community_name}
            )

        super(CommunityPlatform, self).save(*args, **kwargs)

    def assign_role(self, user, role):
        # user might be username or readable names
        user = Utils.determine_user(self, user)
        role = CommunityRole.objects.filter(community=self.community, role_name=role)
        if user and role.exists():
            role = role.first()
            role.user_set.add(user)

    def remove_role(self, user, role):
        # user might be username or readable names
        user = Utils.determine_user(self, user)
        role = CommunityRole.objects.filter(community=self.community, role_name=role)
        if user and role.exists():
            role = role.first()
            role.user_set.remove(user)

class CommunityRole(Group):
    """CommunityRole"""

    community = models.ForeignKey(Community, models.CASCADE)
    """The community which the role belongs to."""

    role_name = models.TextField('readable_name', max_length=300)
    """The readable name of the role."""

    description = models.TextField(null=True, blank=True, default='')
    """The readable description of the role. May be empty."""

    is_base_role = models.BooleanField(default=False)
    """Whether this is the default role in this community."""

    def __str__(self):
        return str(self.role_name)

    def save(self, *args, **kwargs):

        # Generate a unique group name
        self.name = f"{self.community} : {self.role_name}"

        if self.is_base_role:
            """
            Enforce that each community only has one base role.
            """
            try:
                temp = CommunityRole.objects.get(community=self.community, is_base_role=True)
                if self != temp:
                    raise ValidationError("Cannot add new base role to community")
            except CommunityRole.DoesNotExist:
                pass

        super(CommunityRole, self).save(*args, **kwargs)

class PolymorphicUserManager(UserManager, PolymorphicManager):
    # no-op class to get rid of warnings (issue #270)
    pass

# https://github.com/django-polymorphic/django-polymorphic/issues/9
setattr(User, '_base_objects', User.objects)

class CommunityUser(User, PolymorphicModel):
    """CommunityUser"""

    readable_name = models.CharField('readable_name', max_length=300, null=True)
    """The readable name of the user. May or may not exist."""

    community = models.ForeignKey(CommunityPlatform, models.CASCADE)
    """The community which the user belongs to."""

    access_token = models.CharField('access_token', max_length=300, null=True)
    """The access token which the user uses on login. May or may not exist."""

    is_community_admin = models.BooleanField(default=False)
    """True if the user is an admin. Default is False."""

    avatar = models.CharField('avatar', max_length=500, null=True)
    """The URL of the avatar image of the user. May or may not exist."""

    objects = PolymorphicUserManager()

    def __str__(self):
        return self.readable_name if self.readable_name else self.username

    def find_linked_username(self, platform):
        mg_community = metagov.get_community(self.community.metagov_slug)
        from metagov.core import identity

        users = identity.get_users(
            community=mg_community,
            platform_type=self.community.platform,
            community_platform_id=self.community.team_id,
            platform_identifier=self.username
        )
        logger.debug(f"Users linked to {self}: {users}")
        if len(users) > 1:
            raise Exception("More than 1 matching user found")
        if len(users) == 1:
            for account in users[0]["linked_accounts"]:
                if account["platform_type"] == platform:
                    return account["platform_identifier"]
        return None

    def get_roles(self):
        """
        Returns a list of CommunityRoles containing all of the user's roles.
        """
        user_roles = []
        for r in self.community.get_roles():
            for u in r.user_set.all():
                if u.communityuser.username == self.username:
                    user_roles.append(r)
        return user_roles

    def has_role(self, name):
        """
        Returns True if the user has a role with the specified role_name.

        Parameters
        -------
        name
            The name of the role to check for.
        """
        return self.groups.filter(communityrole__role_name=name).exists()


    @property
    def constitution_community(self):
        """
        The ConstitutionCommunity that this user belongs to.
        """
        from constitution.models import ConstitutionCommunity
        return ConstitutionCommunity.objects.get(community=self.community.community)

    def save(self, *args, **kwargs):
        """
        Saves the user. Note: Only meant for internal use.

        :meta private:
        """
        super(CommunityUser, self).save(*args, **kwargs)

        community = self.community.community # parent community, not platform community.

        # Add user to the base role for this Community.
        # Use "get_or_create" because there might not be a base role yet, if this is a brand new community and a StarterKit has not been selected yet.
        # In that case, the StarterKit will override this base_role when it gets initialized.
        base_role,_ = CommunityRole.objects.get_or_create(community=community, is_base_role=True, defaults={"role_name": "Base Role"})
        base_role.user_set.add(self)

        # Call get_or_create integration admin on each save to ensure that it gets created, even if installer is not a community admin
        integration_admin_role = Utils.get_or_create_integration_admin_role(community)

        # If this user is an admin in the community, give them access to add and remove integrations
        if self.is_community_admin:
            integration_admin_role.user_set.add(self)


class CommunityDoc(models.Model):
    """CommunityDoc"""

    name = models.TextField(null=True, blank=True, default = '')
    """The name of the document."""

    text = models.TextField(null=True, blank=True, default = '')
    """The text within the document."""

    community = models.ForeignKey(Community, models.CASCADE)
    """The community which the document belongs to."""

    is_active = models.BooleanField(default=True)
    """True if the document is active. Default is True."""

    def __str__(self):
        return str(self.name)


class LogAPICall(models.Model):
    """
    Stores a record of an API call being made, and calls on the CommunityPlatform to make the API call.
    The purpose of storing this is so that we can match them with incoming events to see if the event
    originated from a PolicyKit call.

    For example, say PolicyKit made a Slack post on behalf of a user. A moment later, we can an event notification
    from Slack about that new post. We look back at recent LogAPICalls to see if the post was made by us. If it
    was, we ignore the event.
    """
    community = models.ForeignKey(CommunityPlatform, models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True, db_column="proposal_time")
    call_type = models.CharField('call_type', max_length=300)
    # JSON blob of the request payload, which is used for matching the incoming event with recent requests.
    extra_info = models.TextField()

    def __str__(self):
        return f"LogAPICall {self.call_type} ({self.pk})"

    @classmethod
    def make_api_call(cls, community, values, call, action=None, method=None):
        LogAPICall.objects.create(
            community=community,
            call_type=call,
            extra_info=json.dumps(values)
        )
        return community.make_call(call, values=values, action=action, method=method)


class BaseAction(PolymorphicModel):
    """Base Action"""

    community = models.ForeignKey(CommunityPlatform, models.CASCADE, verbose_name='community')
    """The ``CommunityPlatform`` in which the action occurred (or was proposed). If proposed through the PolicyKit app,
    this is the community that the proposing user was authenticated with."""

    initiator = models.ForeignKey(CommunityUser, models.CASCADE, blank=True, null=True)
    """The ``CommunityUser`` who initiated the action. May not exist if initiated by PolicyKit."""

    kind = None
    """Kind of action. One of 'platform' or 'constitution' or 'trigger'. Do not override."""

    # Read-only compatibility link for records created by the retired runtime.
    legacy_data_store = models.OneToOneField("policyengine.DataStore", models.CASCADE, null=True, blank=True, db_column="data_store_id")

    def __str__(self):
        return self._meta.verbose_name.title()

    def description(self):
        # this causes one query per call but we cannot use selected_related with polymorphic models
        # https://github.com/jazzband/django-polymorphic/issues/198
        try:
            upcast = self.get_real_instance()
        except AttributeError:
            upcast = self
        return getattr(upcast, 'ACTION_NAME', str(upcast))

    @property
    def action_type(self):
        """The type of action (such as 'slackpostmessage' or 'policykitaddcommunitydoc')."""
        return self._meta.model_name

    @property
    def _is_reversible(self):
        if self.kind in [PolicyActionKind.TRIGGER, PolicyActionKind.CONSTITUTION]:
            return False
        return self.kind == PolicyActionKind.PLATFORM and self.community_origin

    @property
    def _is_executable(self):
        if self.kind == PolicyActionKind.TRIGGER:
            # Trigger actions can never be executed
            return False

        if self.kind == PolicyActionKind.CONSTITUTION:
            # Constitution actions can always be executed
            return True

        if self.kind == PolicyActionKind.PLATFORM and not self.community_origin:
            # Governable platform actions proposed in the PolicyKit UI can be executed.
            return True

        if self.kind == PolicyActionKind.PLATFORM and self.community_origin and self.community_revert:
            # Governable platform actions that originated on the platform and have previously reverted, can be executed.
            return True

        return False

class GovernableAction(BaseAction, PolymorphicModel):
    """
    Governable action that can be executed and reverted. Constitution actions are governable.
    """
    kind = PolicyActionKind.PLATFORM # should only by overridden by constitiiution app

    ACTION = None
    AUTH = 'app'


    community_revert = models.BooleanField(default=False)
    """True if the action has been reverted."""

    community_origin = models.BooleanField(default=False)
    """True if the action originated on an external platform. False if the action originated in PolicyKit, either from a Policy or being proposed in the PolicyKit web interface."""

    def save(self, *args, **kwargs):
        """
        Saves the governable action. If new, evaluates against current policies.

        :meta private:
        """
        evaluate_action = kwargs.pop("evaluate_action", None)
        should_evaluate = (not self.pk and evaluate_action != False) or evaluate_action
        # logger.debug("GovernableAction::save", extra={"GovernableAction::save.should_evaluate": should_evaluate, "GovernableAction::save.pk": self.pk, "GovernableAction::save.evaluate_action": evaluate_action})

        if should_evaluate:
            can_propose_perm = f"{self._meta.app_label}.add_{self.action_type}"
            can_execute_perm = f"{self._meta.app_label}.can_execute_{self.action_type}"

            should_execute = self.initiator and self.initiator.has_perm(can_execute_perm)
            can_not_propose = self.initiator and not self.initiator.has_perm(can_propose_perm)
            # logger.debug("GovernableAction::save executing?", extra={"GovernableAction::save.should_execute": should_execute, "GovernableAction::save.initiator": self.initiator, "GovernableAction::save.can_execute_perm": can_execute_perm, "GovernableAction::save.can_not_propose": can_not_propose})
            if should_execute:
                # logger.debug("GovernableAction::execute")
                self.execute()  # Explicit permission to execute bypasses request evaluation.
                super(GovernableAction, self).save(*args, **kwargs)
                # logger.debug("GovernableAction::evaluate")
                ExecutedActionTriggerAction.from_action(self).evaluate()
            elif can_not_propose:
                if self._is_reversible:
                    logger.debug(f"{self.initiator} does not have permission to propose action {self.action_type}: reverting")
                    super(GovernableAction, self).save(*args, **kwargs)
                    self._revert()
                    actstream_action.send(self, verb='was reverted due to lack of permissions', community_id=self.community.id, action_codename=self.action_type)
                else:
                    logger.debug(f"{self.initiator} does not have permission to propose action {self.action_type}: doing nothing")

            else:
                super(GovernableAction, self).save(*args, **kwargs)

                from policyengine import engine
                engine.evaluate_action(self)

        super(GovernableAction, self).save(*args, **kwargs)

    def _revert(self, values=None, call=None, method=None):
        """
        Reverts the action.
        """
        if call:
            LogAPICall.make_api_call(self.community, values or {}, call, method=method)
        self.community_revert = True
        self.save()

    def revert(self):
        """ wrapper of the _revert, so that we can revert an action in the policykit codes"""
        if not self.community_revert:
            self._revert()

    def execute(self):
        """
        Executes the action.
        """
        if self.community_revert:
            self.community._execute_platform_action(self)
            self.community_revert = False

class TriggerAction(BaseAction, PolymorphicModel):
    """Trigger Action"""
    kind = PolicyActionKind.TRIGGER

    class Meta:
        abstract = True

    def evaluate(self):
        from policyengine import engine
        return engine.evaluate_action(self)

class ExecutedActionTriggerAction(TriggerAction):
    """Represents a GovernableAction that has passed"""
    action = models.ForeignKey(GovernableAction, on_delete=CASCADE)

    @staticmethod
    def from_action(action):
        return ExecutedActionTriggerAction(
            action=action,
            community=action.community,
            initiator=action.initiator
        )

    def __str__(self):
        return f"Trigger: {self.action._meta.verbose_name.title()}"


class WebhookTriggerAction(TriggerAction):
    """Represents a Trigger action from any webhook event.
    Data about the event can be accessed through the data property."""
    event_type = models.CharField(max_length=50, blank=True, null=True)
    data = models.JSONField(blank=True, null=True)
    #add platform_name "source"
    #add platform_community_platform_id

    def __str__(self):
        return f"Trigger: {self.event_type}"

class PlatformPolicyManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(kind=Policy.PLATFORM)

class ConstitutionPolicyManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(kind=Policy.CONSTITUTION)

class Policy(models.Model):
    """A community policy implemented by one event-driven Python script."""

    PLATFORM = 'platform'
    CONSTITUTION = 'constitution'
    POLICY_KIND = [
        (PLATFORM, 'platform'),
        (CONSTITUTION, 'constitution')
    ]

    kind = models.CharField(choices=POLICY_KIND, max_length=30)
    """Governance scope: platform or constitution. Event triggering is a subscription concern."""

    community = models.ForeignKey(Community, models.CASCADE, null=True)
    """The community which the policy belongs to."""

    name = models.CharField(max_length=100)
    """The name of the policy."""

    description = models.TextField(null=True, blank=True)
    """The description of the policy. May be empty."""

    is_active = models.BooleanField(default=True)
    """True if the policy is active. Default is True."""

    modified_at = models.DateTimeField(auto_now=True)
    """Datetime object representing the last time the policy was modified."""

    script_code = models.TextField(blank=True, default='')
    """Python script defining setup(ctx) and any event/schedule handlers it registers."""

    initialized = models.BooleanField(default=False)
    """True once this policy has been installed at least once.

    Its only job is to make install_script_policy() idempotent: called again
    without force=True it returns early instead of running setup() twice.
    setup() is where listeners get registered, so running it twice would
    double every handler and answer each message twice."""

    handler_registry = models.JSONField(default=dict, blank=True)
    """{event_type: [handler name, ...]}, written once at install.

    A SUMMARY FOR PEOPLE, not a routing table. Nothing in the delivery path
    reads it; events reach handlers through EventSubscription rows, which hold
    the filters this does not. It exists so the UI can answer "what does this
    policy listen to" without parsing the script, and so an install can report
    what it registered. If it ever disagrees with the subscription rows, the
    rows are right."""

    configuration = models.JSONField(default=dict, blank=True)
    """Per-install settings the script reads as ctx.config, e.g.
    {"channel": "C04...", "threshold": 2}.

    The point is that the same script can govern two channels with two
    different thresholds, so an example policy is committed with no site
    details baked into it. Snapshotted into the revision at install, so
    editing this draft does not change what a running process reads."""

    from policyengine.runtime_models import default_capabilities
    capabilities = models.JSONField(default=default_capabilities)
    """Operations this policy is allowed to perform, checked on every call.

    Two different jobs. The defaults (own state, listeners, timers, messages,
    voting) are a blast radius: a policy can never touch another policy's
    state or runs, whatever is listed here. The non-defaults are a review
    surface -- "action:slack_post_message" or "governance.decide" appear only
    if the script actually calls for them, so a human reviewing a generated
    policy reads a short list of powers instead of reading the script.
    capabilities.requested_capabilities() derives the list from the AST before
    installation; runtime_context._require() enforces it afterwards."""

    active_revision = models.ForeignKey("PolicyRevision", models.SET_NULL, null=True, blank=True, related_name="+")
    """The published revision currently governing. script_code above is a
    DRAFT -- editable through the API at any time -- and is never executed.
    This is the frozen copy that is."""

    # Managers
    objects = models.Manager()
    platform_policies = PlatformPolicyManager()
    constitution_policies = ConstitutionPolicyManager()

    def __str__(self):
        return f"{self.kind.capitalize()} Policy: {self.name}"


class PolicyMigrationArchive(models.Model):
    """Source snapshots from the retired staged runtime; never executed."""
    source_model = models.CharField(max_length=100)
    source_pk = models.PositiveIntegerField()
    data = models.JSONField(default=dict)

    class Meta:
        unique_together = ('source_model', 'source_pk')


class StateEntry(models.Model):
    """One scoped JSON value, shared storage mechanism for policy and run state."""
    run = models.ForeignKey("PolicyRun", models.CASCADE, null=True, related_name="state_entries")
    namespace = models.CharField(max_length=100, default="script")
    policy = models.ForeignKey('Policy', models.CASCADE, related_name='store_entries')
    key = models.CharField(max_length=255)
    value = models.JSONField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["policy", "namespace", "key"], condition=models.Q(run__isnull=True), name="unique_policy_state_key"),
            models.UniqueConstraint(fields=["policy", "run", "namespace", "key"], condition=models.Q(run__isnull=False), name="unique_run_state_key"),
        ]

    def __str__(self):
        return f"StateEntry({self.policy_id}, {self.run_id}, {self.key})"


class ScheduledCallback(models.Model):
    """
    One durably-recorded ctx.schedule() call.

    Holds data, never a Python object: the callable is stored as the name of a
    top-level function in the policy's own script, re-resolved at fire time by
    re-executing that script. That is why ctx.schedule() rejects closures,
    lambdas and bound methods -- none of them can be reconstructed from a name.
    """

    policy = models.ForeignKey('Policy', models.CASCADE, related_name='scheduled_callbacks')
    revision = models.ForeignKey("PolicyRevision", models.PROTECT, null=True)
    run = models.ForeignKey("PolicyRun", models.CASCADE, null=True, related_name="callbacks")
    request = models.ForeignKey("ActionRequest", models.SET_NULL, null=True)
    # The occurrence this callback was scheduled from, so that every handler
    # in the system can take the same (event, ctx) arguments.
    event = models.ForeignKey("PolicyEvent", models.SET_NULL, null=True)
    cancelled_at = models.DateTimeField(null=True)
    # Historical callback link; new callbacks use run/request.
    legacy_proposal = models.ForeignKey("policyengine.Proposal", models.SET_NULL, null=True, blank=True, db_column="proposal_id")
    run_at = models.DateTimeField()
    function_name = models.CharField(max_length=255)
    # Retained for archived rows only; ctx.schedule() takes no arguments now.
    args = models.JSONField(default=list)
    fired_at = models.DateTimeField(null=True, blank=True)
    """Set when the poller has claimed and run this row. Null means still due."""

    error = models.TextField(blank=True, default='')
    """Traceback if the callback raised. Still counts as fired -- the poller
    does not retry, so one bad callback can't wedge the queue."""

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['fired_at', 'run_at'])]

    def __str__(self):
        return f"ScheduledCallback({self.policy_id}, {self.function_name}, {self.run_at})"


class GovernableActionForm(ModelForm):
    class Meta:
        model = GovernableAction
        exclude = [
            "legacy_data_store",
            "initiator",
            "community",
            "community_revert",
            "community_origin",
        ]

    def __init__(self, *args, **kwargs):
        super(GovernableActionForm, self).__init__(*args, **kwargs)
        self.label_suffix = ''

##### Pre-delete and post-delete signal receivers

@receiver(pre_delete, sender=Community)
def pre_delete_community(sender, instance, **kwargs):
    # Before deleting a Community, use non_polymorphic to delete all related CommunityPlatforms.
    # This is necessary to delete without hitting some db relation bug that comes up.
    CommunityPlatform.objects.non_polymorphic().filter(community=instance).delete()


@receiver(pre_delete, sender=CommunityPlatform)
def pre_delete_community_platform(sender, instance, **kwargs):
    # Before deleting a CommunityPlatform, use non_polymorphic to delete all related actions.
    # This is necessary to delete without hitting some db relation bug that comes up.
    GovernableAction.objects.non_polymorphic().filter(community=instance).delete()

@receiver(post_delete, sender=Community)
def post_delete_community(sender, instance, **kwargs):
    # After deleting a Community, delete it in Metagov too.
    if instance.metagov_slug:
        metagov.get_community(instance.metagov_slug).delete()

@receiver(post_delete, sender=CommunityPlatform)
def post_delete_community_platform(sender, instance, **kwargs):
    # After deleting a CommunityPlatform, delete the Metagov Plugin associated with it (if any)
    try:
        plugin = instance.metagov_plugin
    except Exception:
        # Some CommunityPlatforms don't have associated metagov plugins, ignore
        return

    plugin.delete()

# Register runtime and optional feature records with the same Django app.
from policyengine.runtime_models import (PolicyRevision, PolicyEvent, PolicyRun, EventSubscription,
    EventDelivery, SubscriptionFilter, ActionRequest, ActionAuthority, PolicyDiagnostic)
from policyengine.features import models as _feature_models
# Historical tables remain registered only for migrations and archive inspection.
from policyengine.history import models as _history_models
