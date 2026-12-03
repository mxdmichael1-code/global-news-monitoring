/**
 * Shared governance-page chrome and status primitives. Child pages own data loading and
 * mutations; this module only renders navigation, provenance labels, and reusable headings.
 */
import type { ReactNode } from "react";
import Link from "next/link";
import {
  Activity,
  Bot,
  ChevronLeft,
  CircleDot,
  Globe2,
  History,
  Settings2,
  ShieldCheck,
} from "lucide-react";

type GovernanceSection = "settings" | "agents" | "decisions";

const navItems: Array<{
  id: GovernanceSection;
  label: string;
  detail: string;
  href: string;
  icon: typeof Settings2;
}> = [
  {
    id: "settings",
    label: "Control Center",
    detail: "Priorities & budget",
    href: "/settings",
    icon: Settings2,
  },
  {
    id: "agents",
    label: "Agent Command",
    detail: "Operations & approvals",
    href: "/agents",
    icon: Bot,
  },
  {
    id: "decisions",
    label: "Decision History",
    detail: "Audit & rationale",
    href: "/decisions",
    icon: History,
  },
];

export function GovernanceShell({
  active,
  title,
  eyebrow,
  description,
  actions,
  systemState = "loading",
  children,
}: {
  active: GovernanceSection;
  title: string;
  eyebrow: string;
  description: string;
  actions?: ReactNode;
  systemState?: "loading" | "live" | "demo";
  children: ReactNode;
}) {
  return (
    <main className="gov-shell">
      <header className="gov-topbar">
        <Link className="gov-brand" href="/" aria-label="Return to Global Intelligence Network">
          <span className="gov-brand-mark"><Globe2 aria-hidden="true" /></span>
          <span>
            <strong>GLOBAL INTELLIGENCE <em>NETWORK</em></strong>
            <small>GOVERNANCE & ORCHESTRATION LAYER</small>
          </span>
        </Link>
        <div className={`gov-system-state ${systemState}`} aria-label="System status">
          <span><i /> {systemState === "live" ? "GOVERNANCE CONNECTED" : systemState === "demo" ? "LOCAL DEMO — NOT LIVE" : "CHECKING GOVERNANCE"}</span>
          <small>{systemState === "live" ? "POLICY ENFORCEMENT ACTIVE" : systemState === "demo" ? "BACKEND MUTATIONS UNAVAILABLE" : "VERIFYING SERVICE STATE"}</small>
        </div>
        <Link className="gov-back-link" href="/">
          <ChevronLeft aria-hidden="true" /> Intelligence dashboard
        </Link>
      </header>

      <div className="gov-layout">
        <aside className="gov-sidebar">
          <div className="gov-sidebar-label">GOVERNANCE SURFACES</div>
          <nav aria-label="Governance navigation">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.id}
                  href={item.href}
                  className={active === item.id ? "active" : ""}
                  aria-current={active === item.id ? "page" : undefined}
                >
                  <Icon aria-hidden="true" />
                  <span><b>{item.label}</b><small>{item.detail}</small></span>
                  <CircleDot aria-hidden="true" className="gov-nav-node" />
                </Link>
              );
            })}
          </nav>
          <div className="gov-policy-card">
            <ShieldCheck aria-hidden="true" />
            <span><b>COMPLIANCE MODE</b><small>Public-source policy guardrails enabled</small></span>
          </div>
          <div className="gov-sidebar-pulse">
            <Activity aria-hidden="true" />
            <span><b>{systemState === "live" ? "LIVE" : systemState === "demo" ? "DEMO" : "…"}</b><small>backend link</small></span>
          </div>
        </aside>

        <section className="gov-main">
          <header className="gov-page-header">
            <div>
              <span className="gov-eyebrow">{"// "}{eyebrow}</span>
              <h1>{title}</h1>
              <p>{description}</p>
            </div>
            {actions && <div className="gov-page-actions">{actions}</div>}
          </header>
          {children}
        </section>
      </div>
    </main>
  );
}

export function DataSourceBanner({
  state,
  message,
}: {
  state: "loading" | "live" | "demo";
  message?: string;
}) {
  if (state === "loading") {
    return (
      <div className="gov-data-banner loading" role="status">
        <span><i /> CONNECTING TO GOVERNANCE SERVICE</span>
        <small>Loading current configuration and operating state…</small>
      </div>
    );
  }

  if (state === "demo") {
    return (
      <div className="gov-data-banner demo" role="status">
        <span><i /> DEMO DATA — NOT LIVE</span>
        <small>{message || "Backend unavailable. Changes are preview-only and are not persisted."}</small>
      </div>
    );
  }

  return (
    <div className="gov-data-banner live" role="status">
      <span><i /> LIVE GOVERNANCE DATA</span>
      <small>Connected to the source intelligence service</small>
    </div>
  );
}

export function SectionTitle({
  icon,
  title,
  detail,
  aside,
}: {
  icon?: ReactNode;
  title: string;
  detail: string;
  aside?: ReactNode;
}) {
  return (
    <header className="gov-section-title">
      <span className="gov-section-icon">{icon}</span>
      <span><b>{title}</b><small>{detail}</small></span>
      {aside && <div className="gov-section-aside">{aside}</div>}
    </header>
  );
}

export function StatusPill({ status }: { status: string }) {
  const normalized = status.toLowerCase().replace(/\s+/g, "-");
  return <span className={`gov-status-pill ${normalized}`}><i />{status}</span>;
}
