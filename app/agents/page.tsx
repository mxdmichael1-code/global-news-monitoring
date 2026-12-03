"use client";

/**
 * Agent-operations page. It reads live governance state when available and otherwise renders
 * explicitly labeled demo fixtures; approval mutations only alter UI state after backend success.
 */
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bot,
  Check,
  CheckCircle2,
  CircleDollarSign,
  Clock3,
  Command,
  Compass,
  Gauge,
  Lightbulb,
  LoaderCircle,
  MessageSquareText,
  Send,
  ShieldCheck,
  Sparkles,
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
  getAgentStatuses,
  getCoverageGaps,
  getDecisions,
  getExpansionRecommendations,
  sendAgentCommand,
  updateDecisionApproval,
  type AgentDecision,
  type AgentStatus,
  type CoverageGap,
  type ExpansionRecommendation,
} from "@/lib/governanceApi";
import { DASHBOARD_PREFERENCES_KEY } from "@/lib/dashboardState";
import "../governance.css";

type SourceState = "loading" | "live" | "demo";
type ConversationEntry = {
  id: string;
  role: "user" | "assistant";
  message: string;
  decision?: AgentDecision | null;
};

const quickCommands = [
  { label: "Agent status", command: "What are the agents doing now?" },
  { label: "Diagnose coverage", command: "Where are our highest-value coverage gaps?" },
  { label: "Lower weekly cost", command: "Propose a lower-cost retrieval plan for this week." },
  { label: "Explain pending decision", command: "Explain the latest pending decision." },
];

const welcomeMessage =
  "Ask about live coverage, budget pressure or a pending decision. If you request a change, I’ll prepare a reviewable proposal—nothing is applied without approval.";

const steeringExamples = [
  "Prioritize official regulators, company newsrooms, and material investment or policy changes.",
  "Focus on market-entry, factory, partnership, tariff, and licensing events; avoid general commentary.",
  "Prefer recent country-specific evidence and treat ambiguous or undated results as leads only.",
];

