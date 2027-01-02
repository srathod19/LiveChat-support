import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Admin from "./Admin.jsx";
import Chat from "./Chat.jsx";
import "./style.css";

export const API = "http://localhost:8000";
export let token = sessionStorage.getItem("token");
export const values = (e) => { e.preventDefault(); return Object.fromEntries(new FormData(e.target)); };

export async function call(path, method = "GET", body) {
  const res = await fetch(API + path, { method, body: body && JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) } });
  if (!res.ok) {
    const { detail } = await res.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.status === 204 ? null : res.json();
}

export function Avatar({ name }) {
  const hue = [...name].reduce((n, ch) => n + ch.charCodeAt(0), 0) % 360;
  return <span aria-hidden="true" className="avatar" style={{ background: `hsl(${hue} 55% 38%)` }}>{name.slice(0, 2).toUpperCase()}</span>;
}

function Login({ onDone }) {
  const [error, setError] = useState("");
  const submit = async (e) => {
    try {
      const r = await call("/api/login", "POST", values(e));
      token = r.token;
      sessionStorage.setItem("token", token);
      sessionStorage.setItem("role", r.role);
      onDone(r.role);
    } catch (err) { setError(err.message); }
  };
  return <div className="login-page"><form className="card login" onSubmit={submit}><div className="logo">SD</div><h1>Support desk</h1><p className="sub">Sign in to answer your visitors</p>
    <label>Email<input name="email" type="email" autoComplete="username" required /></label>
    <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
    <p role="alert" className="error">{error}</p><button className="primary">Log in</button></form></div>;
}

function Inbox({ me }) {
  const [toast, setToast] = useState("");
  const openId = useRef(null);
  const notice = (text) => { setToast(text); setTimeout(() => setToast(""), 3500); };
  const [filter, setFilter] = useState({ view: me.role === "agent" ? "mine" : "all", status: "", inbox_id: "" });
  const [convs, setConvs] = useState([]);
  const [inboxes, setInboxes] = useState([]);
  const [open, setOpen] = useState(null);
  const reload = useRef(() => {});
  useEffect(() => { call("/api/inboxes").then(setInboxes).catch(() => {}); }, []);
  useEffect(() => {
    const query = new URLSearchParams(Object.entries(filter).filter(([, v]) => v));
    reload.current = () => call("/api/conversations?" + query).then(async (list) => {
      setConvs(list);
      const id = openId.current;
      if (id && !list.some((c) => c.id === id)) { // moved out of this view: keep its details current
        const fresh = (await call("/api/conversations")).find((c) => c.id === id);
        if (fresh && openId.current === id) setOpen(fresh);
      }
    }).catch(() => {});
    reload.current();
    const timer = setInterval(() => reload.current(), 5000);
    return () => clearInterval(timer);
  }, [filter]);
  useEffect(() => { // live pushes for my assignments and transfers; polling covers the rest
    let sock, timer, pending, closed = false;
    const connect = () => {
      sock = new WebSocket(API.replace("http", "ws") + "/ws/staff");
      sock.onopen = () => sock.send(JSON.stringify({ token }));
      sock.onmessage = () => { // at most one reload per second
        if (!pending) pending = setTimeout(() => { pending = null; reload.current(); }, 1000);
      };
      sock.onclose = () => { if (!closed) timer = setTimeout(connect, 2000); };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); sock.close(); };
  }, []);
  const pick = (key, label, options) => <select aria-label={label} value={filter[key]}
    onChange={(e) => setFilter({ ...filter, [key]: e.target.value })}>
    {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}</select>;
  const conv = convs.find((c) => c.id === open?.id) || open;
  openId.current = conv?.id;
  return <div className={"shell" + (conv ? " chatting" : "")}>
    <aside>
      <div className="filters">
        <div className="tabs" role="group" aria-label="View">{[["mine", "Mine"], ["unassigned", "Unassigned"], ["all", "All"]].map(([v, text]) =>
          <button key={v} aria-pressed={filter.view === v} onClick={() => setFilter({ ...filter, view: v })}>{text}</button>)}</div>
        {pick("status", "Filter by status", [["", "Any status"], ["open", "Open"], ["pending", "Pending"], ["resolved", "Resolved"]])}
        {pick("inbox_id", "Inbox", [["", "All inboxes"], ...inboxes.map((i) => [i.id, i.name])])}
      </div>
      {!convs.length && <p className="empty">No conversations match.</p>}
      <ul>{convs.map((c) => <li key={c.id}><button className={c.id === conv?.id ? "selected" : ""} onClick={() => setOpen(c)}>
        <Avatar name={c.answers[0]?.value || "Visitor"} /><strong>{c.answers[0]?.value || "Visitor " + c.id.slice(0, 6)}</strong>
        <span className={"badge " + c.status}>{c.status}</span>
        <small>{c.inbox} · {c.assignee || "unassigned"}{c.unread > 0 && <b className="unread">{c.unread} new</b>}</small></button></li>)}</ul>
    </aside>
    {conv ? <Chat key={conv.id} conv={conv} me={me} onBack={() => setOpen(null)}
        onMoved={(email) => { notice("Chat moved to " + email); if (filter.view === "mine") setOpen(null); reload.current(); }} onChange={() => reload.current()} />
      : <div className="placeholder"><div className="logo">SD</div><h2>No chat selected</h2><p>Pick a conversation from the list.</p></div>}
    {toast && <p className="toast" role="status">{toast}</p>}
  </div>;
}

function App() {
  const [role, setRole] = useState(token && sessionStorage.getItem("role"));
  const [tab, setTab] = useState("inbox");
  const [me, setMe] = useState(null);
  useEffect(() => {
    if (!role) return;
    call("/api/me").then((user) => { setMe(user); document.title = user.email + " · Support desk"; })
      .catch(() => { sessionStorage.clear(); location.reload(); });
  }, [role]);
  const setStatus = async (status) => { await call("/api/me/status", "PUT", { status }); setMe({ ...me, status }); };
  if (!role) return <Login onDone={setRole} />;
  if (!me) return <p className="empty">Loading...</p>;
  return <>
    <header><div className="brand"><span className="logo small">SD</span><b>Support desk</b></div>
      <nav>
        {role === "admin" && ["inbox", "setup"].map((t) =>
          <button key={t} className={tab === t ? "selected" : ""} onClick={() => setTab(t)}>{t === "inbox" ? "Inbox" : "Setup"}</button>)}
        {role === "agent" && <select aria-label="My status" className={"status " + me.status} value={me.status} onChange={(e) => setStatus(e.target.value)}>
          <option value="online">● Online</option><option value="busy">● Busy</option><option value="offline">● Offline</option></select>}
        <div className="me"><Avatar name={me.email} /><div><strong>{me.email.split("@")[0]}</strong><small>{me.role} · {me.email}</small></div></div>
        <button onClick={async () => {
          if (role === "agent") await setStatus("offline").catch(() => {});
          sessionStorage.clear(); location.reload(); }}>Log out</button>
      </nav>
    </header>
    {tab === "setup" ? <Admin /> : <Inbox me={me} />}
  </>;
}
createRoot(document.getElementById("root")).render(<App />);
