import { Page, PageHeading, Panel } from "./components/ui/layout";
import { Tabs } from "./components/ui/tabs";
import { useState } from "react";
import { IntegrationsPanel } from "./pages/Community";

type TabKey = "About" | "Integrations";

function AboutTab() {
  return (
    <Panel>
      <h2 className="h3 mb-8">About</h2>
      <div className="lg:grid lg:grid-cols-10 gap-8">
        <div className="lg:col-span-6">
          <p className="large mb-6">
            PolicyKit empowers online community members to concisely author a
            wide range of governance procedures and automatically carry out
            those procedures on their home platforms.
          </p>
          <p>
            Inspired by Nobel economist Elinor Ostrom, we've developed a
            framework that describes governance as a series of actions and
            policies, written in short programming scripts. We're now building
            out an editor, software libraries, and connectors to platforms like
            Slack, Reddit, and Discord for communities to author actions and
            policies.
          </p>
        </div>
        <div className="lg:col-span-3 lg:col-start-8 space-y-8 mt-8 lg:mt-0">
          <div>
            <h3 className="p font-medium mb-2">Join our community</h3>
            <div className="flex flex-col gap-1">
              <a
                href="https://discord.gg/p9PzjM4vcv"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Discord
              </a>
              <a
                href="https://policykit.us17.list-manage.com/subscribe/post?u=4a1d75598cb903abe5974f90d&id=07499cff74"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Mailing List
              </a>
            </div>
          </div>
          <div>
            <h3 className="p font-medium mb-2">Contribute</h3>
            <div className="flex flex-col gap-1">
              <a
                href="https://docs.google.com/forms/d/e/1FAIpQLSdB_BE_iKX8TaPXHkBK_t0I8lSnux_IEtV0w4Fy7zqDqFyVtQ/viewform?usp=sf_link"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Feedback Form
              </a>
              <a
                href="https://github.com/amyxzhang/policykit"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                GitHub
              </a>
              <a
                href="https://policykit.readthedocs.io/en/latest/index.html"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Documentation
              </a>
            </div>
          </div>
          <div>
            <h3 className="p font-medium mb-2">Our research</h3>
            <div className="flex flex-col gap-1">
              <a
                href="https://social.cs.washington.edu/index.html"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Social Futures Lab
              </a>
              <a
                href="https://arxiv.org/abs/2008.04236"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Our ACM UIST 2020 Paper
              </a>
              <a
                href="https://vimeo.com/446531759"
                target="_blank"
                rel="noopener noreferrer"
                className="p small text-primary-dark hover:text-primary"
              >
                Our ACM UIST 2020 Video
              </a>
            </div>
          </div>
        </div>
      </div>
    </Panel>
  );
}

export function Settings() {
  const [currentTab, setCurrentTab] = useState<TabKey>(() => {
    const tab = new URLSearchParams(window.location.search).get("tab");
    return tab === "Integrations" ? "Integrations" : "About";
  });
  const handleTabChange = (tab: TabKey) => {
    setCurrentTab(tab);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tab);
    window.history.pushState(null, "", url.toString());
  };
  return (
    <Page>
      <PageHeading
        title="Settings"
        eyebrow="COMMUNITY SETTINGS"
        description="Platform connections and information about PolicyKit."
      />
      <Tabs
        label="Settings"
        selectedKey={currentTab}
        onSelectionChange={(key) => handleTabChange(key as TabKey)}
        items={[
          { id: "About", label: "About", content: <AboutTab /> },
          {
            id: "Integrations",
            label: "Integrations",
            content: <IntegrationsPanel />,
          },
        ]}
      />
    </Page>
  );
}
