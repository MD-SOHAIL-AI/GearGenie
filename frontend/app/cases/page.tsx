"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { CaseRow, PriorityPill, StatusPill, Timeline } from "@/components/CaseBits";
import Icon from "@/components/Icons";
import Page from "@/components/Page";
import { useApp } from "@/components/Shell";
import {
  ago, api, Asset, atLeast, CaseDetail, duration, FaultCase, Person, Priority, PRIORITY_LABEL,
} from "@/lib/api";

/** Tells the sidebar to refresh its open-case count. */
const casesChanged = () => window.dispatchEvent(new Event("gg-cases-changed"));

export default function CasesPage() {
  return <Suspense fallback={null}><Cases /></Suspense>;
}

function Cases() {
  const params = useSearchParams();
  const id = Number(params.get("id")) || null;
  if (id) return <CaseView id={id} />;
  if (params.get("new")) return <NewCase assetId={Number(params.get("asset")) || null} />;
  return <CaseList />;
}

// ---------- list ----------

const TABS: [string, string][] = [
  ["active", "Active"], ["mine", "Assigned to me"], ["resolved", "To verify"], ["verified", "Verified"], ["all", "All"],
];

function CaseList() {
  const [tab, setTab] = useState("active");
  const [q, setQ] = useState("");
  const [cases, setCases] = useState<FaultCase[] | null>(null);
  const [summary, setSummary] = useState({ active: 0, stopped: 0, mine: 0, to_verify: 0 });
  const [error, setError] = useState("");

  useEffect(() => {
    const query = new URLSearchParams({ status: tab === "mine" ? "active" : tab, q });
    if (tab === "mine") query.set("mine", "true");
    const timer = setTimeout(() => {
      api<FaultCase[]>(`/cases?${query}`).then(setCases).catch((e) => setError(e.message));
    }, q ? 250 : 0);
    return () => clearTimeout(timer);
  }, [tab, q]);
  useEffect(() => { api<typeof summary>("/cases/summary").then(setSummary).catch(() => {}); }, []);

  return (
    <Page>
      <div className="page-head row spread">
        <div className="stack" style={{ gap: 4 }}>
          <h1>Fault cases</h1>
          <p>Every fault from report to verified fix. Stopped machines and urgent cases come first.</p>
        </div>
        <Link href="/cases?new=1" className="button primary"><Icon name="plus" />Report a fault</Link>
      </div>
      <div className="kpis">
        <div><b>{summary.active}</b><span>active cases</span></div>
        <div className={summary.stopped ? "alert" : ""}><b>{summary.stopped}</b><span>machines stopped</span></div>
        <div><b>{summary.mine}</b><span>assigned to you</span></div>
        <div><b>{summary.to_verify}</b><span>waiting to be verified</span></div>
      </div>
      <div className="row spread">
        <div className="tabs" role="tablist">
          {TABS.map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>
          ))}
        </div>
        <input type="search" className="search" placeholder="Search cases, codes or machines" aria-label="Search cases"
          value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
      {cases === null ? <p className="loading" style={{ height: 120 }}><span className="spinner" />Loading cases…</p>
        : cases.length === 0 ? (
          <div className="panel empty">
            <strong>{tab === "active" && !q ? "No open faults" : "No cases match"}</strong>
            {tab === "active" && !q ? "Everything is running. Report a fault when something stops." : "Try another tab or search."}
          </div>
        ) : <div className="case-list">{cases.map((c) => <CaseRow key={c.id} c={c} />)}</div>}
    </Page>
  );
}

// ---------- report ----------

