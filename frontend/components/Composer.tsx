"use client";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import Icon from "@/components/Icons";

type Recognition = {
  lang: string; interimResults: boolean; continuous: boolean;
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void;
  onend: () => void; onerror: () => void; start: () => void; stop: () => void;
};

export type ComposerHandle = { focus: () => void; setText: (t: string) => void };

/** The message box: grows with the text, Enter sends, Shift+Enter adds a line. Voice typing where the browser has it. */
const Composer = forwardRef<ComposerHandle, {
  disabled: boolean; busy: boolean; placeholder: string; photoBusy: boolean;
  onSend: (text: string) => void; onStop: () => void; onPhoto: (file: File) => void;
}>(function Composer({ disabled, busy, placeholder, photoBusy, onSend, onStop, onPhoto }, handle) {
  const [text, setText] = useState("");
  const [listening, setListening] = useState(false);
  const [canListen, setCanListen] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const recognition = useRef<Recognition | null>(null);
  const before = useRef("");

  useImperativeHandle(handle, () => ({
    focus: () => box.current?.focus(),
    setText: (t: string) => { setText(t); setTimeout(() => box.current?.focus(), 0); },
  }));

  useEffect(() => {
    const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
    setCanListen(!!(w.SpeechRecognition || w.webkitSpeechRecognition));
    return () => recognition.current?.stop();
  }, []);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [text]);

  function send() {
    const q = text.trim();
    if (q.length < 2 || busy || disabled) return;
    recognition.current?.stop();
    onSend(q);
    setText("");
  }

  function listen() {
    if (listening) return recognition.current?.stop();
    const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) return;
    const r = new Ctor();
    r.lang = navigator.language || "en-US";
    r.interimResults = true;
    r.continuous = false;
    before.current = text ? `${text.trimEnd()} ` : "";
    r.onresult = (e) => {
      const heard = Array.from(e.results).map((res) => res[0].transcript).join("");
      setText(before.current + heard);
    };
    r.onend = () => setListening(false);
    r.onerror = () => setListening(false);
    recognition.current = r;
    r.start();
    setListening(true);
  }

  return (
    <div className="composer">
      <textarea ref={box} rows={1} value={text} disabled={disabled} maxLength={1000} placeholder={placeholder}
        aria-label="Message GearGenie" enterKeyHint="send"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }} />
      <div className="tools">
        <label className="button icon-btn file-btn" title="Scan a nameplate or error screen" aria-disabled={photoBusy}>
          {photoBusy ? <span className="spinner" /> : <Icon name="camera" />}
          <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" disabled={photoBusy}
            aria-label="Scan a nameplate or error screen"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onPhoto(f); }} />
        </label>
        {canListen && (
          <button type="button" className={`icon-btn${listening ? " mic-on" : ""}`} onClick={listen} disabled={disabled}
            aria-pressed={listening} aria-label={listening ? "Stop voice typing" : "Voice typing"} title="Voice typing">
            <Icon name="mic" />
          </button>
        )}
        <span className="spacer" />
        {busy
          ? <button type="button" className="send" onClick={onStop} aria-label="Stop"><Icon name="stop" size={16} /></button>
          : <button type="button" className="send" onClick={send} disabled={disabled || text.trim().length < 2} aria-label="Send"><Icon name="arrowUp" /></button>}
      </div>
    </div>
  );
});

export default Composer;
