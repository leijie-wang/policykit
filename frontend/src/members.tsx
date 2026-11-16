import { DataTable, Page, PageHeading } from "./components/ui/layout";
import { RoleDialogButton } from "./pages/Roles";
import { useMemo } from "react";
import { useSession } from "./session";
// dont import SVG files directly because of issue with loading static assets in dev mode
// BC can't load from insecure URL, proxying dev server is annoying, and can't inline them
import { useData } from "./query";

type MembersRoleSummary = {
  id: number;
  name: string;
  user_ids: number[];
};

type MemberSummary = {
  id: number;
  name: string;
  avatar: string;
};

type Members = {
  members: MemberSummary[];
  roles: MembersRoleSummary[];
};

export function MembersTable() {
  const data = useData<Members>("/api/members", "members");

  const userToRoles: Map<number, string[]> = useMemo(() => {
    if (!data) {
      return new Map();
    }
    const userToRoles = new Map();
    for (const role of data.roles) {
      for (const user_id of role.user_ids) {
        if (!userToRoles.has(user_id)) {
          userToRoles.set(user_id, []);
        }
        userToRoles.get(user_id)!.push(role.name);
      }
    }
    return userToRoles;
  }, [data]);

  if (!data) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 h-32">
        <p className="text-grey-dark">Loading...</p>
      </div>
    );
  }
  return (
    <DataTable className="members-table">
      <thead>
        <tr>
          <th className="text-left">Name</th>
          <th className="text-left">Roles</th>
        </tr>
      </thead>
      <tbody>
        {/* Sort by number of roles */}
        {data.members
          .toSorted(
            (a, b) =>
              (userToRoles.get(b.id) || []).length -
              (userToRoles.get(a.id) || []).length,
          )
          .map((member) => (
            <tr key={member.id}>
              <td>
                <span className="text-grey-dark">{member.name}</span>
              </td>
              <td>{(userToRoles.get(member.id) || []).join(", ")}</td>
            </tr>
          ))}
      </tbody>
    </DataTable>
  );
}

export function Members() {
  const session = useSession();
  return (
    <Page>
      <PageHeading
        title="Members"
        actions={
          session.data?.user?.is_admin && (
            <div className="button-row">
              <RoleDialogButton />
              <RoleDialogButton assignment />
            </div>
          )
        }
      />
      <MembersTable />
    </Page>
  );
}
