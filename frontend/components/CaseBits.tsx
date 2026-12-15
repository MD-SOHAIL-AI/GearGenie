"use client";
import Link from "next/link";
import Icon, { IconName } from "@/components/Icons";
import { ago, AssetState, CaseEvent, CaseStatus, FaultCase, Priority, PRIORITY_LABEL, STATUS_LABEL } from "@/lib/api";

export function StatusPill({ status }: { status: CaseStatus }) {
  return <span className={`pill status-${status}`}>{STATUS_LABEL[status]}</span>;
}

export function PriorityPill({ priority }: { priority: Priority }) {
  if (priority === "normal") return null;
  return <span className={`pill prio-${priority}`}>{PRIORITY_LABEL[priority]}</span>;
}

const STATE_TEXT: Record<AssetState, string> = { ok: "Running", fault: "Fault open", down: "Stopped", retired: "Retired" };
export function StateDot({ state }: { state: AssetState }) {
  return <span className={`state state-${state}`}>{STATE_TEXT[state]}</span>;
}

export function CaseRow({ c, showAsset = true }: { c: FaultCase; showAsset?: boolean }) {
  return (
    <Link href={`/cases?id=${c.id}`} className={`case-row prio-edge-${c.priority}`}>
      <div className="case-main">
        <div className="case-title">
          {c.fault_code && <span className="code">{c.fault_code}</span>}
          <span>{c.title.replace(new RegExp(`^${c.fault_code.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*`), "") || c.title}</span>
        </div>
        <div className="case-meta">
          {showAsset && c.asset && <span>{c.asset.name} <span className="muted">({c.asset.tag})</span></span>}
          <span>#{c.id}, opened {ago(c.created_at)}</span>
          {c.assigned_to && <span>Assigned to {c.assigned_to}</span>}
        </div>
      </div>
      <div className="case-side">
        {c.machine_stopped && <span className="pill stopped">Machine stopped</span>}
        <PriorityPill priority={c.priority} />
        <StatusPill status={c.status} />
      </div>
    </Link>
  );
}

const EVENT_ICON: Record<CaseEvent["kind"], IconName> = {
  opened: "warning", status: "check", note: "pencil", reading: "quality", assigned: "users", chat: "compose",
};

export function Timeline({ events, caseLinks }: {
  events: (CaseEvent & { case_id?: number; case_title?: string })[]; caseLinks?: boolean;
}) {
  if (!events.length) return <p className="muted small">Nothing recorded yet.</p>;
  return (
    <ol className="timeline">
      {events.map((e) => (
        <li key={e.id} className={`ev ev-${e.kind}`}>
          <span className="ev-icon"><Icon name={EVENT_ICON[e.kind]} size={14} /></span>
          <div className="ev-body">
            {e.kind === "reading" ? (
              <p><span className="muted">{e.label}</span> <b className="reading-value">{e.value} {e.unit}</b>{e.text && <span className="muted"> ({e.text})</span>}</p>
            ) : e.kind === "opened" ? (
              <p><b>Fault reported.</b> {e.text}</p>
            ) : (
              <p className={e.kind === "note" ? "" : "muted"}>{e.text}</p>
            )}
            <p className="ev-meta">
              {e.user}, {ago(e.created_at)}
              {caseLinks && e.case_id && <> on <Link href={`/cases?id=${e.case_id}`}>#{e.case_id} {e.case_title}</Link></>}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}
