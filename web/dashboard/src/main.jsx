import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

const API = "http://localhost:8000";
let token = sessionStorage.getItem("token");

async function call(path, method = "GET", body) {
  const res = await fetch(API + path, { method, body: body && JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) } });
  if (!res.ok) throw new Error((await res.json()).detail?.toString() || res.status);
  return res.json();
}
const values = (e) => { e.preventDefault(); return Object.fromEntries(new FormData(e.target)); };

function Login({ onDone }) {
  const submit = async (e) => {
    try {
      const r = await call("/api/login", "POST", values(e));
      token = r.token;
      sessionStorage.setItem("token", token);
      sessionStorage.setItem("role", r.role);
      onDone(r.role);
    } catch (err) { alert(err.message); }
  };
  return <form onSubmit={submit}><h2>Staff login</h2>
    <input name="email" placeholder="email" /><input name="password" type="password" placeholder="password" />
    <button>Log in</button></form>;
}

function Admin() {
  const [inboxes, setInboxes] = useState([]);
  const load = () => call("/api/inboxes").then(setInboxes);
  useEffect(() => { load(); }, []);
  const addInbox = async (e) => {
    const f = values(e);
    await call("/api/inboxes", "POST", { name: f.name, allowed_origins: f.origins.split(",").map((s) => s.trim()) });
    load();
  };
  const addAgent = async (e) => {
    const f = values(e);
    try {
      await call("/api/agents", "POST", { email: f.email, password: f.password, inbox_ids: [f.inbox] });
      alert("Agent created");
    } catch (err) { alert(err.message); }
  };
  return <details open><summary>Admin setup</summary>
    <form onSubmit={addInbox}><input name="name" placeholder="Inbox name" required />
      <input name="origins" defaultValue="http://localhost:8080" required /><button>Create inbox</button></form>
    <form onSubmit={addAgent}><input name="email" placeholder="Agent email" required />
      <input name="password" type="password" placeholder="Password (8+)" required />
      <select name="inbox">{inboxes.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
      <button>Add agent</button></form>
    {inboxes.map((i) => <pre key={i.id}>{i.name}: {`<script src="http://localhost:8080/widget.js" data-widget-key="${i.widget_key}" data-api-url="${API}" async></script>`}</pre>)}
  </details>;
}

function Chat({ id }) {
  const [msgs, setMsgs] = useState({});
  const [state, setState] = useState("Connecting...");
  const ws = useRef(), outbox = useRef(new Map());
  useEffect(() => {
    let closed = false, timer;
    const connect = () => {
      const sock = (ws.current = new WebSocket(API.replace("http", "ws") + "/ws/staff"));
      sock.onopen = () => {
        sock.send(JSON.stringify({ token }));
        sock.send(JSON.stringify({ type: "join", conversation_id: id, after_seq: 0 }));
        for (const frame of outbox.current.values()) sock.send(frame);
        setState("");
      };
      sock.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === "message" && m.conversation_id === id) setMsgs((old) => ({ ...old, [m.seq]: m }));
        if (m.type === "ack") outbox.current.delete(m.client_msg_id);
        if (m.type === "error") setState(m.detail);
      };
      sock.onclose = () => { if (!closed) { setState("Reconnecting..."); timer = setTimeout(connect, 1500); } };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws.current.close(); };
  }, [id]);
  const send = (e) => {
    const { body } = values(e);
    if (!body.trim()) return;
    const cid = Date.now().toString(36) + Math.random().toString(36).slice(2);
    const frame = JSON.stringify({ type: "send", conversation_id: id, client_msg_id: cid, body });
    outbox.current.set(cid, frame);
    if (ws.current.readyState === 1) ws.current.send(frame);
    e.target.reset();
  };
  return <section>{Object.values(msgs).sort((a, b) => a.seq - b.seq).map((m) =>
      <p key={m.seq}><b>{m.sender}:</b> {m.body}</p>)}
    <small>{state}</small><form onSubmit={send}><input name="body" maxLength={4000} placeholder="Reply" /><button>Send</button></form></section>;
}

function App() {
  const [role, setRole] = useState(token && sessionStorage.getItem("role"));
  const [convs, setConvs] = useState([]);
  const [open, setOpen] = useState(null);
  useEffect(() => {
    if (!role) return;
    const load = () => call("/api/conversations").then(setConvs).catch(() => {});
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [role]);
  if (!role) return <Login onDone={setRole} />;
  return <>
    <button onClick={() => { sessionStorage.clear(); location.reload(); }}>Log out</button>
    {role === "agent" && <select defaultValue="" onChange={(e) => call("/api/me/status", "PUT", { status: e.target.value })}>
      <option value="" disabled>Set status</option><option>online</option><option>busy</option><option>offline</option></select>}
    {role === "admin" && <Admin />}
    <main><aside><h3>Conversations</h3>{convs.map((c) =>
      <button key={c.id} onClick={() => setOpen(c.id)}>
        {c.inbox} · {c.id.slice(0, 6)} · {c.mine ? "mine" : c.assignee_id ? "assigned" : "unassigned"}</button>)}</aside>
      {open && <Chat key={open} id={open} />}</main>
  </>;
}
createRoot(document.getElementById("root")).render(<App />);
