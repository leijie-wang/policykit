import logging

from django.contrib.auth.models import Permission
from django.db import models

logger = logging.getLogger(__name__)

from policyengine.models import (
    CommunityDoc,
    CommunityPlatform,
    CommunityRole,
    CommunityUser,
    GovernableAction,
    Policy,
    ActionType,
    PolicyActionKind,
)


class ConstitutionCommunity(CommunityPlatform):
    """
    CommunityPlatform for the PolicyKit platform. All constitution actions are tied to this CommunityPlatform.
    """

    platform = "constitution"


class ConstitutionAction(GovernableAction):
    kind = PolicyActionKind.CONSTITUTION

    def script_event_data(self):
        """Reviewable request fields without exposing ORM objects or gateway secrets."""
        fields = {field.name for field in self._meta.concrete_fields}
        data = {name: getattr(self, name) for name in ("name", "description", "text", "script_code") if name in fields}
        for name in ("role", "policy", "doc"):
            if hasattr(self, name + "_id"):
                data[name + "_id"] = getattr(self, name + "_id")
        if self.pk and hasattr(self, "permissions"):
            data["permissions"] = [f"{p.content_type.app_label}.{p.codename}" for p in self.permissions.select_related("content_type")]
        if self.pk and hasattr(self, "users"):
            data["users"] = list(self.users.values_list("username", flat=True))
        return data

    class Meta:
        abstract = True


class PolicykitAddIntegration(models.Model):
    """
    Dummy model for permission to add integrations.
    TODO: make this into an executable/governable ConstitutionAction
    """

    class Meta:
        # No database table creation or deletion  \
        # operations will be performed for this model.
        managed = False

        # disable "add", "change", "delete"
        # and "view" default permissions
        default_permissions = ()

        permissions = [("can_add_integration", "Can add platform integration")]


class PolicykitRemoveIntegration(models.Model):
    """
    Dummy model for permission to add integrations.
    TODO: make this into an executable/governable ConstitutionAction
    """

    class Meta:
        # No database table creation or deletion  \
        # operations will be performed for this model.
        managed = False

        # disable "add", "change", "delete"
        # and "view" default permissions
        default_permissions = ()

        permissions = [("can_remove_integration", "Can remove platform integration")]


class PolicykitAddCommunityDoc(ConstitutionAction):
    name = models.TextField()
    text = models.TextField()
    ACTION_NAME = "Add Community Document"

    def __str__(self):
        return "Add Document: " + self.name

    def execute(self):
        CommunityDoc.objects.create(name=self.name, text=self.text, community=self.community.community)

    class Meta:
        permissions = (("can_execute_policykitaddcommunitydoc", "Can execute policykit add community doc"),)


class PolicykitChangeCommunityDoc(ConstitutionAction):
    doc = models.ForeignKey(CommunityDoc, models.SET_NULL, null=True)
    name = models.TextField()
    text = models.TextField()
    ACTION_NAME = "Edit Community Document"
    def __str__(self):
        return "Edit Document: " + self.name

    def execute(self):
        self.doc.name = self.name
        self.doc.text = self.text
        self.doc.save()

    class Meta:
        permissions = (("can_execute_policykitchangecommunitydoc", "Can execute policykit change community doc"),)


class PolicykitDeleteCommunityDoc(ConstitutionAction):
    doc = models.ForeignKey(CommunityDoc, models.SET_NULL, null=True)
    ACTION_NAME = "Delete Community Document"
    def __str__(self):
        if self.doc:
            return "Delete Document: " + self.doc.name
        return "Delete Document: [ERROR: doc not found]"

    def execute(self):
        self.doc.is_active = False
        self.doc.save()

    class Meta:
        permissions = (("can_execute_policykitdeletecommunitydoc", "Can execute policykit delete community doc"),)


class PolicykitRecoverCommunityDoc(ConstitutionAction):
    doc = models.ForeignKey(CommunityDoc, models.SET_NULL, null=True)

    # this action seems to be quite useless as a governable action
    def __str__(self):
        if self.doc:
            return "Recover Document: " + self.doc.name
        return "Recover Document: [ERROR: doc not found]"

    def execute(self):
        self.doc.is_active = True
        self.doc.save()

    class Meta:
        permissions = (("can_execute_policykitrecovercommunitydoc", "Can execute policykit recover community doc"),)


class PolicykitAddRole(ConstitutionAction):
    name = models.CharField("name", max_length=300)
    description = models.TextField(null=True, blank=True, default="")
    permissions = models.ManyToManyField(Permission)
    ACTION_NAME = "Create User Role"
    def __str__(self):
        return "Add Role: " + self.name

    def execute(self):
        role = CommunityRole.objects.create(
            role_name=self.name, description=self.description, community=self.community.community
        )
        for p in self.permissions.all():
            role.permissions.add(p)
        role.save()

    class Meta:
        permissions = (("can_execute_policykitaddrole", "Can execute policykit add role"),)


