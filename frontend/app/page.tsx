"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import AssistantMessage from "@/components/AssistantMessage";
import Composer, { ComposerHandle } from "@/components/Composer";
import Icon from "@/components/Icons";
import MachinePicker, { targetName } from "@/components/MachinePicker";
import { useApp } from "@/components/Shell";
import SourcePanel from "@/components/SourcePanel";
import { api, Conversation, ConversationDetail, Machine, Message, Reading, Source, stream, StreamEvent } from "@/lib/api";

type Pending = {
  question: string; // shown until the server confirms it was saved
  stage: "search" | "write";
  sources: Extract<StreamEvent, { type: "sources" }>["sources"] | null;
};

// Starters that the loaded manuals answer well, so a first-time user sees what to type.
const SUGGESTIONS: Record<string, [string, string][]> = {
  Delta: [["ocA when the motor starts", "Overcurrent during acceleration"], ["Drive shows oH1", "Overheating by mid-afternoon"],
    ["How do I set the acceleration time?", "Parameter settings"], ["GFF right after start", "Ground fault"]],
  ABB: [["F0001 on start", "Overcurrent trip"], ["F0002 when the fan stops", "DC overvoltage"],
    ["Drive overtemperature, F0003", "Cooling checks"], ["How do I reset a fault?", "Keypad steps"]],
  Siemens: [["F1 overcurrent on start", "What to check first"], ["Motor overtemperature F11", "Overload causes"],
    ["F3 undervoltage at random", "Supply checks"], ["How do I reset a fault?", "Keypad steps"]],
  Pump: [["Pump runs but gives no water", "Priming and suction"], ["Motor hums but does not start", "Starter and capacitor"]],
};
const GENERIC: [string, string][] = [["Overcurrent trip on start", "Common causes"], ["Drive is overheating", "Cooling checks"],
  ["How do I reset a fault?", "Keypad steps"], ["Motor runs rough", "Mechanical and electrical checks"]];

export default function ChatPage() {
  return <Suspense fallback={null}><Chat /></Suspense>;
}

