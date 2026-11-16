import {
  type HTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TableHTMLAttributes,
} from "react";
import { Link } from "react-router-dom";
import { Slot } from "../../react-aria-components-tailwind-starter/slot";
import { Button } from "../../react-aria-components-tailwind-starter/button";
import slackLogo from "../../assets/slack.svg";
import logo from "../../assets/policykit-logo.svg";
import navigationLogo from "../../assets/policykit-nav.svg";

export function Brand({
  linked = false,
  navigation = false,
}: {
  linked?: boolean;
  navigation?: boolean;
}) {
  const content = (
    <>
      <img
        src={navigation ? navigationLogo : logo}
        width={navigation ? 57 : 44}
        height={navigation ? 56 : 33}
        alt=""
      />
      {!navigation && <span>PolicyKit</span>}
    </>
  );
  return linked ? (
    <Link
      className={`workspace-brand ${navigation ? "navigation-brand" : ""}`}
      to="/"
      aria-label="PolicyKit home"
    >
      {content}
    </Link>
  ) : (
    <div className="workspace-brand">{content}</div>
  );
}

export function DataTable({
  className = "",
  ...props
}: TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="table-scroll">
      <table {...props} className={`data-table ${className}`} />
    </div>
  );
}

export function Page({
  className = "",
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div {...props} className={`workspace-page ${className}`} />;
}

export function PageHeading({
  title,
  description,
  eyebrow,
  actions,
}: {
  title: ReactNode;
  description?: ReactNode;
  eyebrow?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions}
    </header>
  );
}

export function Panel({
  asChild = false,
  className = "",
  ...props
}: HTMLAttributes<HTMLElement> & { asChild?: boolean }) {
  return asChild ? (
    <Slot {...props} className={`panel ${className}`} />
  ) : (
    <section {...props} className={`panel ${className}`} />
  );
}

export function Badge({
  className = "",
  ...props
}: HTMLAttributes<HTMLSpanElement>) {
  return <span {...props} className={`status-chip ${className}`} />;
}

export function SelectField({
  className = "",
  ...props
}: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={`ui-field ${className}`} />;
}

export function Notice({
  tone = "info",
  className = "",
  role,
  ...props
}: HTMLAttributes<HTMLDivElement> & { tone?: "info" | "error" }) {
  return (
    <div
      {...props}
      role={role ?? (tone === "error" ? "alert" : undefined)}
      className={`notice ${tone === "error" ? "error" : ""} ${className}`}
    />
  );
}

export function AuthPage({ children }: { children: ReactNode }) {
  return (
    <main className="login-page">
      <div className="auth-gradient" aria-hidden="true" />
      <section className="login-card">{children}</section>
    </main>
  );
}

export function SlackButton({ connect = false }: { connect?: boolean }) {
  return (
    <Button asChild variant="solid" color="slack" size="lg">
      <a
        className="auth-platform-button"
        href={`/authorize_platform/?platform=slack&type=${connect ? "app" : "user"}`}
      >
        <img src={slackLogo} alt="" width={36} height={36} />
        {connect ? "Connect with Slack" : "Sign in with Slack"}
      </a>
    </Button>
  );
}