class PolicykitDeleteRole(ConstitutionAction):
    role = models.ForeignKey(CommunityRole, models.SET_NULL, null=True)
    ACTION_NAME = "Delete User Role"
    def __str__(self):
        if self.role:
            return "Delete Role: " + self.role.role_name
        else:
            return "Delete Role: [ERROR: role not found]"

    def execute(self):
        try:
            self.role.delete()
        except AssertionError:  # Triggers if object has already been deleted
            pass

    class Meta:
        permissions = (("can_execute_policykitdeleterole", "Can execute policykit delete role"),)


class PolicykitEditRole(ConstitutionAction):
    role = models.ForeignKey(CommunityRole, models.SET_NULL, null=True)
    name = models.CharField("name", max_length=300)
    description = models.TextField(null=True, blank=True, default="")
    permissions = models.ManyToManyField(Permission)
    ACTION_NAME = "Edit User Role"
    def __str__(self):
        return "Edit Role: " + self.name

    def execute(self):
        self.role.role_name = self.name
        self.role.description = self.description
        self.role.permissions.clear()
        for p in self.permissions.all():
            self.role.permissions.add(p)
        self.role.save()

    class Meta:
        permissions = (("can_execute_policykiteditrole", "Can execute policykit edit role"),)


class PolicykitAddUserRole(ConstitutionAction):
    role = models.ForeignKey(CommunityRole, models.SET_NULL, null=True)
    users = models.ManyToManyField(CommunityUser)
    ACTION_NAME = "Grant Role to User"
    EXECUTE_VARIABLES = [
        {
            "name": "user",
            "label": "User",
            "entity": "CommunityUser",
            "default": "",
            "is_required": True,
            "prompt": "",
            "type": "string",
            "is_list": False
        },
        {
            "name": "role",
            "label": "Role",
            "entity": "CommunityRole",
            "default": "",
            "is_required": True,
            "prompt": "the role that is granted to the user",
            "is_list": False,
            "type": "string"
        }
    ]

    def __str__(self):
        first_user = self.users.first()
        if self.role and first_user:
            return "Add User: " + str(first_user) + " to Role: " + self.role.role_name
        elif first_user is None:
            return f"Add User: [ERROR: no users] to role {self.role.role_name}"
        else:
            return "Add User to Role: [ERROR: role not found]"

    def execute(self):
        for u in self.users.all():
            self.role.user_set.add(u)

    class Meta:
        permissions = (("can_execute_policykitadduserrole", "Can execute policykit add user role"),)

        


class PolicykitRemoveUserRole(ConstitutionAction):
    role = models.ForeignKey(CommunityRole, models.SET_NULL, null=True)
    users = models.ManyToManyField(CommunityUser)
    ACTION_NAME = "Revoke Role from User"
    EXECUTE_VARIABLES = [
        {
            "name": "user",
            "label": "User",
            "entity": "CommunityUser",
            "default": "",
            "is_required": True,
            "prompt": "",
            "type": "string",
            "is_list": False
        },
        {
            "name": "role",
            "label": "Role",
            "entity": "CommunityRole",
            "default": "",
            "is_required": True,
            "prompt": "the role that is removed from the user",
            "is_list": False,
            "type": "string"
        }
    ]

    def __str__(self):
        if self.role and self.users.all().count() > 0:
            return "Remove User: " + str(self.users.all()[0]) + " from Role: " + self.role.role_name
        else:
            return "Remove User from Role: [ERROR: role not found]"

    def execute(self):
        for u in self.users.all():
            self.role.user_set.remove(u)

    class Meta:
        permissions = (("can_execute_policykitremoveuserrole", "Can execute policykit remove user role"),)


class PolicyEditorAction(ConstitutionAction):
    """A governed change to a policy's complete script."""
    name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    action_types = models.ManyToManyField(ActionType)
    script_code = models.TextField(blank=True, default='')

    class Meta:
        abstract = True

    def save_to_policy(self, policy):
        from django.db import transaction
        from policyengine.script_runtime import install_script_policy
        if not self.script_code.strip():
            raise ValueError('A policy script is required; retired staged edits cannot execute.')
        with transaction.atomic():
            policy.community = self.community.community
            policy.name = self.name
            policy.description = self.description
            policy.script_code = self.script_code
            from policyengine.capabilities import requested_capabilities
            policy.capabilities = requested_capabilities(self.script_code)
            policy.initialized = False
            policy.handler_registry = {}
            policy.save()
            policy.action_types.set(self.action_types.all())
            install_script_policy(policy)


class PolicykitAddPlatformPolicy(PolicyEditorAction):
    def __str__(self):
        return "Add Platform Policy: " + self.name

    def execute(self):
        policy = Policy(kind=Policy.PLATFORM)
        self.save_to_policy(policy)

    class Meta:
        permissions = (("can_execute_addpolicykitplatformpolicy", "Can execute policykit add platform policy"),)


class PolicykitAddConstitutionPolicy(PolicyEditorAction):
    def __str__(self):
        return "Add Constitution Policy: " + self.name

    def execute(self):
        policy = Policy(kind=Policy.CONSTITUTION)
        self.save_to_policy(policy)

    class Meta:
        permissions = (
            ("can_execute_policykitaddconstitutionpolicy", "Can execute policykit add constitution policy"),
        )


