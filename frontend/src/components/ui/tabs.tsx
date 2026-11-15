import { type ReactNode } from "react";
import {
  Tab,
  TabList,
  TabPanel,
  Tabs as AriaTabs,
} from "react-aria-components";

type TabItem = {
  id: string;
  label: string;
  detail?: string;
  content?: ReactNode;
};

export function Tabs({
  label,
  items,
  selectedKey,
  onSelectionChange,
  children,
}: {
  label: string;
  items: TabItem[];
  selectedKey: string;
  onSelectionChange: (key: string) => void;
  children?: ReactNode;
}) {
  return (
    <AriaTabs
      selectedKey={selectedKey}
      onSelectionChange={(key) => onSelectionChange(String(key))}
    >
      <TabList className="ui-tabs" aria-label={label}>
        {items.map((item) => (
          <Tab key={item.id} id={item.id} className="ui-tab">
            {item.label}
            {item.detail && <small>{item.detail}</small>}
          </Tab>
        ))}
      </TabList>
      {items.map((item) => (
        <TabPanel className="ui-tab-panel" key={item.id} id={item.id}>
          {item.content ?? children}
        </TabPanel>
      ))}
    </AriaTabs>
  );
}
