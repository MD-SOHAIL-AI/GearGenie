"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { CaseRow, StateDot, Timeline } from "@/components/CaseBits";
import Icon from "@/components/Icons";
import Page from "@/components/Page";
import { useApp } from "@/components/Shell";
import { ago, api, Asset, AssetDetail, atLeast, duration, Machine } from "@/lib/api";

export default function AssetsPage() {
  return <Suspense fallback={null}><Assets /></Suspense>;
}

function Assets() {
  const params = useSearchParams();
  const id = Number(params.get("id")) || null;
  if (params.get("new")) return <AssetForm />;
  if (id && params.get("edit")) return <AssetForm id={id} />;
  if (id) return <AssetView id={id} />;
  return <AssetList />;
}

function AssetList() {
  const { user } = useApp();
  const [q, setQ] = useState("");
  const [retired, setRetired] = useState(false);
  const [assets, setAssets] = useState<Asset[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => {
      api<Asset[]>(`/assets?${new URLSearchParams({ q, include_retired: String(retired) })}`).then(setAssets).catch((e) => setError(e.message));
    }, q ? 250 : 0);
    return () => clearTimeout(timer);
  }, [q, retired]);

  const down = assets?.filter((a) => a.state === "down").length ?? 0;
  return (
    <Page>
      <div className="page-head row spread">
        <div className="stack" style={{ gap: 4 }}>
          <h1>Machines</h1>
          <p>Every machine on the floor, with its fault history. Scan the QR label on a machine to open its page.</p>
        </div>
        {atLeast(user, "supervisor") && <Link href="/assets?new=1" className="button primary"><Icon name="plus" />Add machine</Link>}
      </div>
      <div className="row spread">
        <input type="search" className="search" placeholder="Search by name, tag, location or serial" aria-label="Search machines"
          value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="check inline"><input type="checkbox" checked={retired} onChange={(e) => setRetired(e.target.checked)} />Show retired</label>
      </div>
      {down > 0 && <p className="notice bad"><Icon name="warning" />{down} machine{down > 1 ? "s are" : " is"} stopped right now.</p>}
      {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
      {assets === null ? <p className="loading" style={{ height: 120 }}><span className="spinner" />Loading machines…</p>
        : assets.length === 0 ? <div className="panel empty"><strong>No machines {q ? "match" : "yet"}</strong>{q ? "Try another search." : "A supervisor can add the machines on your floor."}</div>
        : (
          <div className="asset-grid">
            {assets.map((a) => (
              <Link key={a.id} href={`/assets?id=${a.id}`} className={`asset-card state-edge-${a.state}`}>
                <div className="row spread"><span className="tag-code">{a.tag}</span><StateDot state={a.state} /></div>
                <b>{a.name}</b>
                <span className="muted small">{a.machine}{a.location ? `, ${a.location}` : ""}</span>
                <span className="small foot">
                  {a.open_cases ? <span className="warn-text">{a.open_cases} open case{a.open_cases > 1 ? "s" : ""}</span>
                    : a.last_fault ? `Last fault ${ago(a.last_fault)}` : "No faults recorded"}
                </span>
              </Link>
            ))}
          </div>
        )}
    </Page>
  );
}

