"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import Icon, { IconName } from "@/components/Icons";
import { api, atLeast, Conversation, Role, User } from "@/lib/api";

type Theme = "system" | "light" | "dark";
type AppState = {
  user: User;
  chats: Conversation[];
  refreshChats: () => void;
  currentChat: number | null;
  setCurrentChat: (id: number | null) => void;
  menuButton: React.ReactNode; // opens the sidebar on phones, or when it is collapsed
};
const AppContext = createContext<AppState | null>(null);
export const useApp = () => useContext(AppContext)!;
export const useUser = () => useApp().user;

const NAV: { href: string; label: string; role: Role; icon: IconName }[] = [
  { href: "/cases", label: "Fault cases", role: "technician", icon: "warning" },
  { href: "/assets", label: "Machines", role: "technician", icon: "machine" },
  { href: "/logs", label: "Fix log", role: "technician", icon: "log" },
  { href: "/eval", label: "Quality", role: "supervisor", icon: "quality" },
  { href: "/manuals", label: "Manuals", role: "admin", icon: "manual" },
  { href: "/users", label: "Users", role: "admin", icon: "users" },
];

const DEMO = [
  { username: "technician", password: "tech12345", can: "Ask and log fixes" },
  { username: "supervisor", password: "super12345", can: "Also reviews fixes" },
  { username: "admin", password: "admin12345", can: "Manages everything" },
];

