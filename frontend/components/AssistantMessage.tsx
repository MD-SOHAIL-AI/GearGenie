"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import Icon from "@/components/Icons";
import { api, Answer, Message, Source } from "@/lib/api";

const onePerPage = <T extends { manual_id: number; page: number }>(sources: T[]) =>
  [...new Map(sources.map((s) => [`${s.manual_id}:${s.page}`, s])).values()];

function Speak({ text }: { text: string }) {
  const [on, setOn] = useState(false);
  useEffect(() => () => { if (on) speechSynthesis.cancel(); }, [on]);
  if (typeof window !== "undefined" && !("speechSynthesis" in window)) return null;
  return (
    <button className="icon-btn" aria-pressed={on} aria-label={on ? "Stop reading" : "Read aloud"} title={on ? "Stop reading" : "Read aloud"}
      onClick={() => {
        speechSynthesis.cancel();
        if (on) return setOn(false);
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.onend = () => setOn(false);
        utterance.onerror = () => setOn(false);
        speechSynthesis.speak(utterance);
        setOn(true);
      }}>
      <Icon name={on ? "stop" : "speaker"} />
    </button>
  );
}

export default function AssistantMessage({ message, answer, last, busy, machineId, onOpen, onRegenerate, onRated }: {
  message: Message; answer: Answer; last: boolean; busy: boolean; machineId: number | null;
  onOpen: (s: Source) => void; onRegenerate: () => void; onRated: (m: Message) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const bySource = new Map(answer.sources.map((s) => [s.n, s]));
  const byLog = new Map(answer.logs.map((l) => [l.id, l]));
  const fixes = answer.mode === "search_only"
    ? answer.logs.map((l) => ({ text: l.action, log_ids: [l.id] }))
    : answer.past_fixes;
  const general = answer.general_advice ?? [];
  const coverage = answer.coverage ?? (answer.found ? "direct" : "none");
  const code = answer.question.match(/\b[A-Za-z]{0,3}\d{1,4}\b/)?.[0] ?? "";

  async function rate(value: number, text = "") {
    try {
      onRated(await api<Message>(`/messages/${message.id}`, { method: "PATCH", body: { feedback: value, note: text } }));
    } catch { /* rating is optional */ }
  }

  const cite = (s: Source) => (
    <button key={`${s.manual_id}:${s.page}`} className="cite" onClick={() => onOpen(s)}
      title={`${s.manual}, page ${s.page}`} aria-label={`Open page ${s.page} of ${s.manual}`}>
      <Icon name="page" />{s.page}
    </button>
  );

  return (
    <div className="msg-ai">
      <img src="/icon.svg" alt="GearGenie" />
      <div className="msg-body">
        {answer.mode === "answer" && coverage === "direct" && <span className="badge good"><Icon name="check" size={14} />From your manual</span>}
        {answer.mode === "answer" && coverage === "related" && (
          <span className="badge warn"><Icon name="info" size={14} />Related pages in your manual, not an exact match</span>
        )}
        {answer.mode === "answer" && coverage === "none" && answer.sources.length > 0 && (
          <span className="badge warn"><Icon name="info" size={14} />Not found in your manual</span>
        )}
        {answer.notice && (
          <div className="callout notice"><span className="head"><Icon name="warning" />The assistant is unavailable</span>{answer.notice}</div>
        )}
        {answer.summary && <p>{answer.summary}</p>}
        {answer.steps.length > 0 && (
          <ol>
            {answer.steps.map((step, i) => (
              <li key={i}>
                {step.text}
                {onePerPage(step.sources.map((n) => bySource.get(n)).filter((s): s is Source => !!s)).map(cite)}
              </li>
            ))}
          </ol>
        )}
        {general.length > 0 && (
          <div className="callout general">
            <span className="head"><Icon name="info" />General guidance (not from your manual)</span>
            <span className="muted small">Common checks for this kind of fault. Confirm against the manufacturer&rsquo;s documentation.</span>
            <ul>{general.map((g) => <li key={g}>{g}</li>)}</ul>
          </div>
        )}
        {answer.safety_warnings.length > 0 && (
          <div className="callout safety">
            <span className="head"><Icon name="warning" />Safety</span>
            <ul>{answer.safety_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          </div>
        )}
        {fixes.length > 0 && (
          <div className="fixes">
            <span className="head"><Icon name="wrench" />What fixed it before at your site</span>
            {fixes.map((fix, i) => (
              <div key={i} className="fix">
                <p>{fix.text}</p>
                {fix.log_ids.map((id) => byLog.get(id)).filter((l) => !!l).map((l) => (
                  <p key={l!.id} className="meta">
                    <span>{l!.technician}, {l!.date}</span>
                    {l!.approved ? <span className="tag good">approved</span> : <span className="tag warn">not reviewed</span>}
                    {l!.synthetic && <span className="tag">sample</span>}
                  </p>
                ))}
              </div>
            ))}
          </div>
        )}
        {answer.follow_up && <p className="follow-up">{answer.follow_up}</p>}
        {answer.sources.length > 0 && answer.mode !== "chat" && (
          <div className="sources">
            <span>{coverage !== "none" || answer.mode === "search_only" ? "Sources" : "Pages checked"}</span>
            {onePerPage(answer.sources).slice(0, 6).map((s) => (
              <button key={`${s.manual_id}:${s.page}`} className="source-chip" onClick={() => onOpen(s)} title={s.section}>
                <b>p.{s.page}</b><span>{s.section.split(" > ").pop() || s.manual}</span>
              </button>
            ))}
          </div>
        )}
        <div className="actions">
          <button className="icon-btn" aria-label="Copy answer" title="Copy" onClick={async () => {
            await navigator.clipboard.writeText(message.text).catch(() => {});
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}>{copied ? <span className="done"><Icon name="check" /></span> : <Icon name="copy" />}</button>
          <Speak text={message.text} />
          <button className="icon-btn" aria-pressed={message.feedback === 1} aria-label="Helpful" title="Helpful"
            onClick={() => { setAsking(false); rate(message.feedback === 1 ? 0 : 1); }}>
            <Icon name="up" />
          </button>
          <button className="icon-btn" aria-pressed={message.feedback === -1} aria-label="Not helpful" title="Not helpful"
            onClick={() => {
              if (message.feedback === -1) { setAsking(false); return rate(0); }
              rate(-1);
              setAsking(true);
            }}>
            <Icon name="down" />
          </button>
          {last && (
            <button className="icon-btn" aria-label="Answer again" title="Answer again" disabled={busy} onClick={onRegenerate}>
              <Icon name="refresh" />
            </button>
          )}
          {machineId && answer.mode !== "chat" && (
            <Link className="button icon-btn" href={`/logs?machine=${machineId}&code=${encodeURIComponent(code)}`}
              aria-label="Record what fixed it" title="Record what fixed it"><Icon name="wrench" /></Link>
          )}
        </div>
        {asking && (
          <form className="feedback-note" onSubmit={(e) => { e.preventDefault(); rate(-1, note); setAsking(false); }}>
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} autoFocus
              placeholder="What was wrong? (optional, goes to your supervisor)" aria-label="What was wrong with this answer" />
            <button className="small">Send</button>
          </form>
        )}
      </div>
    </div>
  );
}