export default function AgentCommandCenter() {
  const [sourceState, setSourceState] = useState<SourceState>("loading");
  const [sourceMessage, setSourceMessage] = useState<string>();
  const [statuses, setStatuses] = useState<AgentStatus[]>([]);
  const [gaps, setGaps] = useState<CoverageGap[]>([]);
  const [recommendations, setRecommendations] = useState<ExpansionRecommendation[]>([]);
  const [pending, setPending] = useState<AgentDecision[]>([]);
  const [conversation, setConversation] = useState<ConversationEntry[]>([
    {
      id: "welcome",
      role: "assistant",
      message: welcomeMessage,
    },
  ]);
  const [command, setCommand] = useState("");
  const [sending, setSending] = useState(false);
  const [approvalInFlight, setApprovalInFlight] = useState<string>();
  const [actionMessage, setActionMessage] = useState<string>();
  const [searchBrief, setSearchBrief] = useState("");
  const [savedSearchBrief, setSavedSearchBrief] = useState("");
  const [briefMessage, setBriefMessage] = useState<string>();
  const transcriptRef = useRef<HTMLDivElement>(null);

  // Load the four independent governance views together so their live/demo label stays coherent.
  useEffect(() => {
    let active = true;
    Promise.all([
      getAgentStatuses(),
      getCoverageGaps(),
      getExpansionRecommendations(),
      getDecisions("pending"),
    ]).then(([statusResult, gapResult, recommendationResult, decisionResult]) => {
      if (!active) return;
      setStatuses(statusResult.data);
      setGaps(gapResult.data);
      setRecommendations(recommendationResult.data);
      setPending(decisionResult.data);
      const demoResult = [statusResult, gapResult, recommendationResult, decisionResult]
        .find((result) => result.demo);
      setSourceState(demoResult ? "demo" : "live");
      setSourceMessage(demoResult?.message);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const hydration = window.setTimeout(() => {
      try {
        const raw = window.localStorage.getItem(DASHBOARD_PREFERENCES_KEY);
        if (!raw) return;
        const stored = JSON.parse(raw) as { searchConfiguration?: { searchBrief?: unknown } };
        const saved = typeof stored.searchConfiguration?.searchBrief === "string"
          ? stored.searchConfiguration.searchBrief.trim().slice(0, 600)
          : "";
        setSearchBrief(saved);
        setSavedSearchBrief(saved);
      } catch {
        setBriefMessage("The saved browser preference could not be read. Enter a new direction and save it again.");
      }
    }, 0);
    return () => window.clearTimeout(hydration);
  }, []);

  useEffect(() => {
    // Keep the newest command response visible without coupling transcript rendering to input state.
    transcriptRef.current?.scrollTo({
      top: transcriptRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [conversation, sending]);

  const operatingAgents = useMemo(
    () => statuses.filter((agent) => ["active", "ready", "review"].includes(agent.status.toLowerCase())).length,
    [statuses],
  );
  const averageGap = useMemo(
    () => gaps.length
      ? Math.round(gaps.reduce((sum, gap) => sum + gap.gapPercent, 0) / gaps.length)
      : 0,
    [gaps],
  );

  async function runCommand(nextCommand: string) {
    const trimmed = nextCommand.trim();
    if (!trimmed || sending) return;
    setActionMessage(undefined);
    setCommand("");
    setConversation((current) => [
      ...current,
      { id: `user-${Date.now()}`, role: "user", message: trimmed },
    ]);
    setSending(true);

    const result = await sendAgentCommand(trimmed);
    setConversation((current) => [
      ...current,
      {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        message: result.demo
          ? `[LOCAL DEMO — NOT SAVED] ${result.data.response}`
          : result.data.response,
        decision: result.data.proposedDecision,
      },
    ]);
    // Demo proposals appear in the transcript but never enter the actionable approval queue.
    if (!result.demo && result.data.proposedDecision?.approvalStatus === "pending") {
      setPending((current) => {
        if (current.some((decision) => decision.id === result.data.proposedDecision?.id)) {
          return current;
        }
        return [result.data.proposedDecision as AgentDecision, ...current];
      });
    }
    if (result.demo) {
      setSourceState("demo");
      setSourceMessage(result.message);
      setActionMessage("A local demo response was generated. No command or proposed decision was written to the backend.");
    }
    setSending(false);
  }

  function submitCommand(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void runCommand(command);
  }

  function saveSearchBrief() {
    const normalized = searchBrief.trim().slice(0, 600);
    try {
      const raw = window.localStorage.getItem(DASHBOARD_PREFERENCES_KEY);
      const stored = raw ? JSON.parse(raw) as Record<string, unknown> : {};
      const currentConfiguration = stored.searchConfiguration && typeof stored.searchConfiguration === "object"
        ? stored.searchConfiguration as Record<string, unknown>
        : {};
      window.localStorage.setItem(DASHBOARD_PREFERENCES_KEY, JSON.stringify({
        ...stored,
        searchConfiguration: { ...currentConfiguration, searchBrief: normalized },
      }));
      setSearchBrief(normalized);
      setSavedSearchBrief(normalized);
      setBriefMessage(normalized
        ? "Saved for the next country wave. No search was started and no budget setting changed."
        : "Search direction cleared. The next wave will use the standard business-news discovery brief.");
    } catch {
      setBriefMessage("This browser could not save the direction. No search setting was changed.");
    }
  }

  async function actOnDecision(decision: AgentDecision, action: "approve" | "reject") {
    setApprovalInFlight(decision.id);
    setActionMessage(undefined);
    const result = await updateDecisionApproval(decision.id, action);
    // A failed mutation returns demo data; retain the pending item unless the backend confirms the action.
    if (!result.demo) {
      setPending((current) => current.filter((item) => item.id !== decision.id));
    }
    setActionMessage(
      result.demo
        ? `${action === "approve" ? "Approval" : "Rejection"} was not applied because the backend mutation was unavailable. The pending item remains unchanged.`
        : `Decision ${action === "approve" ? "approved" : "rejected"}. The audit trail has been updated.`,
    );
    if (result.demo) {
      setSourceState("demo");
      setSourceMessage(result.message);
    }
    setApprovalInFlight(undefined);
  }

  return (
    <GovernanceShell
      active="agents"
      systemState={sourceState}
      eyebrow="MULTI-AGENT OPERATIONS / HUMAN OVERSIGHT"
      title="Agent Command Center"
      description="Interrogate the strategy layer, inspect evidence and approve bounded changes before agents act."
      actions={(
        <Link className="gov-button secondary" href="/decisions">
          <Clock3 aria-hidden="true" /> Open audit history
        </Link>
      )}
    >
      <DataSourceBanner state={sourceState} message={sourceMessage} />
      {actionMessage && (
        <div className={`gov-save-message ${sourceState}`} role="status">
          <CheckCircle2 aria-hidden="true" /> {actionMessage}
        </div>
      )}

      <div className="gov-agent-metrics" aria-label="Agent operating summary">
        <div><span><Activity aria-hidden="true" /> OPERATING AGENTS</span><b>{operatingAgents}<small> / {statuses.length}</small></b><em>{sourceState === "live" ? "Ready, active, or reviewing" : "Seeded demonstration state"}</em></div>
        <div><span><AlertTriangle aria-hidden="true" /> MEAN COVERAGE GAP</span><b>{averageGap}<small> pts</small></b><em>Across priority dimensions</em></div>
        <div><span><ShieldCheck aria-hidden="true" /> PENDING APPROVALS</span><b>{pending.length}</b><em>Human decision required</em></div>
        <div><span><Gauge aria-hidden="true" /> GOVERNANCE STATE</span><b className="text-value">GUARDED</b><em>Policy boundaries enforced</em></div>
      </div>

      <div className="gov-agent-grid">
        <section className="gov-card gov-steering-card">
          <SectionTitle
            icon={<Compass aria-hidden="true" />}
            title="Human search direction"
            detail="Shape discovery for the next country wave without launching it"
            aside={<span className={`gov-steering-state ${savedSearchBrief ? "active" : ""}`}>{savedSearchBrief ? "DIRECTION SAVED" : "STANDARD BRIEF"}</span>}
          />
          <div className="gov-steering-body">
            <div className="gov-steering-copy">
              <b>Tell the discovery agents what matters now</b>
              <p>This brief is added to every country-level discovery query in the next wave. Quality, country-match, freshness, duplicate, and approval guardrails still apply.</p>
              <div className="gov-steering-examples" aria-label="Direction examples">
                {steeringExamples.map((example) => (
                  <button type="button" key={example} onClick={() => { setSearchBrief(example); setBriefMessage(undefined); }}>
                    {example}
                  </button>
                ))}
              </div>
            </div>
            <label className="gov-steering-input">
              <span>NEXT-WAVE DIRECTION</span>
              <textarea
                value={searchBrief}
                maxLength={600}
                rows={4}
                placeholder="Example: Focus on newly announced investments and policy changes; prioritize official and company sources."
                onChange={(event) => { setSearchBrief(event.target.value); setBriefMessage(undefined); }}
              />
              <small>{searchBrief.length} / 600 · Saved locally with the geographic default mapping</small>
            </label>
            <div className="gov-steering-actions">
              <button type="button" className="gov-button secondary" disabled={!searchBrief && !savedSearchBrief} onClick={() => { setSearchBrief(""); setBriefMessage(undefined); }}>Clear draft</button>
              <button type="button" className="gov-button primary" disabled={searchBrief.trim() === savedSearchBrief} onClick={saveSearchBrief}>Save direction</button>
            </div>
            {briefMessage && <div className="gov-steering-message" role="status"><CheckCircle2 aria-hidden="true" /> {briefMessage}</div>}
          </div>
        </section>

        <section className="gov-card gov-agents-status-card">
          <SectionTitle
            icon={<Bot aria-hidden="true" />}
            title="Agent network"
            detail={sourceState === "live" ? "Backend-reported task and operating state" : "Labeled demonstration task state"}
            aside={<span className="gov-step">{statuses.length} {sourceState === "live" ? "REPORTED" : "DEMO AGENTS"}</span>}
          />
          <div className="gov-agent-list">
            {statuses.map((agent, index) => (
              <article key={agent.agent}>
                <div className={`gov-agent-avatar agent-${index + 1}`}><Bot aria-hidden="true" /><i /></div>
                <span><b>{agent.agent}</b><small>{agent.currentTask}</small></span>
                <StatusPill status={agent.status} />
              </article>
            ))}
          </div>
        </section>

        <section className="gov-card gov-command-card">
          <SectionTitle
            icon={<MessageSquareText aria-hidden="true" />}
            title="Supervisor command channel"
            detail="Ask a question, diagnose live state or prepare a governed change"
            aside={(
              <span className="gov-command-header-actions">
                {conversation.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setConversation([{ id: "welcome", role: "assistant", message: welcomeMessage }])}
                  >Clear</button>
                )}
                <span className="gov-channel-state"><i /> {sourceState === "live" ? "LIVE" : "LOCAL DEMO"}</span>
              </span>
            )}
          />
          <div className="gov-command-transcript" ref={transcriptRef} aria-live="polite">
            {conversation.map((entry) => (
              <article className={`gov-message ${entry.role}`} key={entry.id}>
                <div className="gov-message-role">
                  {entry.role === "assistant" ? <Bot aria-hidden="true" /> : <Command aria-hidden="true" />}
                  <span>{entry.role === "assistant" ? "STRATEGY SUPERVISOR" : "OPERATOR"}</span>
                  <small>{entry.id === "welcome" ? "READY" : "NOW"}</small>
                </div>
                <p>{entry.message}</p>
                {entry.decision && (
                  <div className="gov-proposed-decision">
                    <header><Sparkles aria-hidden="true" /><span><b>REVIEWABLE PLAN</b><small>Not applied · human approval required</small></span></header>
                    <strong>{entry.decision.decision}</strong>
                    <div className="gov-decision-facts">
                      <span><small>WHY</small>{entry.decision.reason}</span>
                      <span><small>EXPECTED IMPACT</small>{entry.decision.expectedImpact}</span>
                      <span><small>ADDED SPEND</small>{entry.decision.costImpact ? currency(entry.decision.costImpact) : "None proposed"}</span>
                    </div>
                    {!!entry.decision.actions.length && (
                      <ol className="gov-proposal-actions">
                        {entry.decision.actions.slice(0, 4).map((action, index) => (
                          <li key={`${entry.decision?.id}-${index}`}>
                            <span>{index + 1}</span>{formatAction(action)}
                          </li>
                        ))}
                      </ol>
                    )}
                    <details>
                      <summary>Inspect raw evidence</summary>
                      <pre>{JSON.stringify(entry.decision.inputContext, null, 2)}</pre>
                    </details>
                  </div>
                )}
              </article>
            ))}
            {sending && (
              <div className="gov-command-thinking" role="status">
                <LoaderCircle className="gov-spin" aria-hidden="true" />
                Supervisor is checking strategy, gaps, budget and policy constraints…
              </div>
            )}
          </div>
          <div className="gov-command-dock">
            <div className="gov-quick-commands" aria-label="Suggested commands">
              <span>TRY</span>
              {quickCommands.map((suggestion) => (
                <button key={suggestion.command} disabled={sending} onClick={() => void runCommand(suggestion.command)}>
                  {suggestion.label}
                </button>
              ))}
            </div>
            <form className="gov-command-form" onSubmit={submitCommand}>
              <label>
                <span className="sr-only">Command the Strategy Supervisor</span>
                <textarea
                  value={command}
                  maxLength={2000}
                  rows={1}
                  placeholder="Ask a question or request a governed change…"
                  onChange={(event) => setCommand(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      if (command.trim()) void runCommand(command);
                    }
                  }}
                />
              </label>
              <button className="gov-button primary" disabled={!command.trim() || sending} type="submit">
                {sending ? <LoaderCircle className="gov-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
                {sending ? "Checking" : "Send command"}
              </button>
              <small>Questions are read-only. Changes appear as proposals for review.</small>
            </form>
          </div>
        </section>

        <section className="gov-card gov-gap-card">
          <SectionTitle
            icon={<Target aria-hidden="true" />}
            title="Coverage gaps"
            detail="Actual coverage below configured target"
            aside={<span className="gov-alert-count">{gaps.length} GAPS</span>}
          />
          <div className="gov-gap-list">
            {gaps.map((gap) => (
              <article key={`${gap.dimension}-${gap.name}`}>
                <header><span><small>{gap.dimension.toUpperCase()}</small><b>{gap.name}</b></span><strong>−{gap.gapPercent}<small> pts</small></strong></header>
                <div className="gov-gap-track" aria-label={`${gap.actualPercent}% actual versus ${gap.targetPercent}% target`}>
                  <i style={{ width: `${gap.actualPercent}%` }} /><em style={{ left: `${gap.targetPercent}%` }} />
                </div>
                <div className="gov-gap-labels"><span>ACTUAL {gap.actualPercent}%</span><span>TARGET {gap.targetPercent}%</span></div>
                <p>{gap.recommendation}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="gov-card gov-recommendation-card">
          <SectionTitle
            icon={<Lightbulb aria-hidden="true" />}
            title="Expansion recommendations"
            detail="Adjacent intelligence opportunities detected by agents"
            aside={<span className="gov-step">RANKED BY VALUE</span>}
          />
          <div className="gov-recommendation-list">
            {recommendations.map((recommendation, index) => (
              <article key={recommendation.sourceEventId}>
                <header><span className="gov-rank">0{index + 1}</span><span><small>SIGNAL ORIGIN · {recommendation.sourceEventId}</small><b>{recommendation.relatedAreas.join(" · ")}</b></span></header>
                <p>{recommendation.reason}</p>
                <div className="gov-query-list">
                  {recommendation.recommendedQueries.map((query) => <span key={query}>{query}</span>)}
                </div>
                <button disabled={sending} onClick={() => void runCommand(`Evaluate this recommendation: ${recommendation.reason}`)}>
                  Send to supervisor <ArrowUpRight aria-hidden="true" />
                </button>
              </article>
            ))}
          </div>
        </section>

        <section className="gov-card gov-approval-card">
          <SectionTitle
            icon={<ShieldCheck aria-hidden="true" />}
            title="Pending approvals"
            detail="Agent proposals blocked until a human decision"
            aside={<span className="gov-pending-count">{pending.length} WAITING</span>}
          />
          <div className="gov-approval-list">
            {pending.length === 0 ? (
              <div className="gov-empty-state"><CheckCircle2 aria-hidden="true" /><b>Approval queue clear</b><small>No governed actions are waiting.</small></div>
            ) : pending.map((decision) => (
              <article key={decision.id}>
                <header><span><StatusPill status="pending" /><small>{decision.agent}</small></span><time>{formatTime(decision.timestamp)}</time></header>
                <h3>{decision.decision}</h3>
                <p>{decision.reason}</p>
                <div className="gov-approval-impact">
                  <span><Target aria-hidden="true" /><span><small>EXPECTED IMPACT</small><b>{decision.expectedImpact}</b></span></span>
                  <span><CircleDollarSign aria-hidden="true" /><span><small>COST IMPACT</small><b>{currency(decision.costImpact)}</b></span></span>
                </div>
                <div className="gov-approval-actions">
                  <button
                    className="reject"
                    disabled={approvalInFlight === decision.id}
                    onClick={() => void actOnDecision(decision, "reject")}
                  ><X aria-hidden="true" /> Reject</button>
                  <button
                    className="approve"
                    disabled={approvalInFlight === decision.id}
                    onClick={() => void actOnDecision(decision, "approve")}
                  >
                    {approvalInFlight === decision.id ? <LoaderCircle className="gov-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
                    Approve
                  </button>
                </div>
              </article>
            ))}
          </div>
        </section>
      </div>
    </GovernanceShell>
  );
}

function currency(value: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
    signDisplay: value < 0 ? "always" : "auto",
  }).format(value);
}

function formatTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  }).format(date) + " UTC";
}

function formatAction(action: Record<string, unknown>) {
  const raw = String(action.action || action.type || "Review proposed action");
  return raw
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}