function NewCase({ assetId }: { assetId: number | null }) {
  const router = useRouter();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [form, setForm] = useState({ asset_id: assetId ? String(assetId) : "", fault_code: "", symptom: "", priority: "normal" as Priority, machine_stopped: false });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Asset[]>("/assets").then(setAssets).catch((e) => setError(e.message)); }, []);
  const asset = assets.find((a) => String(a.id) === form.asset_id);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const c = await api<CaseDetail>("/cases", { body: { ...form, asset_id: Number(form.asset_id) } });
      casesChanged();
      router.push(`/cases?id=${c.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Page>
      <Link href="/cases" className="back"><Icon name="chevronLeft" size={16} />All cases</Link>
      <div className="page-head"><h1>Report a fault</h1><p>Takes a few seconds. You can add readings and notes as you work on it.</p></div>
      <form className="panel stack" onSubmit={submit}>
        <label>Machine
          <select required value={form.asset_id} onChange={(e) => setForm({ ...form, asset_id: e.target.value })}>
            <option value="">Choose the machine…</option>
            {assets.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.tag}){a.location ? `, ${a.location}` : ""}</option>)}
          </select>
          {asset && <span className="hint">{asset.machine}{asset.open_cases ? `. Already has ${asset.open_cases} open case${asset.open_cases > 1 ? "s" : ""}.` : ""}</span>}
        </label>
        <div className="grid2">
          <label>Fault code on the display <span className="hint">Leave empty if there is none</span>
            <input value={form.fault_code} maxLength={40} placeholder="ocA, F0001, E07" onChange={(e) => setForm({ ...form, fault_code: e.target.value })} />
          </label>
          <label>Priority <span className="hint">Critical: production or safety at risk</span>
            <div className="segmented-lg" role="group" aria-label="Priority">
              {(["low", "normal", "high", "critical"] as Priority[]).map((p) => (
                <button type="button" key={p} aria-pressed={form.priority === p} onClick={() => setForm({ ...form, priority: p })}>{PRIORITY_LABEL[p]}</button>
              ))}
            </div>
          </label>
        </div>
        <label>What is happening? <span className="hint">What you see, hear or smell, and when it started</span>
          <textarea rows={3} maxLength={2000} value={form.symptom} placeholder="Trips about 2 seconds after start, motor hums first"
            onChange={(e) => setForm({ ...form, symptom: e.target.value })} />
        </label>
        <label className="check">
          <input type="checkbox" checked={form.machine_stopped} onChange={(e) => setForm({ ...form, machine_stopped: e.target.checked })} />
          <span><b>The machine is stopped</b><span className="hint">Downtime is counted until the case is resolved</span></span>
        </label>
        {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
        <button className="primary" disabled={busy || !form.asset_id || (!form.fault_code.trim() && form.symptom.trim().length < 2)}>
          {busy ? "Saving…" : "Open case"}
        </button>
      </form>
    </Page>
  );
}

// ---------- one case ----------

const READINGS = ["DC bus voltage", "Supply voltage", "Output current", "Motor current", "Insulation resistance",
  "Heatsink temperature", "Motor temperature", "Output frequency", "Vibration"];
const UNITS = ["V", "A", "MΩ", "°C", "Hz", "mm/s", "%", "rpm", "bar"];

function CaseView({ id }: { id: number }) {
  const { user, refreshChats } = useApp();
  const router = useRouter();
  const [c, setC] = useState<CaseDetail | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [error, setError] = useState("");
  const [resolving, setResolving] = useState(false);
  const [entry, setEntry] = useState<"note" | "reading">("note");
  const [draft, setDraft] = useState({ text: "", label: "", value: "", unit: "" });
  const [fix, setFix] = useState({ root_cause: "", action_taken: "", downtime: "" });
  const [busy, setBusy] = useState(false);
  const supervisor = atLeast(user, "supervisor");

  const load = useCallback(() => {
    api<CaseDetail>(`/cases/${id}`).then((d) => {
      setC(d);
      setFix({ root_cause: d.root_cause, action_taken: d.action_taken, downtime: d.downtime_minutes?.toString() ?? "" });
    }).catch((e) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);
  useEffect(() => { if (supervisor) api<Person[]>("/people").then(setPeople).catch(() => {}); }, [supervisor]);

  async function update(body: Record<string, unknown>) {
    setBusy(true);
    setError("");
    try {
      const d = await api<CaseDetail>(`/cases/${id}`, { method: "PATCH", body });
      setC(d);
      casesChanged();
      setResolving(false);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function addEntry(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      setC(await api<CaseDetail>(`/cases/${id}/events`, { body: { kind: entry, ...draft } }));
      casesChanged();
      setDraft({ text: "", label: entry === "reading" ? draft.label : "", value: "", unit: entry === "reading" ? draft.unit : "" });
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function diagnose() {
    try {
      const r = await api<{ conversation_id: number; suggested_question: string }>(`/cases/${id}/chat`, { method: "POST" });
      refreshChats();
      router.push(`/?c=${r.conversation_id}&ask=${encodeURIComponent(r.suggested_question)}`);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!c) return <Page>{error ? <p className="notice bad"><Icon name="warning" />{error}</p> : <p className="loading" style={{ height: 200 }}><span className="spinner" />Loading case…</p>}</Page>;
  const active = c.status === "open" || c.status === "in_progress";
  const rep = c.repeats;
  const nth = rep.same_code + 1;

  return (
    <Page>
      <Link href="/cases" className="back"><Icon name="chevronLeft" size={16} />All cases</Link>
      <div className="case-head">
        <div className="row" style={{ gap: 8 }}>
          <StatusPill status={c.status} />
          <PriorityPill priority={c.priority} />
          {c.machine_stopped && <span className="pill stopped">Machine stopped</span>}
          <span className="muted small">#{c.id}, opened by {c.opened_by} {ago(c.created_at)}</span>
        </div>
        <h1>{c.title}</h1>
        {c.asset && (
          <Link href={`/assets?id=${c.asset.id}`} className="asset-chip">
            <Icon name="machine" /><b>{c.asset.name}</b><span>{c.asset.tag}</span><span>{c.asset.machine}</span>{c.asset.location && <span>{c.asset.location}</span>}
          </Link>
        )}
      </div>

      {rep.same_code > 0 && (
        <div className="callout repeat">
          <span className="head"><Icon name="refresh" />Repeat fault: this is fault number {nth} with {c.fault_code} on this machine in {rep.days} days</span>
          <span>A repeat usually means the earlier fix treated the symptom, not the cause.</span>
          <ul>
            {rep.recent.map((r) => (
              <li key={r.id}><Link href={`/cases?id=${r.id}`}>#{r.id}</Link>, {ago(r.created_at)}: {r.action_taken ? <>fixed by &ldquo;{r.action_taken}&rdquo;{r.root_cause && <>, cause &ldquo;{r.root_cause}&rdquo;</>}</> : "not resolved"}</li>
            ))}
          </ul>
        </div>
      )}
      {rep.same_code === 0 && rep.any >= 2 && (
        <div className="callout repeat"><span className="head"><Icon name="info" />{rep.any} other faults on this machine in {rep.days} days</span></div>
      )}

      <div className="actionbar">
        {c.status === "open" && <button className="primary" disabled={busy} onClick={() => update({ status: "in_progress", ...(c.assigned_to_id ? {} : { assigned_to_id: user.id }) })}>Start work</button>}
        {active && !resolving && <button className={c.status === "in_progress" ? "primary" : ""} disabled={busy} onClick={() => setResolving(true)}><Icon name="check" />Mark resolved</button>}
        {c.status === "resolved" && supervisor && <button className="primary" disabled={busy} onClick={() => update({ status: "verified" })}><Icon name="check" />Verify fix</button>}
        {(c.status === "resolved" || (c.status === "verified" && supervisor)) && <button disabled={busy} onClick={() => update({ status: "in_progress" })}><Icon name="refresh" />Reopen</button>}
        <button onClick={diagnose}><Icon name="compose" />{c.conversation_id ? "Open GearGenie chat" : "Diagnose with GearGenie"}</button>
        {active && <button className="ghost" disabled={busy} onClick={() => update({ machine_stopped: !c.machine_stopped })}>{c.machine_stopped ? "Machine running again" : "Machine has stopped"}</button>}
      </div>
      {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}

      {resolving && (
        <form className="panel stack" onSubmit={(e) => {
          e.preventDefault();
          update({ status: "resolved", root_cause: fix.root_cause, action_taken: fix.action_taken,
            ...(fix.downtime !== "" ? { downtime_minutes: Number(fix.downtime) } : {}) });
        }}>
          <h2>Close out the fault</h2>
          <p className="muted small">This goes into the fix log, so GearGenie can suggest it the next time this fault appears.</p>
          <label>What caused it? <textarea rows={2} required minLength={3} maxLength={2000} value={fix.root_cause}
            placeholder="Water in the motor terminal box after washdown" onChange={(e) => setFix({ ...fix, root_cause: e.target.value })} /></label>
          <label>What fixed it? <textarea rows={2} required minLength={3} maxLength={2000} value={fix.action_taken}
            placeholder="Dried the box, replaced the gland seal, insulation now 200 MΩ" onChange={(e) => setFix({ ...fix, action_taken: e.target.value })} /></label>
          <label>Downtime in minutes <span className="hint">{c.machine_stopped ? "Leave empty to count from when the case was opened" : "Only if the machine was stopped"}</span>
            <input type="number" min={0} value={fix.downtime} onChange={(e) => setFix({ ...fix, downtime: e.target.value })} style={{ maxWidth: 200 }} /></label>
          <div className="row"><button className="primary" disabled={busy}>Resolve case</button><button type="button" className="ghost" onClick={() => setResolving(false)}>Cancel</button></div>
        </form>
      )}

      <div className="case-grid">
        <section className="stack">
          <h2>Work log</h2>
          {c.status !== "verified" && (
            <form className="panel entry" onSubmit={addEntry}>
              <div className="tabs small" role="tablist">
                <button type="button" role="tab" aria-selected={entry === "note"} onClick={() => setEntry("note")}><Icon name="pencil" size={15} />Note</button>
                <button type="button" role="tab" aria-selected={entry === "reading"} onClick={() => setEntry("reading")}><Icon name="quality" size={15} />Reading</button>
              </div>
              {entry === "note" ? (
                <textarea rows={2} maxLength={2000} value={draft.text} aria-label="Note" placeholder="What you checked or found"
                  onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
              ) : (
                <div className="reading-row">
                  <input list="reading-names" value={draft.label} placeholder="What you measured" aria-label="What you measured" maxLength={80}
                    onChange={(e) => setDraft({ ...draft, label: e.target.value })} />
                  <input value={draft.value} placeholder="Value" aria-label="Value" maxLength={40} inputMode="decimal"
                    onChange={(e) => setDraft({ ...draft, value: e.target.value })} />
                  <input list="reading-units" value={draft.unit} placeholder="Unit" aria-label="Unit" maxLength={20}
                    onChange={(e) => setDraft({ ...draft, unit: e.target.value })} />
                  <datalist id="reading-names">{READINGS.map((r) => <option key={r} value={r} />)}</datalist>
                  <datalist id="reading-units">{UNITS.map((u) => <option key={u} value={u} />)}</datalist>
                </div>
              )}
              <div className="row spread">
                <span className="muted small">{entry === "reading" ? "Readings are shared with GearGenie when you ask about this case." : "Notes are shared with GearGenie too."}</span>
                <button className="small primary" disabled={entry === "note" ? draft.text.trim().length < 2 : !draft.label.trim() || !draft.value.trim()}>Add</button>
              </div>
            </form>
          )}
          <Timeline events={[...c.events].reverse()} />
        </section>

        <aside className="panel details">
          <dl>
            <dt>Status</dt><dd><StatusPill status={c.status} /></dd>
            <dt>Priority</dt>
            <dd>
              <select value={c.priority} disabled={!active} aria-label="Priority" onChange={(e) => update({ priority: e.target.value })}>
                {Object.entries(PRIORITY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </dd>
            <dt>Assigned to</dt>
            <dd>
              {supervisor ? (
                <select value={c.assigned_to_id ?? 0} aria-label="Assigned to" onChange={(e) => update({ assigned_to_id: Number(e.target.value) })}>
                  <option value={0}>Nobody</option>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              ) : c.assigned_to_id === user.id ? <>You <button className="small ghost" onClick={() => update({ assigned_to_id: 0 })}>Unassign</button></>
                : <>{c.assigned_to || "Nobody"} {active && <button className="small" onClick={() => update({ assigned_to_id: user.id })}>Take it</button>}</>}
            </dd>
            <dt>Fault code</dt><dd>{c.fault_code || "None"}</dd>
            <dt>Reported</dt><dd>{new Date(c.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</dd>
            {c.resolved_at && <><dt>Resolved</dt><dd>{new Date(c.resolved_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</dd></>}
            <dt>Downtime</dt><dd>{c.downtime_minutes !== null ? duration(c.downtime_minutes) : c.machine_stopped ? `${duration(Math.round((Date.now() - new Date(c.created_at).getTime()) / 60000))} so far` : "–"}</dd>
          </dl>
          {c.symptom && <><h3>Reported problem</h3><p>{c.symptom}</p></>}
          {c.root_cause && <><h3>Cause</h3><p>{c.root_cause}</p></>}
          {c.action_taken && <><h3>Fix</h3><p>{c.action_taken}</p></>}
          {c.log_entry_id && <p className="small"><Link href="/logs">In the fix log</Link>{c.status === "verified" ? " (approved)" : " (waiting for review)"}</p>}
        </aside>
      </div>
    </Page>
  );
}
