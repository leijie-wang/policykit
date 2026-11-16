import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { queryClient } from "../query";
import {
  Input,
  TextArea,
} from "../react-aria-components-tailwind-starter/field";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { Modal } from "../react-aria-components-tailwind-starter/modal";
import {
  Dialog,
  DialogBody,
  DialogHeader,
  DialogCloseButton,
  DialogTrigger,
} from "../react-aria-components-tailwind-starter/dialog";
import { Notice, SelectField } from "../components/ui/layout";
type Role = {
  id: number;
  name: string;
  description: string;
  is_base_role: boolean;
  permissions: number[];
};
type RolesData = {
  roles: Role[];
  permissions: {
    id: number;
    name: string;
  }[];
};
export function RoleEditor() {
  const roles = useQuery({
    queryKey: ["roles"],
    queryFn: () => api<RolesData>("/api/app/roles"),
  });
  const [role, setRole] = useState<Partial<Role>>({
    name: "",
    description: "",
    permissions: [],
  });
  const save = useMutation({
    mutationFn: (remove: boolean) =>
      api("/api/app/roles", {
        method: "POST",
        body: JSON.stringify({
          ...role,
          operation: remove ? "remove" : role.id ? "change" : "add",
        }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  return (
    <div className="role-form">
      <SelectField
        aria-label="Role to edit"
        value={role.id || ""}
        onChange={(e) =>
          setRole(
            roles.data?.roles.find(
              (item) => item.id === Number(e.target.value),
            ) || { name: "", description: "", permissions: [] },
          )
        }
      >
        <option value="">Create a role</option>
        {roles.data?.roles.map((item) => (
          <option value={item.id} key={item.id}>
            {item.name}
          </option>
        ))}
      </SelectField>
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(false);
        }}
      >
        <label htmlFor="role-name">Role name</label>
        <Input
          id="role-name"
          value={role.name || ""}
          onChange={(e) => setRole({ ...role, name: e.target.value })}
          required
        />
        <label htmlFor="role-description">Description</label>
        <TextArea
          id="role-description"
          value={role.description || ""}
          onChange={(e) => setRole({ ...role, description: e.target.value })}
        />
        <details>
          <summary>Permissions ({role.permissions?.length || 0})</summary>
          <div className="permissions-list">
            {roles.data?.permissions.map((permission) => (
              <label key={permission.id}>
                <input
                  type="checkbox"
                  checked={role.permissions?.includes(permission.id) || false}
                  onChange={(e) =>
                    setRole({
                      ...role,
                      permissions: e.target.checked
                        ? [...(role.permissions || []), permission.id]
                        : role.permissions?.filter(
                            (id) => id !== permission.id,
                          ),
                    })
                  }
                />{" "}
                {permission.name}
              </label>
            ))}
          </div>
        </details>
        <div className="button-row">
          <Button isDisabled={save.isPending} type="submit" variant="solid">
            Propose {role.id ? "role changes" : "new role"}
          </Button>
          {role.id && !role.is_base_role && (
            <Button
              type="button"
              isDisabled={save.isPending}
              onPress={() => save.mutate(true)}
              variant="outline"
            >
              Propose removal
            </Button>
          )}
        </div>
      </form>
      {save.isSuccess && (
        <Notice role="status" tone="info">
          Role change proposed.
        </Notice>
      )}
      {(roles.error || save.error) && (
        <Notice role="alert" tone="error">
          {(roles.error || save.error)?.message}
        </Notice>
      )}
    </div>
  );
}
export function RoleAssignment() {
  const roles = useQuery({
    queryKey: ["roles"],
    queryFn: () => api<RolesData>("/api/app/roles"),
  });
  const members = useQuery({
    queryKey: ["members", "/api/members"],
    queryFn: () =>
      api<{
        members: {
          id: number;
          name: string;
        }[];
      }>("/api/members"),
  });
  const [memberId, setMemberId] = useState("");
  const [roleId, setRoleId] = useState("");
  const [operation, setOperation] = useState("Add");
  const assign = useMutation({
    mutationFn: () =>
      api("/api/members", {
        method: "PUT",
        body: JSON.stringify({
          action: operation,
          role: Number(roleId),
          members: [Number(memberId)],
        }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  return (
    <div className="role-form">
      <p className="muted">
        Role changes follow the community’s approval process.
      </p>
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          assign.mutate();
        }}
      >
        <label htmlFor="assignment-member">Member</label>
        <SelectField
          id="assignment-member"
          value={memberId}
          onChange={(e) => setMemberId(e.target.value)}
          required
        >
          <option value="">Choose a member</option>
          {members.data?.members.map((member) => (
            <option key={member.id} value={member.id}>
              {member.name}
            </option>
          ))}
        </SelectField>
        <label htmlFor="assignment-role">Role</label>
        <SelectField
          id="assignment-role"
          value={roleId}
          onChange={(e) => setRoleId(e.target.value)}
          required
        >
          <option value="">Choose a role</option>
          {roles.data?.roles.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <label htmlFor="assignment-operation">Change</label>
        <SelectField
          id="assignment-operation"
          value={operation}
          onChange={(e) => setOperation(e.target.value)}
        >
          <option>Add</option>
          <option>Remove</option>
        </SelectField>
        <Button
          className="actions-spacing"
          isDisabled={assign.isPending}
          type="submit"
          variant="solid"
        >
          Propose assignment
        </Button>
      </form>
      {assign.isSuccess && (
        <Notice role="status" tone="info">
          Assignment proposed.
        </Notice>
      )}
      {assign.error && (
        <Notice role="alert" tone="error">
          {assign.error.message}
        </Notice>
      )}
    </div>
  );
}
export function RoleDialogButton({
  assignment = false,
}: {
  assignment?: boolean;
}) {
  const title = assignment ? "Assign a role" : "Manage roles";
  return (
    <DialogTrigger>
      <Button variant="outline">{title}</Button>
      <Modal size="lg">
        <Dialog>
          <DialogHeader>{title}</DialogHeader>
          <DialogCloseButton />
          <DialogBody>
            {assignment ? <RoleAssignment /> : <RoleEditor />}
          </DialogBody>
        </Dialog>
      </Modal>
    </DialogTrigger>
  );
}
