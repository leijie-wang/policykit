import {
  Badge,
  DataTable,
  Page,
  PageHeading,
  Panel,
} from "./components/ui/layout";
import { Link, useNavigate } from "react-router-dom";
import { JSX, useCallback, useContext, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import CancelIcon from "./components/CancelIcon";
import PoliciesEmptyIcon from "./components/PoliciesEmptyIcon";
import { queryClient, useData } from "./query";
import {
  Dialog,
  DialogBody,
  DialogCloseButton,
  DialogFooter,
  DialogHeader,
  DialogTrigger,
} from "./react-aria-components-tailwind-starter/dialog";
import { Button } from "./react-aria-components-tailwind-starter/button";
import { Modal } from "./react-aria-components-tailwind-starter/modal";
import { Form } from "./react-aria-components-tailwind-starter/form";
import {
  FieldError,
  Input,
  Label,
  TextArea,
  TextField,
} from "./react-aria-components-tailwind-starter/field";
import { csrfHeaders } from "./csrf";
import { OverlayTriggerStateContext } from "react-aria-components";
type PolicySummary = {
  id: number;
  name: string;
  description: string;
  is_draft?: boolean;
};
type ActionSummary = {
  id: number;
  action_type: string;
  description: string;
};
type InitiatorSummary = {
  id: number;
  readable_name: string;
};
type ProposalSummary = {
  is_preview?: boolean;
  id: number;
  status: string;
  evaluation_error?: string;
  proposal_time: string;
  is_vote_closed: boolean;
  action: ActionSummary;
  initiator: InitiatorSummary | null;
  policy: PolicySummary;
};
type CommunityDoc = {
  id: number;
  name: string;
  text: string;
};
type DashboardRoleSummary = {
  id: number;
  name: string;
  description: string;
  number_of_members: number;
};
type CommunityDashboard = {
  roles: DashboardRoleSummary[];
  community_docs: CommunityDoc[];
  runs?: {
    id: string;
    policy_id: number;
    policy_name: string;
    label?: string;
    status: string;
    created_at: string;
    revision: number;
  }[];
  action_requests?: {
    id: number;
    action: string;
    status: string;
    policy: string;
  }[];
  platform_policies: PolicySummary[];
  constitution_policies: PolicySummary[];
  pending_proposals: ProposalSummary[];
  completed_proposals: ProposalSummary[];
  name: string;
};
function useDashboardData(): CommunityDashboard | undefined {
  return useData<CommunityDashboard>("/api/dashboard", "data");
}
export function Welcome() {
  const name = useDashboardData()?.name || "...";
  const [show, setShow] = useState(true);
  const hide = useCallback(() => setShow(false), [setShow]);
  if (!show) {
    return <></>;
  }
  return (
    <Panel className="welcome-panel">
      <div className="panel-heading">
        <h2>Welcome to {name}'s governance dashboard</h2>
        <Button
          onClick={hide}
          aria-label="Dismiss welcome"
          type="button"
          variant="plain"
          isIconOnly
        >
          <CancelIcon className="stroke-primary-dark" />
        </Button>
      </div>
      <p className="mb-6">
        If you have any questions or need help getting started, don't hesitate
        to reach out. We're here to help you build and evolve a thriving online
        community.
      </p>
      <div className="flex justify-end ">
        <Button asChild variant="solid">
          <a
            href="https://docs.google.com/forms/d/e/1FAIpQLSdB_BE_iKX8TaPXHkBK_t0I8lSnux_IEtV0w4Fy7zqDqFyVtQ/viewform?usp=sf_link"
            target="_blank"
            rel="noopener noreferrer"
          >
            Share your feedback
          </a>
        </Button>
      </div>
    </Panel>
  );
}
export function GuidelinesModal({
  id,
  text,
  name,
  onSaved,
}: {
  onSaved?: () => void;
  id: number | null;
  text: string;
  name: string;
}) {
  const [editedName, setEditedName] = useState<null | string>(null);
  const [editedText, setEditedText] = useState<null | string>(null);
  const dialogState = useContext(OverlayTriggerStateContext);
  const mutation = useMutation({
    mutationFn: (data: {
      id: number | null;
      text: string | null;
      name: string | null;
    }) =>
      fetch("/api/community_doc", {
        method: id === null ? "POST" : "PUT",
        headers: {
          "Content-Type": "application/json",
          ...csrfHeaders(),
        },
        body: JSON.stringify(data),
      }).then(async (response) => {
        if (!response.ok) {
          throw new Error(await response.text());
        }
      }),
    onSuccess: () => {
      if (onSaved) onSaved();
      else dialogState?.close();
      queryClient.invalidateQueries({ queryKey: ["data"] });
    },
  });
  return (
    <>
      <DialogHeader>
        {id === null ? "Add Community Document" : "Edit Community Document"}
      </DialogHeader>
      <DialogCloseButton />
      <DialogBody>
        <Form
          className="py-4"
          id="community-document-form"
          onSubmit={(event) => {
            event.preventDefault();
            mutation.mutate({
              id,
              text: editedText ?? text,
              name: editedName ?? name,
            });
          }}
          validationErrors={
            mutation.error ? { text: mutation.error.message } : {}
          }
        >
          <TextField isRequired>
            <Label className="ms-auto">Name</Label>
            <Input
              value={editedName === null ? name : editedName}
              onChange={(e) => setEditedName(e.target.value)}
            ></Input>
          </TextField>
          <TextField isRequired name={"text"}>
            <Label className="ms-auto">Text</Label>
            <TextArea
              value={editedText === null ? text : editedText}
              onChange={(e) => setEditedText(e.target.value)}
            ></TextArea>
            <FieldError className="col-span-3 col-start-2" />
          </TextField>
        </Form>
      </DialogBody>
      <DialogFooter>
        <Button
          isDisabled={
            (editedText === null && editedName === null) || mutation.isPending
          }
          form="community-document-form"
          type="submit"
          variant="solid"
          size="sm"
        >
          {mutation.isPending
            ? id === null
              ? "Adding..."
              : "Saving..."
            : id === null
              ? "Add"
              : "Save"}
        </Button>
      </DialogFooter>
    </>
  );
}
export function Guidelines() {
  const data = useDashboardData();
  const docs = data?.community_docs;
  const [selectedDoc, setSelectedDoc] = useState<CommunityDoc | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  let guidelinesElement;
  if (!docs) {
    guidelinesElement = (
      <div className="flex flex-col items-center justify-center gap-4 h-32">
        <p className="text-grey-dark">Loading...</p>
      </div>
    );
  } else {
    if (docs.length === 0) {
      guidelinesElement = (
        <div className="flex flex-col items-center justify-center gap-4 h-32">
          <PoliciesEmptyIcon />
          <p className="text-grey-dark">
            No community documents are currently available.
          </p>
        </div>
      );
    } else {
      guidelinesElement = (
        <DashboardTable
          rows={docs.map((doc) => ({
            title: doc.name,
            description: doc.text,
            details: <></>,
            onClick: () => {
              setSelectedDoc(doc);
              setIsModalOpen(true);
            },
          }))}
        />
      );
    }
  }
  return (
    <Panel>
      <div className="panel-heading">
        <h2>Community Guidelines</h2>
        <DialogTrigger>
          <Button onPress={() => setIsAddModalOpen(true)} variant="solid">
            Add
          </Button>
          <Modal
            size="md"
            classNames={{ modalOverlay: "z-100" }}
            isOpen={isAddModalOpen}
            onOpenChange={setIsAddModalOpen}
          >
            <Dialog>
              <GuidelinesModal
                id={null}
                text=""
                name=""
                onSaved={() => setIsAddModalOpen(false)}
              />
            </Dialog>
          </Modal>
        </DialogTrigger>
      </div>
      {guidelinesElement}
      {selectedDoc && (
        <Modal
          size="md"
          classNames={{ modalOverlay: "z-100" }}
          isOpen={isModalOpen}
          onOpenChange={setIsModalOpen}
        >
          <Dialog>
            <GuidelinesModal
              key={selectedDoc.id}
              onSaved={() => setIsModalOpen(false)}
              id={selectedDoc.id}
              text={selectedDoc.text}
              name={selectedDoc.name}
            />
          </Dialog>
        </Modal>
      )}
    </Panel>
  );
}
export function Policies({
  policies,
  type,
}: {
  policies: undefined | PolicySummary[];
  type: string | null;
}) {
  let policiesElement;
  if (!policies) {
    policiesElement = (
      <div className="flex flex-col items-center justify-center gap-4 h-32">
        <p className="text-grey-dark">Loading...</p>
      </div>
    );
  } else {
    if (policies.length == 0) {
      policiesElement = (
        <div className="flex flex-col items-center justify-center gap-4 h-32">
          <PoliciesEmptyIcon />
          <p className="text-grey-dark">No Policies yet</p>
        </div>
      );
    } else {
      policiesElement = (
        <DashboardTable
          rows={policies.map((policy) => ({
            title: policy.name,
            description: policy.description,
            details: policy.is_draft ? <Badge>Draft</Badge> : <></>,
            url: `/policies/${policy.id}`,
          }))}
        />
      );
    }
  }
  const header = type ? `${type} Policies` : "Policies";
  return (
    <Panel>
      <div className="panel-heading">
        <h2>{header}</h2>
        {
          <Button asChild variant="solid">
            <Link
              to={`/policies/new?kind=${type ? "constitution" : "platform"}`}
              aria-label={type ? "Add constitutional policy" : "Add policy"}
            >
              Add
            </Link>
          </Button>
        }
      </div>

      {policiesElement}
    </Panel>
  );
}
type DashboardTableRow = {
  title: string;
  description: string;
  details: JSX.Element;
  url?: string;
  onClick?: () => void;
};
export function DashboardTable({ rows }: { rows: DashboardTableRow[] }) {
  const navigate = useNavigate();
  return (
    <DataTable className="dashboard-table">
      <tbody>
        {rows.map((row, i) => (
          <tr
            key={i}
            onClick={(event) => {
              if ((event.target as HTMLElement).closest("button, a")) return;
              if (row.onClick) row.onClick();
              else if (row.url) navigate(row.url);
            }}
            className={`border-t border-background-focus ${row?.onClick || row?.url ? "cursor-pointer hover:bg-background-light transition-colors" : ""}`}
          >
            <td className="w-1/3">
              <h4 className="h5 font-normal">
                {row.url ? (
                  <Button asChild variant="unstyle">
                    <Link to={row.url}>{row.title}</Link>
                  </Button>
                ) : row.onClick ? (
                  <Button variant="unstyle" onPress={row.onClick}>
                    {row.title}
                  </Button>
                ) : (
                  row.title
                )}
              </h4>
            </td>
            <td className="w-auto">
              <span className="text-grey-dark line-clamp-2">
                {row.description}
              </span>
            </td>
            <td className="w-auto">{row.details}</td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}
export function Roles({
  roles,
}: {
  roles: DashboardRoleSummary[] | undefined;
}) {
  let rolesList;
  if (!roles) {
    rolesList = <p className="text-grey-dark">Loading...</p>;
  } else {
    rolesList = (
      <DataTable className="roles-table">
        <tbody>
          {roles.map((role) => (
            <tr key={role.id}>
              <td>{role.name}</td>
              <td className="text-grey-dark">
                {role.number_of_members}{" "}
                {role.number_of_members === 1 ? "member" : "members"}
              </td>
            </tr>
          ))}
        </tbody>
      </DataTable>
    );
  }
  return (
    <Panel>
      <div className="panel-heading">
        <h2>Roles</h2>
      </div>
      {rolesList}
    </Panel>
  );
}
export function MetaGovernance() {
  const data = useDashboardData();
  return (
    <Panel className="page-stack metagovernance-panel">
      <h2>Meta-Governance</h2>
      <Policies type="Constitutional" policies={data?.constitution_policies} />
      <Roles roles={data?.roles} />
    </Panel>
  );
}
export function ProposalsList({
  proposals,
}: {
  proposals: ProposalSummary[] | undefined;
}) {
  if (!proposals) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 h-32">
        <p className="text-grey-dark">Loading...</p>
      </div>
    );
  }
  if (proposals.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 h-32">
        <p className="text-grey-dark">No Proposals</p>
      </div>
    );
  }
  return (
    <ol className="proposal-list">
      {proposals.map((proposal) => (
        <li key={proposal.id} className="py-2">
          <p className="text-grey-darkest">
            <span className="text-grey-dark">
              {proposal.action.description}
            </span>{" "}
            action{" "}
            {proposal.status === "error"
              ? "stopped with an error"
              : proposal.status}{" "}
            from <span className="text-grey-dark">{proposal.policy.name}</span>{" "}
            policy
            {proposal.initiator?.readable_name ? (
              <>
                {" "}
                by{" "}
                <span className="text-grey-dark">
                  {proposal.initiator?.readable_name}
                </span>
              </>
            ) : null}
          </p>
          {proposal.evaluation_error && (
            <p className="text-grey-dark">{proposal.evaluation_error}</p>
          )}
          <p className="proposal-time">
            <time dateTime={proposal.proposal_time}>
              {new Date(proposal.proposal_time).toLocaleString()}
            </time>
            {proposal.is_preview && <Badge>Sample</Badge>}
          </p>
        </li>
      ))}
    </ol>
  );
}
export function Proposals() {
  const data = useDashboardData();
  return (
    <aside className="proposals-column" aria-label="Community proposals">
      <section>
        <h2>Policy runs</h2>
        {!data?.runs?.length && <p className="text-grey-dark">No runs</p>}
        <ol className="proposal-list">
          {data?.runs?.map((run) => (
            <li key={run.id} className="py-2">
              <p>
                <a href={`/policies/${run.policy_id}`}>
                  {run.label || run.policy_name}
                </a>{" "}
                · {run.status}
              </p>
              <p className="proposal-time">
                <time dateTime={run.created_at}>
                  {new Date(run.created_at).toLocaleString()}
                </time>
              </p>
            </li>
          ))}
        </ol>
      </section>
      {!!data?.action_requests?.length && (
        <section>
          <h2>Action requests</h2>
          <ol className="proposal-list">
            {data.action_requests.map((item) => (
              <li key={item.id}>
                <p>
                  {item.action} · {item.status}
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}
      <section>
        <h2>Pending Proposals</h2>
        <ProposalsList proposals={data?.pending_proposals} />
      </section>
      <section>
        <h2>Completed Proposals</h2>
        <ProposalsList proposals={data?.completed_proposals} />
      </section>
    </aside>
  );
}
export function Dashboard() {
  const data = useDashboardData();
  return (
    <Page className="dashboard-page">
      <PageHeading title="Home" />
      <div className="dashboard-grid">
        <div className="page-stack dashboard-main">
          <Welcome />
          <Guidelines />
          <Policies
            type={null}
            policies={data ? data.platform_policies : undefined}
          />
          <MetaGovernance />
        </div>
        <Proposals />
      </div>
    </Page>
  );
}
