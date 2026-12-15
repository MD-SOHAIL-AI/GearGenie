"use client";
import { useEffect, useState } from "react";

/** A delete button that asks for a second tap instead of opening a browser dialog. */
export default function Confirm({ label, onConfirm }: { label: string; onConfirm: () => void }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(timer);
  }, [armed]);

  function click() {
    if (!armed) return setArmed(true);
    setArmed(false);
    onConfirm();
  }

  return (
    <button type="button" className={`small ${armed ? "danger" : ""}`} onClick={click}>
      {armed ? `Tap again to ${label.toLowerCase()}` : label}
    </button>
  );
}
