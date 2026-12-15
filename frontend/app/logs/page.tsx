"use client";
import Page from "@/components/Page";
import { useCallback, useEffect, useState } from "react";
import Confirm from "@/components/Confirm";
import Icon from "@/components/Icons";
import { useUser } from "@/components/Shell";
import { api, atLeast, Log, Machine } from "@/lib/api";

export default function Logs() {
  const user = useUser();
  const [machines, setMachines] = useState<Machine[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [machine, setMachine] = useState("");
  const [status, setStatus] = useState("");
  const [form, setForm] = useState({ machine_id: "", fault_code: "", symptom: "", action: "" });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [shown, setShown] = useState(20);

  const load = useCallback(() => {
    const query = new URLSearchParams();
    if (machine) query.set("machine_id", machine);
    if (status) query.set("status", status);
    api<Log[]>(`/logs?${query}`).then((l) => { setLogs(l); setShown(20); }).catch((e) => setError(e.message));
  }, [machine, status]);

  useEffect(() => {
    api<Machine[]>("/machines").then(setMachines).catch((e) => setError(e.message));
    const params = new URLSearchParams(window.location.search);
    const id = params.get("machine");
    if (id) setForm((f) => ({ ...f, machine_id: id, fault_code: params.get("code") ?? "" }));
  }, []);
  useEffect(load, [load]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setMessage("");
    try {
      await api("/logs", { body: { ...form, machine_id: Number(form.machine_id) } });
      setForm({ ...form, fault_code: "", symptom: "", action: "" });
      setMessage(atLeast(user, "supervisor") ? "Fix saved." : "Fix saved. A supervisor will review it.");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function review(id: number, next: string) {
    try {
      await api(`/logs/${id}`, { method: "PATCH", body: { status: next } });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const field = (key: keyof typeof form) => ({
    id: key,
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setForm({ ...form, [key]: e.target.value }),
  });
  const options = machines.map((m) => <option key={m.id} value={m.id}>{m.brand} {m.model}</option>);

  return (
    <Page>
      <div className="page-head">
        <h1>Fix log</h1>
        <p>Record what fixed a fault, so the next person gets your tip alongside the manual. A supervisor reviews each new entry.</p>
      </div>
      <form className="panel stack" onSubmit={save}>
        <h2>Record a fix</h2>
        <div className="grid2">
          <label>Machine<select required {...field("machine_id")}><option value="">Choose…</option>{options}</select></label>
          <label>Fault code (if any)<input maxLength={40} {...field("fault_code")} placeholder="E07, ocA, F0001" /></label>
        </div>
        <label>What was wrong <span className="hint">What you saw or heard</span><textarea required minLength={3} maxLength={1000} rows={2} {...field("symptom")} /></label>
        <label>What fixed it<textarea required minLength={3} maxLength={2000} rows={2} {...field("action")} placeholder="Replaced capacitor, fault cleared" /></label>
        {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
        {message && <p className="notice good" role="status"><Icon name="check" />{message}</p>}
        <button className="primary"><Icon name="plus" />Save fix</button>
      </form>

      <div className="row filters">
        <select id="filter-machine" aria-label="Filter by machine" value={machine} onChange={(e) => setMachine(e.target.value)}>
          <option value="">All machines</option>{options}
        </select>
        <select id="filter-status" aria-label="Filter by review status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option>
          <option value="pending">Waiting for review</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
        </select>
        <span className="muted small">{logs.length === 200 ? "Latest 200 entries" : `${logs.length} entries`}</span>
      </div>

      {logs.length === 0 && <div className="panel empty"><strong>No fixes match</strong>Change the filters, or record the first fix above.</div>}
      {logs.slice(0, shown).map((l) => (
        <article key={l.id} className="panel log">
          <div className="log-head">
            <span className="code">{l.fault_code || "No code"}</span>
            <span>{l.machine}</span>
            <span className={`tag ${l.status === "approved" ? "good" : l.status === "rejected" ? "bad" : "warn"}`}>
              {l.status === "pending" ? "waiting for review" : l.status}
            </span>
            {l.synthetic && <span className="tag">sample data</span>}
          </div>
          <dl>
            <dt>Problem</dt><dd>{l.symptom}</dd>
            <dt>Fix</dt><dd>{l.action}</dd>
          </dl>
          <div className="row spread">
            <span className="muted small">{l.date}, {l.technician}</span>
            {atLeast(user, "supervisor") && (
              <span className="row">
                {l.status !== "approved" && <button className="small" onClick={() => review(l.id, "approved")}><Icon name="check" />Approve</button>}
                {l.status !== "rejected" && <button className="small" onClick={() => review(l.id, "rejected")}><Icon name="x" />Reject</button>}
                {atLeast(user, "admin") && <Confirm label="Delete" onConfirm={() => api(`/logs/${l.id}`, { method: "DELETE" }).then(load).catch((e) => setError(e.message))} />}
              </span>
            )}
          </div>
        </article>
      ))}
      {logs.length > shown && (
        <button style={{ alignSelf: "center" }} onClick={() => setShown((n) => n + 20)}>
          Show more ({logs.length - shown} left)
        </button>
      )}
    </Page>
  );
}