function applyTheme(theme: Theme) {
  const dark = theme === "dark" || (theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

function Login({ onDone }: { onDone: (u: User) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(false);
  useEffect(() => {
    api<{ demo_accounts: boolean }>("/health").then((h) => setDemo(h.demo_accounts)).catch(() => {});
  }, []);

  async function signIn(username: string, password: string) {
    setBusy(true);
    setError("");
    try {
      onDone(await api<User>("/auth/login", { body: { username, password } }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <div className="card">
        <header>
          <img src="/icon.svg" alt="" />
          <h1>Welcome to GearGenie</h1>
          <p className="muted">Fault-finding help from your machine manuals, with page references.</p>
        </header>
        <form className="stack" onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          signIn(String(form.get("username") ?? ""), String(form.get("password") ?? ""));
        }}>
          <label>Username<input id="username" name="username" autoComplete="username" autoCapitalize="none" required /></label>
          <label>Password<input id="password" name="password" type="password" autoComplete="current-password" required /></label>
          {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
          <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
        {demo && (
          <div className="demo">
            <p>Or try a demo account</p>
            {DEMO.map((d) => (
              <button key={d.username} type="button" disabled={busy} onClick={() => signIn(d.username, d.password)}>
                {d.username[0].toUpperCase() + d.username.slice(1)}<span>{d.can}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </main>
  );
}

function groupByDate(chats: Conversation[]) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const day = 86_400_000;
  const groups: [string, Conversation[]][] = [
    ["Today", []], ["Yesterday", []], ["Previous 7 days", []], ["Previous 30 days", []], ["Older", []],
  ];
  for (const c of chats) {
    const t = new Date(c.updated_at).getTime();
    const i = t >= start.getTime() ? 0 : t >= start.getTime() - day ? 1 : t >= start.getTime() - 7 * day ? 2
      : t >= start.getTime() - 30 * day ? 3 : 4;
    groups[i][1].push(c);
  }
  return groups.filter(([, list]) => list.length);
}

/** Closes a popup when the user clicks elsewhere or presses Escape. */
function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) close(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open, close]);
  return ref;
}

function ChatItem({ chat, current, onChanged }: { chat: Conversation; current: boolean; onChanged: (deleted: boolean) => void }) {
  const [menu, setMenu] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [armed, setArmed] = useState(false);
  const close = useCallback(() => { setMenu(false); setArmed(false); }, []);
  const ref = useDismiss(menu, close);

  async function rename(title: string) {
    setRenaming(false);
    if (title.trim() && title.trim() !== chat.title) {
      await api(`/conversations/${chat.id}`, { method: "PATCH", body: { title: title.trim() } }).catch(() => {});
      onChanged(false);
    }
  }

  if (renaming) {
    return (
      <div className="chat-link open">
        <input defaultValue={chat.title} autoFocus aria-label="Chat name" maxLength={200}
          onBlur={(e) => rename(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") rename(e.currentTarget.value);
            if (e.key === "Escape") setRenaming(false);
          }} />
      </div>
    );
  }
  return (
    <div className={`chat-link${current ? " current" : ""}${menu ? " open" : ""}`} ref={ref}>
      <Link href={`/?c=${chat.id}`} title={chat.title} aria-current={current ? "page" : undefined}>{chat.title}</Link>
      <button className="icon-btn" aria-label={`Options for ${chat.title}`} aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
        <Icon name="more" />
      </button>
      {menu && (
        <div className="menu" style={{ top: "100%", right: 0 }}>
          <button onClick={() => { close(); setRenaming(true); }}><Icon name="pencil" />Rename</button>
          <button className="warn" onClick={async () => {
            if (!armed) return setArmed(true);
            close();
            await api(`/conversations/${chat.id}`, { method: "DELETE" }).catch(() => {});
            onChanged(true);
          }}><Icon name="trash" />{armed ? "Click again to delete" : "Delete"}</button>
        </div>
      )}
    </div>
  );
}

function Account({ user, onSignOut, onClearAll }: { user: User; onSignOut: () => void; onClearAll: () => void }) {
  const [open, setOpen] = useState(false);
  const [armed, setArmed] = useState(false);
  const [theme, setTheme] = useState<Theme>("system");
  const close = useCallback(() => { setOpen(false); setArmed(false); }, []);
  const ref = useDismiss(open, close);
  useEffect(() => { setTheme((localStorage.getItem("gg-theme") as Theme) || "system"); }, []);

  function choose(t: Theme) {
    setTheme(t);
    try { localStorage.setItem("gg-theme", t); } catch {}
    applyTheme(t);
  }

  return (
    <div className="account" ref={ref}>
      {open && (
        <div className="menu" style={{ bottom: "calc(100% - 2px)", left: 8, right: 8 }}>
          <p className="label">Theme</p>
          <div className="segmented" role="group" aria-label="Theme">
            {([["system", "monitor", "Auto"], ["light", "sun", "Light"], ["dark", "moon", "Dark"]] as const).map(([t, icon, name]) => (
              <button key={t} aria-pressed={theme === t} onClick={() => choose(t)}><Icon name={icon} size={15} />{name}</button>
            ))}
          </div>
          <hr />
          <button className="warn" onClick={() => {
            if (!armed) return setArmed(true);
            close();
            onClearAll();
          }}><Icon name="trash" />{armed ? "Click again to delete all chats" : "Delete all chats"}</button>
          <button onClick={onSignOut}><Icon name="out" />Sign out</button>
        </div>
      )}
      <button className="side-item" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="avatar" aria-hidden>{(user.name || user.username)[0].toUpperCase()}</span>
        <span className="who"><span>{user.name}</span><span>{user.role[0].toUpperCase() + user.role.slice(1)}</span></span>
      </button>
    </div>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [chats, setChats] = useState<Conversation[]>([]);
  const [query, setQuery] = useState("");
  const [currentChat, setCurrentChat] = useState<number | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [openCases, setOpenCases] = useState({ active: 0, stopped: 0 });
  const path = usePathname().replace(/\/$/, "") || "/";
  const router = useRouter();

  useEffect(() => {
    api<User>("/auth/me").then(setUser).catch(() => setUser(null));
    const out = () => setUser(null);
    window.addEventListener("gg-signed-out", out);
    setCollapsed(localStorage.getItem("gg-sidebar") === "closed");
    const media = matchMedia("(prefers-color-scheme: dark)");
    const follow = () => (localStorage.getItem("gg-theme") || "system") === "system" && applyTheme("system");
    media.addEventListener("change", follow);
    return () => { window.removeEventListener("gg-signed-out", out); media.removeEventListener("change", follow); };
  }, []);

  const refreshChats = useCallback(() => {
    api<Conversation[]>(`/conversations${query.trim() ? `?q=${encodeURIComponent(query.trim())}` : ""}`)
      .then(setChats).catch(() => {});
  }, [query]);
  useEffect(() => {
    if (!user) return;
    const timer = setTimeout(refreshChats, query ? 250 : 0);
    return () => clearTimeout(timer);
  }, [user, refreshChats, query]);

  useEffect(() => setDrawer(false), [path, currentChat]);
  useEffect(() => {
    if (!user) return;
    const load = () => api<{ active: number; stopped: number }>("/cases/summary").then(setOpenCases).catch(() => {});
    load();
    const timer = setInterval(load, 60_000);
    window.addEventListener("gg-cases-changed", load);
    return () => { clearInterval(timer); window.removeEventListener("gg-cases-changed", load); };
  }, [user, path]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        router.push("/");
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [router]);

  if (user === undefined) return <p className="loading"><span className="spinner" />Loading…</p>;
  if (user === null) return <Login onDone={setUser} />;

  const page = NAV.find((n) => n.href === path);
  const allowed = !page || atLeast(user, page.role);

  function toggleSidebar() {
    if (matchMedia("(max-width: 800px)").matches) return setDrawer(true);
    setCollapsed((c) => {
      try { localStorage.setItem("gg-sidebar", c ? "open" : "closed"); } catch {}
      return !c;
    });
  }

  const menuButton = (
    <button className={`icon-btn${collapsed ? "" : " mobile-only"}`} onClick={toggleSidebar} aria-label="Open sidebar">
      <Icon name="sidebar" />
    </button>
  );

  return (
    <AppContext.Provider value={{ user, chats, refreshChats, currentChat, setCurrentChat, menuButton }}>
      <div className={`app${collapsed ? " collapsed" : ""}${drawer ? " drawer" : ""}`}>
        <div className="backdrop" onClick={() => setDrawer(false)} />
        <aside className="sidebar" aria-label="Chats and pages">
          <div className="side-top">
            <Link href="/" className="logo"><img src="/icon.svg" alt="" />GearGenie</Link>
            <button className="icon-btn desktop-only" onClick={toggleSidebar} aria-label="Close sidebar"><Icon name="sidebar" /></button>
            <button className="icon-btn mobile-only" onClick={() => setDrawer(false)} aria-label="Close sidebar"><Icon name="x" /></button>
          </div>
          <div className="side-actions">
            <Link href="/" className="side-item" title="New chat (Ctrl+Shift+O)"><Icon name="compose" />New chat</Link>
          </div>
          <div className="side-search">
            <Icon name="search" size={16} />
            <input type="search" placeholder="Search chats" aria-label="Search chats" value={query}
              onChange={(e) => setQuery(e.target.value)} />
          </div>
          <nav className="history" aria-label="Chat history">
            {chats.length === 0 && <p className="none">{query ? "No chats match." : "Your chats will appear here."}</p>}
            {groupByDate(chats).map(([label, list]) => (
              <div key={label}>
                <h3>{label}</h3>
                {list.map((c) => (
                  <ChatItem key={c.id} chat={c} current={c.id === currentChat && path === "/"} onChanged={(deleted) => {
                    refreshChats();
                    if (deleted && c.id === currentChat) router.push("/");
                  }} />
                ))}
              </div>
            ))}
          </nav>
          <nav className="side-nav" aria-label="Pages">
            {NAV.filter((n) => atLeast(user, n.role)).map((n) => (
              <Link key={n.href} href={n.href} className="side-item" aria-current={path === n.href ? "page" : undefined}>
                <Icon name={n.icon} />{n.label}
                {n.href === "/cases" && openCases.active > 0 && (
                  <span className={`count${openCases.stopped ? " alert" : ""}`}
                    title={`${openCases.active} active, ${openCases.stopped} machines stopped`}>{openCases.active}</span>
                )}
              </Link>
            ))}
          </nav>
          <Account user={user}
            onSignOut={() => api("/auth/logout", { method: "POST" }).finally(() => { setUser(null); setChats([]); })}
            onClearAll={async () => {
              await api("/conversations", { method: "DELETE" }).catch(() => {});
              refreshChats();
              router.push("/");
            }} />
        </aside>
        <div className="main">
          {allowed ? children : (
            <>
              <div className="topbar">{menuButton}</div>
              <div className="page"><div className="panel empty"><strong>This page is not part of your role</strong>Ask an admin if you need access.</div></div>
            </>
          )}
        </div>
      </div>
    </AppContext.Provider>
  );
}
