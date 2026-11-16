import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { queryClient } from "../query";
import { Notice, Panel } from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { Input } from "../react-aria-components-tailwind-starter/field";
import { Modal } from "../react-aria-components-tailwind-starter/modal";
import {
  Dialog,
  DialogHeader,
  DialogBody,
  DialogCloseButton,
} from "../react-aria-components-tailwind-starter/dialog";

type Integration = {
  name: string;
  description: string;
  enabled: boolean;
  id: number | null;
  auth_type: string;
  schema: {
    properties?: Record<
      string,
      { type?: string; description?: string; title?: string }
    >;
    required?: string[];
  };
};

export function IntegrationsPanel() {
  const catalog = useQuery({
    queryKey: ["integrations"],
    queryFn: () =>
      api<{
        integrations: Integration[];
        local_demo: boolean;
        can_add: boolean;
        can_remove: boolean;
      }>("/api/app/integrations"),
  });
  const [adding, setAdding] = useState(false);
  const [selected, setSelected] = useState<Integration | null>(null);
  const [config, setConfig] = useState<Record<string, string>>({});
  const close = () => {
    setAdding(false);
    setSelected(null);
    setConfig({});
  };
  const change = useMutation({
    mutationFn: ({
      integration,
      remove,
    }: {
      integration: Integration;
      remove: boolean;
    }) => {
      const values = remove
        ? {}
        : Object.fromEntries(
            Object.entries(config).map(([key, value]) => [
              key,
              ["array", "object", "boolean", "integer", "number"].includes(
                integration.schema.properties?.[key]?.type || "",
              )
                ? JSON.parse(value)
                : value,
            ]),
          );
      return api(`/api/app/integrations/${integration.name}`, {
        method: remove ? "DELETE" : "POST",
        body: JSON.stringify(
          remove ? { id: integration.id } : { config: values },
        ),
      });
    },
    onSuccess: () => {
      close();
      queryClient.invalidateQueries({ queryKey: ["integrations"] });
    },
  });
  const choose = (item: Integration) => {
    setSelected(item);
    setConfig({});
    change.reset();
  };
  const installed =
    catalog.data?.integrations.filter((item) => item.enabled) || [];
  const available =
    catalog.data?.integrations.filter((item) => !item.enabled) || [];
  const editable = catalog.data && !catalog.data.local_demo;
  return (
    <section className="integrations-page">
      <div className="panel-heading">
        <h2>Integrations</h2>
        <Button
          onPress={() => {
            close();
            change.reset();
            setAdding(true);
          }}
          isDisabled={!editable || !catalog.data?.can_add}
        >
          Add Integration
        </Button>
      </div>
      {catalog.data?.local_demo && (
        <Notice>
          The playground uses local events. Live platform connections are
          disabled here.
        </Notice>
      )}
      {catalog.isPending && <p>Loading integrations…</p>}
      {catalog.error && <Notice tone="error">{catalog.error.message}</Notice>}
      <div className="integration-grid">
        {installed.map((item) => (
          <Panel key={item.name} className="integration-card">
            <h3>
              <Button
                variant="unstyle"
                onPress={() => choose(item)}
                aria-label={`Manage ${item.name}`}
              >
                {item.name}
              </Button>
            </h3>
            <p className="muted">{item.description}</p>
          </Panel>
        ))}
      </div>
      {catalog.data && installed.length === 0 && (
        <p className="muted">No integrations connected yet.</p>
      )}
      <Modal
        size="lg"
        isOpen={adding || selected !== null}
        onOpenChange={(open) => {
          if (!open) close();
        }}
      >
        <Dialog key={selected?.name || "catalog"}>
          <DialogHeader>
            {selected
              ? selected.enabled
                ? selected.name
                : `Connect ${selected.name}`
              : "Add Integration"}
          </DialogHeader>
          <DialogCloseButton onPress={close} />
          <DialogBody>
            {!selected ? (
              <div className="page-stack">
                {available.map((item) => (
                  <Panel key={item.name}>
                    <h3>{item.name}</h3>
                    <p className="muted">{item.description}</p>
                    <Button variant="outline" onPress={() => choose(item)}>
                      Connect {item.name}
                    </Button>
                  </Panel>
                ))}
                {available.length === 0 && (
                  <p>All available integrations are connected.</p>
                )}
              </div>
            ) : (
              <>
                <p className="muted">
                  {selected.description ||
                    `Your ${selected.name} community is connected to PolicyKit.`}
                </p>
                {selected.enabled ? (
                  <>
                    <p>Connected</p>
                    <Button
                      variant="outline"
                      color="red"
                      isDisabled={
                        !editable ||
                        !catalog.data?.can_remove ||
                        change.isPending
                      }
                      onPress={() =>
                        change.mutate({ integration: selected, remove: true })
                      }
                    >
                      Disconnect {selected.name}
                    </Button>
                  </>
                ) : selected.auth_type === "oauth" ? (
                  <Button asChild>
                    <a href={`/api/app/integrations/${selected.name}`}>
                      Connect {selected.name}
                    </a>
                  </Button>
                ) : (
                  <form
                    className="form-stack"
                    onSubmit={(e) => {
                      e.preventDefault();
                      change.mutate({ integration: selected, remove: false });
                    }}
                  >
                    {Object.entries(selected.schema.properties || {}).map(
                      ([key, field]) => (
                        <div key={key}>
                          <label htmlFor={`config-${key}`}>
                            {field.title || key.replaceAll("_", " ")}
                          </label>
                          <Input
                            id={`config-${key}`}
                            required={selected.schema.required?.includes(key)}
                            type={
                              /secret|token|password|key/i.test(key)
                                ? "password"
                                : "text"
                            }
                            value={config[key] || ""}
                            onChange={(e) =>
                              setConfig({ ...config, [key]: e.target.value })
                            }
                          />
                          <p className="muted">
                            {field.description}
                            {["array", "object"].includes(field.type || "") &&
                              " Enter JSON."}
                          </p>
                        </div>
                      ),
                    )}
                    <Button type="submit" isDisabled={change.isPending}>
                      Connect
                    </Button>
                  </form>
                )}
                {change.error && (
                  <Notice tone="error">{change.error.message}</Notice>
                )}
                {adding && (
                  <div className="actions-spacing">
                    <Button
                      variant="plain"
                      onPress={() => {
                        setSelected(null);
                        change.reset();
                      }}
                    >
                      Back to integrations
                    </Button>
                  </div>
                )}
              </>
            )}
          </DialogBody>
        </Dialog>
      </Modal>
    </section>
  );
}
