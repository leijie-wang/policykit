import home from "../../assets/nav-home.svg";
import members from "../../assets/nav-group.svg";
import settings from "../../assets/nav-settings.svg";
import logs from "../../assets/nav-log.svg";
import policies from "../../assets/nav-empty_page.svg";
import workbench from "../../assets/nav-share.svg";
import actions from "../../assets/nav-plus.svg";
import logout from "../../assets/nav-logout.svg";

const icons = {
  home,
  members,
  settings,
  logs,
  policies,
  workbench,
  actions,
  logout,
};
export type IconName = keyof typeof icons;

export function Icon({ name }: { name: IconName }) {
  return (
    <span
      aria-hidden="true"
      className="ui-icon"
      style={{ maskImage: `url("${icons[name]}")` }}
    />
  );
}
