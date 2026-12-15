"use client";
import { useEffect, useState } from "react";
import Icon from "@/components/Icons";
import { Source } from "@/lib/api";

/** The cited manual page beside the chat, with page-by-page browsing. */
export default function SourcePanel({ source, onClose }: { source: Source; onClose: () => void }) {
  const [page, setPage] = useState(source.page);
  const [missing, setMissing] = useState(false);
  useEffect(() => { setPage(source.page); }, [source]);
  useEffect(() => { setMissing(false); }, [page]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      if (e.key === "ArrowLeft") setPage((p) => Math.max(1, p - 1));
      if (e.key === "ArrowRight") setPage((p) => p + 1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);

  const url = `/api/manuals/${source.manual_id}/pages/${page}`;
  return (
    <aside className="panel-side" aria-label={`${source.manual}, page ${page}`}>
      <header>
        <div className="title">
          <b>{source.manual}</b>
          <span>Page {page}{page === source.page && source.section ? `, ${source.section.split(" > ").pop()}` : ""}</span>
        </div>
        <button className="icon-btn" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} aria-label="Previous page"><Icon name="chevronLeft" /></button>
        <button className="icon-btn" onClick={() => setPage((p) => p + 1)} disabled={missing} aria-label="Next page"><Icon name="chevronRight" /></button>
        <a className="button icon-btn" href={url} target="_blank" rel="noreferrer" aria-label="Open full size"><Icon name="external" /></a>
        <button className="icon-btn" onClick={onClose} aria-label="Close page"><Icon name="x" /></button>
      </header>
      <div className="body">
        {missing
          ? <p className="empty">There is no page {page} in this manual.</p>
          : <img key={url} src={url} alt={`Page ${page} of ${source.manual}`} onError={() => setMissing(true)} />}
        {page === source.page && source.text && (
          <div className="passage">
            <p>The passage the answer used</p>
            <pre>{source.text}</pre>
          </div>
        )}
      </div>
    </aside>
  );
}
