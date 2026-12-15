"use client";
import Page from "@/components/Page";
import { useCallback, useEffect, useState } from "react";
import Icon from "@/components/Icons";
import { useUser } from "@/components/Shell";
import { api } from "@/lib/api";

type Kind = "retrieval" | "answers";
type Summary = Record<string, any>;
type Run = { id: string; kind: Kind; label: string; created_at: string; questions: number; summary: Summary; errors?: number };
type Detail = {
  id: number; question: string; machine: string; ranks?: Record<string, number>;
  answerable?: boolean; found?: boolean; unsupported?: string[];
};
type State = { running: boolean; progress: string; error: string };
type FeedbackReport = {
  helpful: number; not_helpful: number; unrated: number;
  recent_not_helpful: { id: number; question: string; answer: string; note: string; machine: string; user: string; date: string }[];
};

function UserFeedback() {
  const [report, setReport] = useState<FeedbackReport | null>(null);
  useEffect(() => { api<FeedbackReport>("/feedback").then(setReport).catch(() => {}); }, []);
  if (!report) return null;
  const rated = report.helpful + report.not_helpful;
  return (
    <section className="stack">
      <h2>What technicians think of the answers</h2>
      <div className="tiles">
        <div className="panel tile"><span className="small muted">Marked helpful</span><b>{report.helpful}</b><span className="small muted">answers</span></div>
        <div className="panel tile"><span className="small muted">Marked not helpful</span><b>{report.not_helpful}</b><span className="small muted">answers</span></div>
        <div className="panel tile"><span className="small muted">Helpful share</span><b>{rated ? `${Math.round((report.helpful / rated) * 100)}%` : "–"}</b><span className="small muted">of rated answers</span></div>
      </div>
      {report.recent_not_helpful.length > 0 ? (
        <div className="panel stack">
          <h3>Recent answers marked not helpful</h3>
          {report.recent_not_helpful.map((f) => (
            <div key={f.id} className="log">
              <div className="log-head"><b>{f.question || "(question not found)"}</b><span className="tag">{f.machine}</span></div>
              <p className="muted small">{f.answer}</p>
              {f.note && <p className="small"><b>Note:</b> {f.note}</p>}
              <p className="muted small">{f.user}, {f.date}</p>
            </div>
          ))}
        </div>
      ) : <p className="muted small">No answer has been marked not helpful yet.</p>}
    </section>
  );
}

