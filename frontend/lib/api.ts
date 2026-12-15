export type Role = "technician" | "supervisor" | "admin";
export type User = { id: number; username: string; name: string; role: Role };
export type Machine = { id: number; brand: string; model: string; category: string; aliases: string; manuals: number };
export type Manual = {
  id: number; machine_id: number; machine: string; title: string; pages: number;
  status: string; error: string; progress: string;
};
export type Source = {
  n: number; manual_id: number; manual: string; page: number; section: string;
  kind: string; text: string; has_figure: boolean;
};
export type Log = {
  id: number; machine_id?: number; machine?: string; fault_code: string; symptom: string; action: string;
  technician: string; date: string; synthetic: boolean; approved?: boolean; status?: string;
};
export type Answer = {
  coverage?: "direct" | "related" | "none";
  question: string; mode: "answer" | "search_only" | "chat"; found: boolean; summary: string; notice: string;
  safety_warnings: string[]; steps: { text: string; sources: number[] }[];
  past_fixes: { text: string; log_ids: number[] }[]; sources: Source[]; logs: Log[];
  general_advice?: string[]; follow_up?: string;
};
export type Message = {
  id: number; role: "user" | "assistant"; text: string; answer: Answer | null; feedback: number; created_at: string;
};
export type Conversation = {
  id: number; title: string; target: string; target_label: string; case_id: number | null;
  created_at: string; updated_at: string;
};
export type ConversationDetail = Conversation & { messages: Message[] };
export type StreamEvent =
  | { type: "user"; message: Message; title: string }
  | { type: "status"; stage: "search" | "write"; text: string }
  | { type: "sources"; sources: Pick<Source, "n" | "manual_id" | "manual" | "page" | "section">[] }
  | { type: "message"; message: Message }
  | { type: "error"; text: string };
export type Reading = {
  brand: string; model: string; error_code: string; visible_text: string; confidence: string;
  matches: { machine_id: number; brand: string; model: string; model_matched: boolean }[];
};

const ORDER: Role[] = ["technician", "supervisor", "admin"];
export const atLeast = (user: User, role: Role) => ORDER.indexOf(user.role) >= ORDER.indexOf(role);

export async function api<T>(path: string, options: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = { "X-Requested-With": "geargenie" };
  let body: BodyInit | undefined = options.form;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method: options.method ?? (body ? "POST" : "GET"), headers, body });
  } catch {
    throw new Error("Cannot reach the server. Check your connection and that GearGenie is running.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("gg-signed-out"));
    const detail = data?.detail;
    const message = typeof detail === "string" ? detail
      : Array.isArray(detail) ? detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join(", ")
      : `Request failed (${response.status}).`;
    throw new Error(message);
  }
  return data as T;
}

/** POST that answers with JSON lines; each line is handed to onEvent as it arrives. */
export async function stream(path: string, body: unknown, onEvent: (e: StreamEvent) => void, signal?: AbortSignal) {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: "POST", signal, body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-Requested-With": "geargenie" },
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new Error("Cannot reach the server. Check your connection and that GearGenie is running.");
  }
  if (!response.ok || !response.body) {
    const data = await response.json().catch(() => null);
    if (response.status === 401) window.dispatchEvent(new Event("gg-signed-out"));
    const message = typeof data?.detail === "string" ? data.detail : `Request failed (${response.status}).`;
    throw Object.assign(new Error(message), { status: response.status });
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line));
    if (done) break;
  }
}

export type AssetState = "ok" | "fault" | "down" | "retired";
export type Asset = {
  id: number; name: string; tag: string; serial: string; location: string; installed_on: string; notes: string;
  retired: boolean; machine_id: number; machine: string; has_manual: boolean; open_cases: number;
  state: AssetState; last_fault: string | null;
};
export type CaseStatus = "open" | "in_progress" | "resolved" | "verified";
export type Priority = "low" | "normal" | "high" | "critical";
export type CaseEvent = {
  id: number; kind: "opened" | "status" | "note" | "reading" | "assigned" | "chat";
  text: string; label: string; value: string; unit: string; user: string; created_at: string;
};
export type FaultCase = {
  id: number; title: string; fault_code: string; symptom: string; status: CaseStatus; priority: Priority;
  machine_stopped: boolean; opened_by: string; assigned_to: string; assigned_to_id: number | null;
  root_cause: string; action_taken: string; downtime_minutes: number | null; log_entry_id: number | null;
  created_at: string; resolved_at: string | null; updated_at: string;
  asset: { id: number; name: string; tag: string; location: string; machine_id: number; machine: string } | null;
};
export type CaseDetail = FaultCase & {
  events: CaseEvent[]; conversation_id: number | null;
  repeats: { days: number; same_code: number; any: number;
    recent: { id: number; title: string; fault_code: string; status: CaseStatus; created_at: string; root_cause: string; action_taken: string }[] };
};
export type AssetDetail = Asset & {
  stats: { cases_90d: number; downtime_90d: number; top_codes: [string, number][] };
  cases: FaultCase[];
  timeline: (CaseEvent & { case_id: number; case_title: string })[];
};
export type Person = { id: number; name: string; role: Role };

export const STATUS_LABEL: Record<CaseStatus, string> = {
  open: "Open", in_progress: "In progress", resolved: "Resolved", verified: "Verified",
};
export const PRIORITY_LABEL: Record<Priority, string> = { low: "Low", normal: "Normal", high: "High", critical: "Critical" };

/** "5 min ago", "3 h ago", "2 days ago", then the date. */
export function ago(iso: string | null): string {
  if (!iso) return "";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
  if (minutes < 60 * 24 * 14) return `${Math.round(minutes / 1440)} days ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function duration(minutes: number | null): string {
  if (minutes === null) return "–";
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  return h < 48 ? `${h} h ${minutes % 60} min` : `${Math.round(h / 24)} days`;
}