function QrLabel({ asset, onClose }: { asset: AssetDetail; onClose: () => void }) {
  const url = `${window.location.origin}/assets?id=${asset.id}`;
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-label="QR label" onClick={onClose}>
      <div className="modal-card stack" onClick={(e) => e.stopPropagation()}>
        <div className="row spread"><h2>QR label</h2><button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="x" /></button></div>
        <div className="print-label">
          <img src={`/api/qr?text=${encodeURIComponent(url)}`} alt={`QR code for ${asset.name}`} />
          <div>
            <b>{asset.name}</b>
            <span className="tag-code">{asset.tag}</span>
            <span>{asset.machine}</span>
            {asset.location && <span>{asset.location}</span>}
            <small>Scan to report a fault or see its history</small>
          </div>
        </div>
        <p className="muted small">Stick it on the panel door. Phones on the plant network open this machine&rsquo;s page: {url}</p>
        <div className="row"><button className="primary" onClick={() => window.print()}>Print label</button><button className="ghost" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

function AssetView({ id }: { id: number }) {
  const { user } = useApp();
  const router = useRouter();
  const [a, setA] = useState<AssetDetail | null>(null);
  const [error, setError] = useState("");
  const [label, setLabel] = useState(false);
  const closeLabel = useCallback(() => setLabel(false), []);
  useEffect(() => { api<AssetDetail>(`/assets/${id}`).then(setA).catch((e) => setError(e.message)); }, [id]);

  if (!a) return <Page>{error ? <p className="notice bad"><Icon name="warning" />{error}</p> : <p className="loading" style={{ height: 200 }}><span className="spinner" />Loading…</p>}</Page>;
  const open = a.cases.filter((c) => c.status === "open" || c.status === "in_progress");
  const past = a.cases.filter((c) => c.status === "resolved" || c.status === "verified");

  return (
    <Page>
      <Link href="/assets" className="back"><Icon name="chevronLeft" size={16} />All machines</Link>
      <div className="case-head">
        <div className="row" style={{ gap: 10 }}><span className="tag-code">{a.tag}</span><StateDot state={a.state} /></div>
        <h1>{a.name}</h1>
        <p className="muted">{a.machine}{a.location ? `, ${a.location}` : ""}{a.serial ? `. Serial ${a.serial}` : ""}{a.installed_on ? `. Installed ${a.installed_on}` : ""}</p>
      </div>
      <div className="actionbar">
        {!a.retired && <Link href={`/cases?new=1&asset=${a.id}`} className="button primary"><Icon name="warning" />Report a fault</Link>}
        {a.has_manual && (
          <button onClick={() => { try { localStorage.setItem("gg-target", `m:${a.machine_id}`); } catch {} router.push("/"); }}>
            <Icon name="compose" />Ask about this model
          </button>
        )}
        <button onClick={() => setLabel(true)}><Icon name="page" />QR label</button>
        {atLeast(user, "supervisor") && <Link href={`/assets?id=${a.id}&edit=1`} className="button ghost"><Icon name="pencil" />Edit</Link>}
      </div>
      <div className="kpis">
        <div><b>{a.open_cases}</b><span>open cases</span></div>
        <div><b>{a.stats.cases_90d}</b><span>faults in 90 days</span></div>
        <div><b>{duration(a.stats.downtime_90d)}</b><span>downtime in 90 days</span></div>
        <div><b>{a.stats.top_codes[0]?.[0] ?? "–"}</b><span>{a.stats.top_codes[0] ? `most common code (${a.stats.top_codes[0][1]}×)` : "most common code"}</span></div>
      </div>
      {a.notes && <p className="panel small">{a.notes}</p>}

      <section className="stack">
        <h2>Open faults</h2>
        {open.length ? <div className="case-list">{open.map((c) => <CaseRow key={c.id} c={c} showAsset={false} />)}</div>
          : <p className="muted small">None. This machine is running normally.</p>}
      </section>
      {past.length > 0 && (
        <section className="stack">
          <h2>Fault history</h2>
          <div className="case-list">{past.map((c) => <CaseRow key={c.id} c={c} showAsset={false} />)}</div>
        </section>
      )}
      <section className="stack">
        <h2>Timeline</h2>
        <Timeline events={a.timeline} caseLinks />
      </section>
      {label && <QrLabel asset={a} onClose={closeLabel} />}
    </Page>
  );
}

function AssetForm({ id }: { id?: number }) {
  const { user } = useApp();
  const router = useRouter();
  const [machines, setMachines] = useState<Machine[]>([]);
  const [form, setForm] = useState({ machine_id: "", name: "", tag: "", serial: "", location: "", installed_on: "", notes: "", retired: false });
  const [error, setError] = useState("");
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    api<Machine[]>("/machines").then(setMachines).catch((e) => setError(e.message));
    if (id) api<AssetDetail>(`/assets/${id}`).then((a) => setForm({
      machine_id: String(a.machine_id), name: a.name, tag: a.tag, serial: a.serial, location: a.location,
      installed_on: a.installed_on, notes: a.notes, retired: a.retired,
    })).catch((e) => setError(e.message));
  }, [id]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const body = { ...form, machine_id: Number(form.machine_id) };
      const saved = await api<Asset>(id ? `/assets/${id}` : "/assets", { method: id ? "PUT" : "POST", body });
      router.push(`/assets?id=${saved.id}`);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const field = (key: "name" | "tag" | "serial" | "location") => ({
    value: form[key], onChange: (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value }),
  });

  return (
    <Page>
      <Link href={id ? `/assets?id=${id}` : "/assets"} className="back"><Icon name="chevronLeft" size={16} />Back</Link>
      <div className="page-head"><h1>{id ? "Edit machine" : "Add a machine"}</h1>
        <p>One record per physical machine. Its model links it to the right manual.</p></div>
      <form className="panel stack" onSubmit={save}>
        <div className="grid2">
          <label>Name <span className="hint">What people on the floor call it</span><input required minLength={2} maxLength={120} placeholder="Line 2 conveyor drive" {...field("name")} /></label>
          <label>Tag <span className="hint">Printed on the QR label. Letters, numbers and dashes</span><input required minLength={2} maxLength={40} pattern="[A-Za-z0-9][A-Za-z0-9._/\-]*" placeholder="L2-CNV-01" {...field("tag")} /></label>
          <label>Model
            <select required value={form.machine_id} onChange={(e) => setForm({ ...form, machine_id: e.target.value })}>
              <option value="">Choose…</option>
              {machines.map((m) => <option key={m.id} value={m.id}>{m.brand} {m.model}{m.manuals ? "" : " (no manual yet)"}</option>)}
            </select>
          </label>
          <label>Location<input maxLength={120} placeholder="Line 2, packing bay" {...field("location")} /></label>
          <label>Serial number<input maxLength={80} {...field("serial")} /></label>
          <label>Installed on<input type="date" value={form.installed_on} onChange={(e) => setForm({ ...form, installed_on: e.target.value })} /></label>
        </div>
        <label>Notes <span className="hint">Settings, quirks, spare part numbers</span>
          <textarea rows={3} maxLength={2000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>
        {id && <label className="check"><input type="checkbox" checked={form.retired} onChange={(e) => setForm({ ...form, retired: e.target.checked })} />
          <span><b>Retired</b><span className="hint">Hidden from lists; its history is kept</span></span></label>}
        {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
        <div className="row">
          <button className="primary">{id ? "Save changes" : "Add machine"}</button>
          {id && atLeast(user, "admin") && (
            <button type="button" className={armed ? "danger" : "ghost"} onClick={async () => {
              if (!armed) return setArmed(true);
              try { await api(`/assets/${id}`, { method: "DELETE" }); router.push("/assets"); }
              catch (err) { setError((err as Error).message); setArmed(false); }
            }}>{armed ? "Click again to delete" : "Delete"}</button>
          )}
        </div>
      </form>
    </Page>
  );
}
