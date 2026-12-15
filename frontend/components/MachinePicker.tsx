"use client";
import { useEffect, useRef, useState } from "react";
import Icon from "@/components/Icons";
import { Machine } from "@/lib/api";

export const targetName = (target: string, machines: Machine[]) => {
  if (target.startsWith("m:")) {
    const m = machines.find((x) => x.id === Number(target.slice(2)));
    return m ? { main: m.model, sub: m.brand } : { main: "Removed machine", sub: "" };
  }
  return target ? { main: target.slice(2), sub: "all manuals" } : { main: "Choose a machine", sub: "" };
};

/** The machine (or whole brand) a chat searches, chosen like a model in other chat apps. */
export default function MachinePicker({ machines, target, onChange }: {
  machines: Machine[]; target: string; onChange: (t: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);

  const name = targetName(target, machines);
  const brands = [...new Set(machines.map((m) => m.brand))];
  const pick = (t: string) => { setOpen(false); onChange(t); };

  return (
    <div className="picker" ref={ref}>
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="menu">
        {name.main}{name.sub && <span className="sub">{name.sub}</span>}<Icon name="chevronDown" size={16} />
      </button>
      {open && (
        <div className="menu" role="menu">
          {brands.map((b) => {
            const list = machines.filter((m) => m.brand === b);
            const ready = list.some((m) => m.manuals);
            return (
              <div key={b}>
                <p className="label">{b}</p>
                {list.map((m) => (
                  <button key={m.id} role="menuitem" disabled={!m.manuals} onClick={() => pick(`m:${m.id}`)}>
                    {m.model}<small>{m.manuals ? `${m.category}, ${m.manuals} manual${m.manuals > 1 ? "s" : ""}` : "No manual yet"}</small>
                    {target === `m:${m.id}` && <Icon name="check" />}
                  </button>
                ))}
                {ready && list.length > 1 && (
                  <button role="menuitem" onClick={() => pick(`b:${b}`)}>
                    All {b} manuals<small>When you are not sure of the model</small>
                    {target === `b:${b}` && <Icon name="check" />}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
