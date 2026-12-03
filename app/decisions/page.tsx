"use client";

/**
 * Governance audit-ledger page. Backend records are filtered, searched, grouped, and exported
 * in the browser; demo fallback records are labeled and never treated as persisted mutations.
 */
import { useEffect, useMemo, useState } from "react";
import {
  Archive,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleDollarSign,
  Clock3,
  Download,
  FileJson,
  Filter,
  History,
  LoaderCircle,
  Search,
  ShieldCheck,
  Target,
  X,
} from "lucide-react";
import {
  DataSourceBanner,
  GovernanceShell,
  SectionTitle,
  StatusPill,
} from "@/components/Governance/GovernanceShell";
import {
  getDecisions,
  updateDecisionApproval,
  type AgentDecision,
} from "@/lib/governanceApi";
import "../governance.css";

type SourceState = "loading" | "live" | "demo";
type DecisionFilter = "all" | "pending" | "approved" | "rejected" | "auto-approved";

const filters: Array<{ value: DecisionFilter; label: string }> = [
  { value: "all", label: "All decisions" },
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "auto-approved", label: "Auto-approved" },
  { value: "rejected", label: "Rejected" },
];

export default function DecisionHistory() {
  const [sourceState, setSourceState] = useState<SourceState>("loading");
  const [sourceMessage, setSourceMessage] = useState<string>();
  const [decisions, setDecisions] = useState<AgentDecision[]>([]);
  const [filter, setFilter] = useState<DecisionFilter>("all");
  const [query, setQuery] = useState("");
  const [actionInFlight, setActionInFlight] = useState<string>();
  const [actionMessage, setActionMessage] = useState<string>();

  // The approval filter is sent to the backend; text search remains a local refinement.
  useEffect(() => {
    let active = true;
    getDecisions(filter).then((result) => {
      if (!active) return;
      setDecisions(result.data);
      setSourceState(result.demo ? "demo" : "live");
      setSourceMessage(result.message);
    });
    return () => { active = false; };
  }, [filter]);

  const visibleDecisions = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return [...decisions]
      .filter((decision) => !needle || [
        decision.agent,
        decision.decision,
        decision.reason,
        decision.expectedImpact,
      ].some((value) => value.toLowerCase().includes(needle)))
      .sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
  }, [decisions, query]);

  const groupedDecisions = useMemo(() => {
    // Input is already newest-first, so first-seen date groups preserve timeline order.
    return visibleDecisions.reduce<Array<{ key: string; label: string; decisions: AgentDecision[] }>>(
      (groups, decision) => {
        const key = dateKey(decision.timestamp);
        const existing = groups.find((group) => group.key === key);
        if (existing) existing.decisions.push(decision);
        else groups.push({ key, label: dateLabel(decision.timestamp), decisions: [decision] });
        return groups;
      },
      [],
    );
  }, [visibleDecisions]);

  const metrics = useMemo(() => {
    const total = decisions.length;
    const approved = decisions.filter((decision) => ["approved", "auto-approved"].includes(decision.approvalStatus)).length;
    const pending = decisions.filter((decision) => decision.approvalStatus === "pending").length;
    const netCost = decisions.reduce((sum, decision) => sum + decision.costImpact, 0);
    return {
      total,
      approved,
      pending,
      netCost,
      approvalRate: total ? Math.round((approved / total) * 100) : 0,
    };
  }, [decisions]);

  async function actOnDecision(decision: AgentDecision, action: "approve" | "reject") {
    setActionInFlight(decision.id);
    setActionMessage(undefined);
    const result = await updateDecisionApproval(decision.id, action);
    // Keep pending records untouched when the API falls back to a non-persisted demo response.
    if (!result.demo) {
      if (filter === "pending") {
        setDecisions((current) => current.filter((item) => item.id !== decision.id));
      } else {
        setDecisions((current) => current.map((item) => (
          item.id === decision.id ? result.data : item
        )));
      }
    }
    setActionMessage(
      result.demo
        ? `${action === "approve" ? "Approval" : "Rejection"} was not applied because the backend mutation was unavailable. The record remains pending.`
        : `Decision ${action === "approve" ? "approved" : "rejected"} and written to the audit trail.`,
    );
    if (result.demo) {
      setSourceState("demo");
      setSourceMessage(result.message);
    }
    setActionInFlight(undefined);
  }

  function exportAuditLog() {
    // Export exactly the currently visible records and include provenance for downstream reviewers.
    const exportPayload = {
      dataMode: sourceState === "live" ? "live-backend" : "labeled-demo-not-live",
      exportedAt: new Date().toISOString(),
      approvalFilter: filter,
      searchQuery: query || null,
      records: visibleDecisions,
    };
    const blob = new Blob([JSON.stringify(exportPayload, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `governance-decisions-${new Date().toISOString().slice(0, 10)}.json`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
    setActionMessage(`Exported ${visibleDecisions.length} visible decision records as JSON.`);
  }

  return (
    <GovernanceShell
      active="decisions"
      systemState={sourceState}
      eyebrow="AUDIT TRAIL / AGENT ACCOUNTABILITY"
      title="Decision History"
      description="Trace every proposed and executed strategy change from evidence to approval, impact and cost."
      actions={(
        <button className="gov-button secondary" onClick={exportAuditLog}>
          <Download aria-hidden="true" /> Export audit log
        </button>
      )}
    >
      <DataSourceBanner state={sourceState} message={sourceMessage} />
      {actionMessage && (
        <div className={`gov-save-message ${sourceState}`} role="status">
          <CheckCircle2 aria-hidden="true" /> {actionMessage}
        </div>
      )}

      <div className="gov-decision-metrics" aria-label="Decision history summary">
        <div><span><History aria-hidden="true" /> DECISIONS IN VIEW</span><b>{metrics.total}</b><small>Current approval filter</small></div>
        <div><span><ShieldCheck aria-hidden="true" /> APPROVAL RATE</span><b>{metrics.approvalRate}<em>%</em></b><small>{metrics.approved} approved or auto-approved</small></div>
        <div><span><Clock3 aria-hidden="true" /> AWAITING REVIEW</span><b>{metrics.pending}</b><small>Blocked from execution</small></div>
        <div><span><CircleDollarSign aria-hidden="true" /> NET COST IMPACT</span><b className={metrics.netCost < 0 ? "positive" : ""}>{signedCurrency(metrics.netCost)}</b><small>Savings shown as negative</small></div>
      </div>

      <section className="gov-card gov-history-card">
        <SectionTitle
          icon={<Archive aria-hidden="true" />}
          title="Governance ledger"
          detail={sourceState === "live" ? "Chronological backend decision narrative" : "Labeled demonstration decision narrative"}
          aside={<span className="gov-step">UTC · NEWEST FIRST</span>}
        />
        <div className="gov-history-controls">
          <div className="gov-filter-tabs" role="group" aria-label="Filter by approval status">
            {filters.map((item) => (
              <button
                key={item.value}
                className={filter === item.value ? "active" : ""}
                aria-pressed={filter === item.value}
                onClick={() => {
                  setSourceState("loading");
                  setFilter(item.value);
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
          <label className="gov-history-search">
            <Search aria-hidden="true" />
            <span className="sr-only">Search decisions</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search agent, decision, reason or impact…"
            />
            {query && <button aria-label="Clear search" onClick={() => setQuery("")}><X aria-hidden="true" /></button>}
          </label>
          <div className="gov-record-count"><Filter aria-hidden="true" /> {visibleDecisions.length} RECORDS</div>
        </div>

        <div className="gov-timeline">
          {sourceState === "loading" ? (
            <div className="gov-timeline-loading"><LoaderCircle className="gov-spin" aria-hidden="true" /> Loading decision ledger…</div>
          ) : groupedDecisions.length === 0 ? (
            <div className="gov-empty-state large"><FileJson aria-hidden="true" /><b>No decisions match this view</b><small>Change the approval filter or search terms.</small></div>
          ) : groupedDecisions.map((group) => (
            <div className="gov-timeline-day" key={group.key}>
              <div className="gov-date-marker"><span>{group.label}</span><small>{group.decisions.length} RECORD{group.decisions.length === 1 ? "" : "S"}</small></div>
              <div className="gov-day-records">
                {group.decisions.map((decision) => (
                  <article className={`gov-decision-record ${decision.approvalStatus}`} key={decision.id}>
                    <div className="gov-timeline-node"><i /><span /></div>
                    <header>
                      <div className="gov-record-agent"><span className="gov-record-avatar"><Bot aria-hidden="true" /></span><span><small>DECISION BY</small><b>{decision.agent}</b></span></div>
                      <StatusPill status={decision.approvalStatus} />
                      <time dateTime={decision.timestamp}>{timeLabel(decision.timestamp)}</time>
                      <code>{decision.id}</code>
                    </header>
                    <div className="gov-record-main">
                      <h2>{decision.decision}</h2>
                      <div className="gov-record-columns">
                        <div className="gov-record-reason"><span>WHY THIS DECISION</span><p>{decision.reason}</p></div>
                        <div className="gov-record-impact"><span>EXPECTED IMPACT</span><p><Target aria-hidden="true" />{decision.expectedImpact}</p></div>
                        <div className="gov-record-cost"><span>COST IMPACT</span><b className={decision.costImpact < 0 ? "savings" : "cost"}>{signedCurrency(decision.costImpact)}</b><small>{decision.costImpact < 0 ? "PROJECTED SAVING" : "PROJECTED SPEND"}</small></div>
                      </div>
                    </div>
                    <details className="gov-record-details">
                      <summary><ChevronDown aria-hidden="true" /> Inspect inputs & actions</summary>
                      <div>
                        <section><span>INPUT CONTEXT</span><pre>{JSON.stringify(decision.inputContext, null, 2)}</pre></section>
                        <section><span>ACTIONS</span>{decision.actions.length ? decision.actions.map((action, index) => <pre key={index}>{JSON.stringify(action, null, 2)}</pre>) : <small>No executable actions recorded.</small>}</section>
                      </div>
                    </details>
                    {decision.approvalStatus === "pending" && (
                      <footer className="gov-record-actions">
                        <span><Clock3 aria-hidden="true" /> This action remains blocked until reviewed.</span>
                        <button disabled={actionInFlight === decision.id} className="reject" onClick={() => void actOnDecision(decision, "reject")}><X aria-hidden="true" /> Reject</button>
                        <button disabled={actionInFlight === decision.id} className="approve" onClick={() => void actOnDecision(decision, "approve")}>
                          {actionInFlight === decision.id ? <LoaderCircle className="gov-spin" aria-hidden="true" /> : <Check aria-hidden="true" />} Approve
                        </button>
                      </footer>
                    )}
                  </article>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>
    </GovernanceShell>
  );
}

function signedCurrency(value: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
    signDisplay: "always",
  }).format(value);
}

function dateKey(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toISOString().slice(0, 10);
}

function dateLabel(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const today = new Date();
  const yesterday = new Date(today.getTime() - 24 * 60 * 60 * 1000);
  const prefix = dateKey(value) === dateKey(today.toISOString())
    ? "TODAY · "
    : dateKey(value) === dateKey(yesterday.toISOString())
      ? "YESTERDAY · "
      : "";
  return prefix + new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(date).toUpperCase();
}

function timeLabel(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  }).format(date) + " UTC";
}