const MODES: [string, string][] = [
  ["bm25", "Keyword only"], ["vector", "Vectors only"], ["hybrid", "Hybrid"], ["hybrid_rerank", "Hybrid + re-ranker"],
];
const RETRIEVAL: [string, string, string][] = [
  ["hit_at_5", "Right page in top 5", "Questions where a correct page was retrieved"],
  ["hit_at_1", "Right page ranked first", "Questions where the top result was correct"],
  ["mrr", "Mean reciprocal rank", "100% means the correct page is always first"],
];
const ANSWERS: [string, string, boolean][] = [
  ["faithfulness", "Faithfulness", true],
  ["hallucination_rate", "Hallucination rate", false],
  ["answered_when_answerable", "Answered when the manual covers it", true],
  ["refused_when_unanswerable", "Refused when it does not", true],
  ["cited_the_right_page", "Cited the right page", true],
];
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${Math.round(v * 1000) / 10}%`);
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function Bars({ title, hint, rows }: { title: string; hint: string; rows: { label: string; value: number }[] }) {
  return (
    <figure className="panel chart">
      <figcaption><strong>{title}</strong><span className="muted small">{hint}</span></figcaption>
      {rows.map((r) => (
        <div key={r.label} className={`bar${r.value === Math.max(...rows.map((x) => x.value)) ? " best" : ""}`} title={`${r.label}: ${pct(r.value)}`}>
          <span>{r.label}</span>
          <div><i style={{ width: `${r.value * 100}%` }} /></div>
          <b>{pct(r.value)}</b>
        </div>
      ))}
    </figure>
  );
}

function Compare({ runs, kind }: { runs: Run[]; kind: Kind }) {
  const list = runs.filter((r) => r.kind === kind); // newest first
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  if (list.length < 2) return null;
  const a = list.find((r) => r.id === before) ?? list[list.length - 1];
  const b = list.find((r) => r.id === after) ?? list[0];
  const metrics = kind === "retrieval"
    ? RETRIEVAL.map(([k, label]) => ({ label, up: true, a: a.summary.hybrid_rerank?.[k], b: b.summary.hybrid_rerank?.[k] }))
    : ANSWERS.map(([k, label, up]) => ({ label, up, a: a.summary[k], b: b.summary[k] }));

  const select = (value: string, onChange: (v: string) => void, name: string) => (
    <label>{name}
      <select id={`${kind}-${name}`} value={value} onChange={(e) => onChange(e.target.value)}>
        {list.map((r) => <option key={r.id} value={r.id}>{r.label || "Run"} · {when(r.created_at)} · {r.questions} questions</option>)}
      </select>
    </label>
  );

  return (
    <div className="panel">
      <h2>Before and after: {kind}</h2>
      <div className="grid2">{select(a.id, setBefore, "Before")}{select(b.id, setAfter, "After")}</div>
      <div className="scroll">
        <table>
          <thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Change</th></tr></thead>
          <tbody>
            {metrics.map((m) => {
              const diff = m.a == null || m.b == null ? null : Math.round((m.b - m.a) * 1000) / 10;
              const good = diff !== null && (diff > 0) === m.up;
              return (
                <tr key={m.label}>
                  <td>{m.label}</td><td>{pct(m.a)}</td><td>{pct(m.b)}</td>
                  <td>
                    {diff === null ? "–" : diff === 0 ? "no change"
                      : <span className={`tag ${good ? "good" : "bad"}`}>{diff > 0 ? "+" : ""}{diff} pts {good ? "better" : "worse"}</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function Quality() {
  const user = useUser();
  const [runs, setRuns] = useState<Run[]>([]);
  const [state, setState] = useState<State>({ running: false, progress: "", error: "" });
  const [details, setDetails] = useState<Record<Kind, Detail[]>>({ retrieval: [], answers: [] });
  const [limit, setLimit] = useState(10);
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<{ runs: Run[]; state: State }>("/eval/runs")
      .then((d) => { setRuns(d.runs); setState(d.state); })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!state.running) return;
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [state.running, load]);

  const retrieval = runs.find((r) => r.kind === "retrieval");
  const answers = runs.find((r) => r.kind === "answers");
  useEffect(() => {
    for (const [kind, id] of [["retrieval", retrieval?.id], ["answers", answers?.id]] as const) {
      if (id) {
        api<{ details: Detail[] }>(`/eval/runs/${id}`)
          .then((d) => setDetails((prev) => ({ ...prev, [kind]: d.details })))
          .catch(() => {});
      }
    }
  }, [retrieval?.id, answers?.id]);

  async function start(kind: Kind) {
    setError("");
    try {
      await api("/eval/runs", { body: { kind, limit, label } });
      setState({ running: true, progress: "Starting", error: "" });
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const misses = details.retrieval.filter((d) => !d.ranks?.hybrid_rerank);
  const flagged = details.answers.filter((d) => d.unsupported?.length || d.found !== d.answerable);

  return (
    <Page>
      <div className="page-head">
        <h1>Answer quality</h1>
        <p>How often search finds the right manual page, and how faithful the written answers are, measured on 100 test questions.</p>
      </div>
      {(error || state.error) && <p className="notice bad" role="alert"><Icon name="warning" />{error || state.error}</p>}
      {user.role === "admin" && (
        <div className="panel stack">
          <div className="grid2">
            <label>Run label<input id="label" value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} placeholder="after new chunking" /></label>
            <label>Questions for the answer test<input id="limit" type="number" min={1} max={100} value={limit} onChange={(e) => setLimit(Number(e.target.value))} /></label>
          </div>
          <div className="row">
            <button className="primary" disabled={state.running} onClick={() => start("retrieval")}>Test retrieval (all questions)</button>
            <button disabled={state.running} onClick={() => start("answers")}>Test answers with Gemini</button>
            {state.running && <span className="thinking"><span className="spinner" />{state.progress}</span>}
          </div>
          <p className="muted small">The answer test uses about two Gemini requests per question, so free quotas limit how many you can run.</p>
        </div>
      )}
      {runs.length === 0 && <div className="panel empty"><strong>No test runs yet</strong>{user.role === "admin" ? "Run a retrieval test above to get a baseline." : "An admin can run the tests."}</div>}

      {retrieval && (
        <>
          <h2>Retrieval, {retrieval.questions} questions <span className="muted small">{when(retrieval.created_at)}</span></h2>
          <div className="charts">
            {RETRIEVAL.map(([key, title, hint]) => (
              <Bars key={key} title={title} hint={hint}
                rows={MODES.filter(([m]) => retrieval.summary[m]).map(([m, name]) => ({ label: name, value: retrieval.summary[m][key] }))} />
            ))}
          </div>
          {misses.length > 0 && (
            <details className="panel">
              <summary>Questions still missed ({misses.length})</summary>
              <ul>{misses.map((d) => <li key={d.id}>{d.machine}: {d.question}</li>)}</ul>
            </details>
          )}
        </>
      )}

      {answers && (
        <>
          <h2>
            Answers, {answers.questions} questions{" "}
            <span className="muted small">{when(answers.created_at)}{answers.errors ? ` · ${answers.errors} skipped (Gemini unavailable)` : ""}</span>
          </h2>
          <div className="tiles">
            {ANSWERS.map(([key, title, up]) => (
              <div key={key} className="panel tile">
                <span className="small muted">{title}</span>
                <b>{pct(answers.summary[key])}</b>
                <span className="small muted">{up ? "higher is better" : "lower is better"}</span>
              </div>
            ))}
          </div>
          {flagged.length > 0 && (
            <details className="panel">
              <summary>Questions to look at ({flagged.length})</summary>
              <ul>
                {flagged.map((d) => (
                  <li key={d.id}>
                    {d.machine}: {d.question}
                    <span className="muted small">
                      {d.found !== d.answerable ? (d.answerable ? " (not answered)" : " (should have refused)") : ""}
                      {d.unsupported?.length ? ` unsupported: ${d.unsupported.join("; ")}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}

      <Compare runs={runs} kind="retrieval" />
      <Compare runs={runs} kind="answers" />
      <UserFeedback />
    </Page>
  );
}
