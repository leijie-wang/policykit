import {
  type HTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
} from "react";
import { Link } from "react-router-dom";
import { Slot } from "../../react-aria-components-tailwind-starter/slot";
import logo from "../../assets/policykit-logo.svg";

export function Brand({ linked = false }: { linked?: boolean }) {
  const content = (
    <>
      <img src={logo} width={44} height={33} alt="" />
      <span>PolicyKit</span>
    </>
  );
  return linked ? (
    <Link className="workspace-brand" to="/" aria-label="PolicyKit home">
      {content}
    </Link>
  ) : (
    <div className="workspace-brand">{content}</div>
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
      <section className="login-card">
        <Brand />
        {children}
      </section>
    </main>
  );
}