function Chat() {
  const params = useSearchParams();
  const chatParam = Number(params.get("c")) || null;
  const router = useRouter();
  const { refreshChats, setCurrentChat, menuButton } = useApp();

  const [machines, setMachines] = useState<Machine[] | null>(null);
  const [target, setTarget] = useState("");
  const [chatId, setChatId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<Source | null>(null);
  const [reading, setReading] = useState<Reading | null>(null);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [caseId, setCaseId] = useState<number | null>(null);
  const [prefill, setPrefill] = useState("");
  const [note, setNote] = useState("");
  const created = useRef<number | null>(null); // a chat made here: its URL change must not reload it
  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<ComposerHandle>(null);

  const savedTarget = useCallback((list: Machine[]) => {
    try {
      const saved = localStorage.getItem("gg-target") ?? "";
      if (list.some((m) => m.manuals && (saved === `m:${m.id}` || saved === `b:${m.brand}`))) return saved;
    } catch {}
    return "";
  }, []);

  useEffect(() => {
    api<Machine[]>("/machines").then((list) => {
      setMachines(list);
      setTarget((t) => t || savedTarget(list));
    }).catch((e) => { setMachines([]); setError(e.message); });
  }, [savedTarget]);

  useEffect(() => {
    setCurrentChat(chatParam);
    if (chatParam && chatParam === created.current) return;
    abort.current?.abort();
    setPanel(null);
    setReading(null);
    setError("");
    if (!created.current || chatParam !== created.current) setNote("");
    if (!chatParam) {
      setChatId(null);
      setMessages([]);
      setCaseId(null);
      if (machines) setTarget(savedTarget(machines));
      setTimeout(() => composer.current?.focus(), 0);
      return;
    }
    setLoading(true);
    api<ConversationDetail>(`/conversations/${chatParam}`)
      .then((c) => {
        setChatId(c.id);
        setMessages(c.messages);
        setTarget(c.target);
        setCaseId(c.case_id);
        // Opened from a fault case: offer the case's fault as the first question.
        const ask = params.get("ask");
        if (ask && !c.messages.length) setPrefill(ask);
      })
      .catch((e) => { setError(e.message); setChatId(null); setMessages([]); })
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatParam]);

  // Fill the message box once it is on screen (it remounts when loading ends).
  useEffect(() => {
    if (loading || !prefill) return;
    composer.current?.setText(prefill);
    setPrefill("");
  }, [loading, prefill]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
  }, [messages, pending]);

  function remember(t: string) {
    try { localStorage.setItem("gg-target", t); } catch {}
  }

  function changeTarget(t: string) {
    remember(t);
    setTarget(t);
    if (messages.length || chatId) router.push("/"); // a chat stays with its machine; a new machine starts a new chat
    setTimeout(() => composer.current?.focus(), 0);
  }

  async function run(id: number, body: { question?: string; regenerate?: boolean }, shown: string) {
    const controller = new AbortController();
    abort.current = controller;
    setPending({ question: shown, stage: "search", sources: null });
    let saved = !shown;
    try {
      await stream(`/conversations/${id}/messages`, body, (e) => {
        if (e.type === "user") {
          saved = true;
          setMessages((m) => [...m, e.message]);
          setPending((p) => p && { ...p, question: "" });
          refreshChats();
        } else if (e.type === "status") setPending((p) => p && { ...p, stage: e.stage });
        else if (e.type === "sources") setPending((p) => p && { ...p, sources: e.sources });
        else if (e.type === "message") setMessages((m) => [...m, e.message]);
        else if (e.type === "error") setError(e.text);
      }, controller.signal);
    } catch (err) {
      if ((err as { status?: number }).status === 404 && !saved && shown && target) {
        // The chat was deleted elsewhere (another tab or device): carry on in a new one with the same context.
        abort.current = null;
        setPending(null);
        return recover(shown);
      }
      if ((err as Error).name === "AbortError") setError("Stopped. If the answer was nearly done, it appears when you reopen this chat.");
      else setError((err as Error).message);
      if (!saved) composer.current?.setText(shown);
    } finally {
      if (abort.current === controller) abort.current = null;
      setPending(null);
      refreshChats();
    }
  }

  async function send(question: string) {
    if (!target || pending) return;
    setError("");
    setReading(null);
    let id = chatId;
    if (!id) {
      try {
        const chat = await api<Conversation>("/conversations", { body: { target } });
        id = chat.id;
        created.current = id;
        setChatId(id);
        router.replace(`/?c=${id}`);
      } catch (err) {
        setError((err as Error).message);
        composer.current?.setText(question);
        return;
      }
    }
    await run(id, { question }, question);
  }

  async function recover(question: string) {
    try {
      const carry = messages.slice(-12).map((m) => ({ role: m.role, text: m.text.slice(0, 4000) }));
      const chat = await api<Conversation>("/conversations", { body: { target, carry } });
      created.current = chat.id;
      setChatId(chat.id);
      setCaseId(null);
      const fresh = await api<ConversationDetail>(`/conversations/${chat.id}`);
      setMessages(fresh.messages);
      router.replace(`/?c=${chat.id}`);
      setNote("This chat had been deleted, so it continues here as a new chat.");
      await run(chat.id, { question }, question);
    } catch (err) {
      setError((err as Error).message);
      composer.current?.setText(question);
    }
  }

  function regenerate() {
    if (!chatId || pending) return;
    const lastUser = messages.map((m) => m.role).lastIndexOf("user");
    setMessages((m) => m.slice(0, lastUser + 1));
    setError("");
    run(chatId, { regenerate: true }, "");
  }

  async function photo(file: File) {
    setPhotoBusy(true);
    setError("");
    setReading(null);
    try {
      const form = new FormData();
      form.append("file", await shrink(file), "photo.jpg");
      setReading(await api<Reading>("/photo", { form }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPhotoBusy(false);
    }
  }

  const list = machines ?? [];
  const name = targetName(target, list);
  const machineId = target.startsWith("m:") ? Number(target.slice(2)) : null;
  const selected = list.find((m) => m.id === machineId);
  const suggestions = (selected?.category === "Pump" ? SUGGESTIONS.Pump
    : SUGGESTIONS[selected?.brand ?? target.slice(2)]) ?? GENERIC;
  const empty = !messages.length && !pending && !loading;
  const lastAssistant = messages.map((m) => m.role).lastIndexOf("assistant");

  const composerBox = (
    <>
      {reading && (
        <div className="attachment" role="status">
          <Icon name="camera" />
          <span className="what">
            Photo shows <b>{[reading.brand, reading.model].filter(Boolean).join(" ") || "no readable nameplate"}</b>
            {reading.error_code && <> with code <b>{reading.error_code}</b></>} ({reading.confidence} confidence)
          </span>
          {reading.matches.slice(0, 2).map((m) => (
            <button key={m.machine_id} className="small primary" onClick={() => {
              changeTarget(`m:${m.machine_id}`);
              if (reading.error_code) composer.current?.setText(`${reading.error_code} on the display, what should I check?`);
              setReading(null);
            }}>Use {m.brand} {m.model}</button>
          ))}
          {!reading.matches.length && <span className="muted small">No machine in the library matches.</span>}
          <button className="icon-btn" onClick={() => setReading(null)} aria-label="Dismiss photo result"><Icon name="x" /></button>
        </div>
      )}
      <Composer ref={composer} busy={!!pending} disabled={!target} photoBusy={photoBusy}
        placeholder={target ? `Ask about the ${name.main}: a fault code or what it's doing` : "Choose a machine first"}
        onSend={send} onStop={() => abort.current?.abort()} onPhoto={photo} />
    </>
  );

  return (
    <div className="chat-area">
      <div className="chat-main">
        <div className="topbar">
          {menuButton}
          {list.length > 0 && <MachinePicker machines={list} target={target} onChange={changeTarget} />}
          {caseId && <Link href={`/cases?id=${caseId}`} className="case-link-chip"><Icon name="warning" size={15} />Case #{caseId}</Link>}
          <span className="spacer" />
          <button className="icon-btn mobile-only" onClick={() => router.push("/")} aria-label="New chat"><Icon name="compose" /></button>
        </div>

        <div className="scroller" ref={scroller}>
          {empty ? (
            <div className="column welcome">
              {!target ? (
                <>
                  <h1>Which machine are you working on?</h1>
                  <p className="lead">Answers come only from that machine&rsquo;s manual, so pick it first. You can also scan its nameplate.</p>
                  {machines === null ? <p className="loading" style={{ height: "auto" }}><span className="spinner" />Loading machines…</p>
                    : list.length === 0 ? <div className="panel empty"><strong>No machines yet</strong>An admin can add machines and manuals on the Manuals page.</div>
                    : (
                      <div className="machines">
                        {list.map((m) => (
                          <button key={m.id} disabled={!m.manuals} onClick={() => changeTarget(`m:${m.id}`)}>
                            <small>{m.brand}</small><b>{m.model}</b>
                            <span className="state">{m.manuals ? `${m.category}, manual ready` : "No manual yet"}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  {composerBox}
                </>
              ) : (
                <>
                  <h1>What&rsquo;s the {name.main} doing?</h1>
                  <p className="lead">Type the fault code or describe the problem. Answers cite pages from the {name.sub} {name.main} manual.</p>
                  {composerBox}
                  <div className="suggestions">
                    {suggestions.map(([q, hint]) => (
                      <button key={q} onClick={() => send(q)}>{q}<span>{hint}</span></button>
                    ))}
                  </div>
                </>
              )}
              {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
            </div>
          ) : (
            <div className="column thread" aria-live="polite">
              {loading && <p className="loading" style={{ height: "40vh" }}><span className="spinner" />Loading chat…</p>}
              {messages.map((m, i) => m.role === "user" ? (
                <p key={m.id} className="msg-user">{m.text}</p>
              ) : m.answer ? (
                <AssistantMessage key={m.id} message={m} answer={m.answer} last={i === lastAssistant} busy={!!pending}
                  machineId={machineId} onOpen={setPanel} onRegenerate={regenerate}
                  onRated={(r) => setMessages((all) => all.map((x) => x.id === r.id ? r : x))} />
              ) : (
                <div key={m.id} className="msg-ai carried"><img src="/icon.svg" alt="GearGenie" /><div className="msg-body"><p>{m.text}</p></div></div>
              ))}
              {note && <p className="notice" role="status"><Icon name="info" />{note}</p>}
              {pending && (
                <>
                  {pending.question && <p className="msg-user">{pending.question}</p>}
                  <div className="msg-ai">
                    <img src="/icon.svg" alt="GearGenie" />
                    <div className="thinking" role="status">
                      {pending.stage === "search" && !pending.sources
                        ? <span className="stage"><span className="spinner" /><span className="shimmer">Searching the {name.main} manual…</span></span>
                        : <span className="stage done"><Icon name="check" size={16} />
                            {pending.sources?.length
                              ? `Found ${pending.sources.length} passages on pages ${[...new Set(pending.sources.map((s) => s.page))].slice(0, 5).join(", ")}`
                              : "No matching passage in the manual"}
                          </span>}
                      {pending.stage === "write" && <span className="stage"><span className="spinner" /><span className="shimmer">Writing the answer…</span></span>}
                    </div>
                  </div>
                </>
              )}
              {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
            </div>
          )}
        </div>

        {!empty && (
          <div className="composer-wrap">
            <div className="column">
              {composerBox}
              <p className="disclaimer">GearGenie can make mistakes. Check the cited page, and lock out power before you work.</p>
            </div>
          </div>
        )}
      </div>
      {panel && <SourcePanel source={panel} onClose={() => setPanel(null)} />}
    </div>
  );
}

/** Phone cameras produce huge files; 1600 px is plenty to read a nameplate. */
async function shrink(file: File): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = bitmap.width * scale;
    canvas.height = bitmap.height * scale;
    canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve) => canvas.toBlob((b) => resolve(b ?? file), "image/jpeg", 0.9));
  } catch {
    return file;
  }
}