class PolicykitAddTriggerPolicy(PolicyEditorAction):
    def __str__(self):
        return "Add Trigger Policy: " + self.name

    def execute(self):
        logger.debug("adding trigger policy....")
        raise ValueError("Trigger policy actions are historical; create a platform policy with subscriptions")
        self.save_to_policy(policy)

    class Meta:
        permissions = (("can_execute_policykitaddtriggerpolicy", "Can execute policykit add trigger policy"),)


class PolicykitChangePlatformPolicy(PolicyEditorAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        return "Change Platform Policy: " + self.name

    def execute(self):
        assert self.policy.kind == Policy.PLATFORM, "Expected platform policy"
        self.save_to_policy(self.policy)

    class Meta:
        permissions = (("can_execute_policykitchangeplatformpolicy", "Can execute policykit change platform policy"),)


class PolicykitChangeConstitutionPolicy(PolicyEditorAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        return "Change Constitution Policy: " + self.name

    def execute(self):
        assert self.policy.kind == Policy.CONSTITUTION, "Expected constitution policy"
        self.save_to_policy(self.policy)

    class Meta:
        permissions = (
            ("can_execute_policykitchangeconstitutionpolicy", "Can execute policykit change constitution policy"),
        )


class PolicykitChangeTriggerPolicy(PolicyEditorAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        return "Change Trigger Policy: " + self.name

    def execute(self):
        raise ValueError("Trigger policy actions are historical; use platform policy actions")
        self.save_to_policy(self.policy)

    class Meta:
        permissions = (("can_execute_policykitchangetriggerpolicy", "Can execute policykit change trigger policy"),)


class PolicykitRemovePlatformPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Remove Platform Policy: " + self.policy.name
        return "Remove Platform Policy: [ERROR: platform policy not found]"

    def execute(self):
        assert self.policy.kind == Policy.PLATFORM, "Expected platform policy"
        self.policy.is_active = False
        self.policy.save()

    class Meta:
        permissions = (("can_execute_policykitremoveplatformpolicy", "Can execute policykit remove platform policy"),)


class PolicykitRemoveConstitutionPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Remove Constitution Policy: " + self.policy.name
        return "Remove Constitution Policy: [ERROR: constitution policy not found]"

    def execute(self):
        assert self.policy.kind == Policy.CONSTITUTION, "Expected constitution policy"
        self.policy.is_active = False
        self.policy.save()

    class Meta:
        permissions = (
            ("can_execute_policykitremoveconstitutionpolicy", "Can execute policykit remove constitution policy"),
        )


class PolicykitRemoveTriggerPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Remove Trigger Policy: " + self.policy.name
        return "Remove Trigger Policy: [ERROR: trigger policy not found]"

    def execute(self):
        raise ValueError("Trigger policy actions are historical; use platform policy actions")
        self.policy.is_active = False
        self.policy.save()

    class Meta:
        permissions = (("can_execute_policykitremovetriggerpolicy", "Can execute policykit remove trigger policy"),)


class PolicykitRecoverPlatformPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Recover Platform Policy: " + self.policy.name
        return "Recover Platform Policy: [ERROR: platform policy not found]"

    def execute(self):
        assert self.policy.kind == Policy.PLATFORM, "Expected platform policy"
        if not self.policy.initialized or not self.policy.script_code.strip():
            raise ValueError('Install a complete script before recovering this policy.')
        self.policy.is_active = True
        self.policy.save()

    class Meta:
        permissions = (
            ("can_execute_policykitrecoverplatformpolicy", "Can execute policykit recover platform policy"),
        )


class PolicykitRecoverConstitutionPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Recover Constitution Policy: " + self.policy.name
        return "Recover Constitution Policy: [ERROR: constitution policy not found]"

    def execute(self):
        assert self.policy.kind == Policy.CONSTITUTION, "Expected constitution policy"
        if not self.policy.initialized or not self.policy.script_code.strip():
            raise ValueError('Install a complete script before recovering this policy.')
        self.policy.is_active = True
        self.policy.save()

    class Meta:
        permissions = (
            ("can_execute_policykitrecoverconstitutionpolicy", "Can execute policykit recover constitution policy"),
        )


class PolicykitRecoverTriggerPolicy(ConstitutionAction):
    policy = models.ForeignKey(Policy, models.SET_NULL, null=True)

    def __str__(self):
        if self.policy:
            return "Recover Trigger Policy: " + self.policy.name
        return "Recover Trigger Policy: [ERROR: trigger policy not found]"

    def execute(self):
        raise ValueError("Trigger policy actions are historical; use platform policy actions")
        if not self.policy.initialized or not self.policy.script_code.strip():
            raise ValueError('Install a complete script before recovering this policy.')
        self.policy.is_active = True
        self.policy.save()

    class Meta:
        permissions = (("can_execute_policykitrecovertriggerpolicy", "Can execute policykit recover trigger policy"),)
