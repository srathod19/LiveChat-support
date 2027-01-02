import { useEffect, useRef, useState } from "react";
import { API, token, call, values, Avatar } from "./main.jsx";

const NOTE = "Internal note from ";

export default function Chat({ conv, me, onBack, onChange, onMoved }) {
  const id = conv.id;
  const [msgs, setMsgs] = useState({});
  const [events, setEvents] = useState([]);
  const [targets, setTargets] = useState([]);
  const [state, setState] = useState("Connecting...");
  const [typing, setTyping] = useState(false);
  const [moving, setMoving] = useState(false);
  const typedAt = useRef(0), typingTimer = useRef();
  const ws = useRef(), outbox = useRef(new Map()), end = useRef();
  const loadEvents = () => call(`/api/conversations/${id}/events`).then(setEvents).catch(() => {});
  const loadTargets = () => call(`/api/conversations/${id}/targets`).then(setTargets).catch(() => {});

  useEffect(() => {
    let closed = false, timer;
    const connect = () => {
      const sock = (ws.current = new WebSocket(API.replace("http", "ws") + "/ws/staff"));
      sock.onopen = () => {
        sock.send(JSON.stringify({ token }));
        sock.send(JSON.stringify({ type: "join", conversation_id: id, after_seq: 0 }));
        for (const frame of outbox.current.values()) sock.send(frame);
        setState("");
        loadEvents();
      };
      sock.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === "ack") outbox.current.delete(m.client_msg_id);
        if (m.type === "error") setState(m.detail);
        if (m.conversation_id !== id) return;
        if (m.type === "changed") loadEvents();
        if (m.type === "typing" && m.sender === "visitor") {
          setTyping(true);
          clearTimeout(typingTimer.current);
          typingTimer.current = setTimeout(() => setTyping(false), 3000);
        }
        if (m.type === "message") {
          setMsgs((old) => ({ ...old, [m.seq]: m }));
          if (m.sender === "visitor") {
            setTyping(false);
            sock.send(JSON.stringify({ type: "read", conversation_id: id, seq: m.seq }));
          }
        }
      };
      sock.onclose = () => { if (!closed) { setState("Reconnecting..."); timer = setTimeout(connect, 1500); } };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws.current.close(); };
  }, [id]);

  useEffect(() => { // keep agent statuses fresh while the transfer panel is open
    if (!moving) return;
    loadTargets();
    const timer = setInterval(loadTargets, 3000);
    return () => clearInterval(timer);
  }, [moving]);

  const timeline = [...Object.values(msgs), ...events].sort((a, b) => new Date(a.at) - new Date(b.at) || a.seq - b.seq);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [timeline.length]);

  const notes = events.filter((e) => e.body.startsWith(NOTE));
  const others = targets.filter((t) => t.email !== conv.assignee);
  const name = conv.answers[0]?.value || "Visitor " + id.slice(0, 6);

  const send = (e) => {
    const { body } = values(e);
    if (!body.trim()) return;
    const cid = Date.now().toString(36) + Math.random().toString(36).slice(2);
    const frame = JSON.stringify({ type: "send", conversation_id: id, client_msg_id: cid, body });
    outbox.current.set(cid, frame);
    if (ws.current.readyState === 1) ws.current.send(frame);
    e.target.reset();
  };
  const onType = () => {
    if (ws.current.readyState === 1 && Date.now() - typedAt.current > 2000) {
      typedAt.current = Date.now();
      ws.current.send(JSON.stringify({ type: "typing", conversation_id: id }));
    }
  };
  const act = async (path, body) => {
    try { const result = await call(`/api/conversations/${id}/${path}`, "POST", body); setState(""); loadEvents(); onChange(); return result; }
    catch (err) { setState(err.message); }
  };
  const transfer = async (e) => {
    const result = await act("transfer", values(e));
    if (!result) return;
    setMoving(false);
    if (result.assignee !== me.email) onMoved(result.assignee);
  };

  return <>
    <section className="chat">
      <div className="toolbar">
        <button className="back" onClick={onBack}>Back</button>
        <div className="who"><Avatar name={name} /><div><strong>{name}</strong><small>{conv.inbox} · {conv.assignee || "unassigned"}</small></div></div>
        <select aria-label="Status" value={conv.status} onChange={(e) => act("status", { status: e.target.value })}>
          <option value="open">Open</option><option value="pending">Pending</option><option value="resolved">Resolved</option></select>
        <button aria-expanded={moving} onClick={() => setMoving(!moving)}>{conv.assignee ? "Transfer" : "Assign"}</button>
        {moving && <form className="card popover" onSubmit={transfer}>
          <label>To<select name="user_id" required>{others.map((t) =>
            <option key={t.id} value={t.id}>{t.role === "admin" ? "◆ admin" : t.status === "online" ? "🟢 online" : t.status === "busy" ? "🟡 busy" : "⚪ offline"} · {t.email}</option>)}</select></label>
          <label>Internal note (staff only)<textarea name="note" rows={3} maxLength={1000} placeholder="What should they know?" /></label>
          <small>Only staff with access to {conv.inbox} are listed. Give access under Setup.</small>
          <button className="primary" disabled={!others.length}>Confirm</button></form>}
      </div>
      {notes.length > 0 && <p className="note banner">📝 {notes[notes.length - 1].body}</p>}
      {conv.assignee && conv.assignee !== me.email && <p className="assigned">Assigned to {conv.assignee}. You can still reply.</p>}
      <div className="log">
        {timeline.map((x) => x.seq
          ? <p key={"m" + x.seq} className={"bubble " + x.sender}>{x.body}</p>
          : <p key={x.id} className={x.body.startsWith(NOTE) ? "note" : "event"}>{x.body}</p>)}
        {typing && <p className="bubble visitor dots" aria-label="Visitor is typing"><i /><i /><i /></p>}
        <div ref={end} />
      </div>
      <p role="status" className="error">{state}</p>
      <form className="reply" onSubmit={send}><input name="body" aria-label="Reply" maxLength={4000} placeholder="Write a reply" autoComplete="off" onChange={onType} /><button className="primary">Send</button></form>
    </section>
    <details className="info" open={window.innerWidth > 1000}><summary>Visitor details</summary><dl>
      {conv.answers.map((a) => <div key={a.id}><dt>{a.label}</dt><dd>{a.value}</dd></div>)}
      <dt>Page</dt><dd>{conv.visitor.page || "Unknown"}</dd><dt>Browser</dt><dd>{conv.visitor.browser}</dd></dl>
      {notes.map((n) => <p key={n.id} className="note">{n.body}</p>)}</details>
  </>;
}
