import { useEffect, useRef, useState } from "react";
import { API, token, call, values, Avatar } from "./main.jsx";

export default function Chat({ conv, onBack, onChange }) {
  const id = conv.id;
  const [msgs, setMsgs] = useState({});
  const [events, setEvents] = useState([]);
  const [targets, setTargets] = useState([]);
  const [state, setState] = useState("Connecting...");
  const [typing, setTyping] = useState(false);
  const typedAt = useRef(0), typingTimer = useRef();
  const ws = useRef(), outbox = useRef(new Map()), end = useRef();
  const loadEvents = () => call(`/api/conversations/${id}/events`).then(setEvents).catch(() => {});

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
        if (m.type === "message" && m.conversation_id === id) setMsgs((old) => ({ ...old, [m.seq]: m }));
        if (m.type === "changed") loadEvents();
        if (m.conversation_id === id && m.type === "typing" && m.sender === "visitor") {
          setTyping(true);
          clearTimeout(typingTimer.current);
          typingTimer.current = setTimeout(() => setTyping(false), 3000);
        }
        if (m.conversation_id === id && m.type === "message" && m.sender === "visitor") {
          setTyping(false);
          sock.send(JSON.stringify({ type: "read", conversation_id: id, seq: m.seq }));
        }
        if (m.type === "ack") outbox.current.delete(m.client_msg_id);
        if (m.type === "error") setState(m.detail);
      };
      sock.onclose = () => { if (!closed) { setState("Reconnecting..."); timer = setTimeout(connect, 1500); } };
    };
    connect();
    call(`/api/conversations/${id}/targets`).then(setTargets).catch(() => {});
    return () => { closed = true; clearTimeout(timer); ws.current.close(); };
  }, [id]);

  const timeline = [...Object.values(msgs), ...events].sort((a, b) => new Date(a.at) - new Date(b.at) || a.seq - b.seq);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [timeline.length]); // braces: must return nothing

  const send = (e) => {
    const { body } = values(e);
    if (!body.trim()) return;
    const cid = Date.now().toString(36) + Math.random().toString(36).slice(2);
    const frame = JSON.stringify({ type: "send", conversation_id: id, client_msg_id: cid, body });
    outbox.current.set(cid, frame);
    if (ws.current.readyState === 1) ws.current.send(frame);
    e.target.reset();
  };
  const act = async (path, body) => {
    try { await call(`/api/conversations/${id}/${path}`, "POST", body); setState(""); loadEvents(); onChange(); }
    catch (err) { setState(err.message); }
  };

  return <>
    <section className="chat">
      <div className="toolbar">
        <button className="back" onClick={onBack}>Back</button>
        <div className="who"><Avatar name={conv.answers[0]?.value || "Visitor"} />
          <div><strong>{conv.answers[0]?.value || "Visitor " + id.slice(0, 6)}</strong><small>{conv.inbox} · {conv.assignee || "unassigned"}</small></div></div>
        <select aria-label="Status" value={conv.status} onChange={(e) => act("status", { status: e.target.value })}>
          <option value="open">Open</option><option value="pending">Pending</option><option value="resolved">Resolved</option></select>
        <details><summary>Assign or transfer</summary>
          <form className="card" onSubmit={(e) => { act("transfer", values(e)); e.target.reset(); }}>
            <label>To<select name="user_id" required>{targets.map((t) => <option key={t.id} value={t.id}>{t.email} ({t.role === "admin" ? "admin" : t.status})</option>)}</select></label>
            <label>Internal note<input name="note" maxLength={1000} /></label>
            <button className="primary">Confirm</button></form>
        </details>
      </div>
      <div className="log">
        {timeline.map((x) => x.seq
          ? <p key={"m" + x.seq} className={"bubble " + x.sender}>{x.body}</p>
          : <p key={x.id} className="event">{x.body}</p>)}
        <div ref={end} />
      </div>
      <p role="status" className="error">{state}</p>
      {typing && <p className="typing">Visitor is typing...</p>}
      <form className="reply" onSubmit={send}><input name="body" aria-label="Reply" onChange={() => {
        if (ws.current.readyState === 1 && Date.now() - typedAt.current > 2000) {
          typedAt.current = Date.now();
          ws.current.send(JSON.stringify({ type: "typing", conversation_id: id }));
        } }} maxLength={4000} placeholder="Write a reply" autoComplete="off" /><button className="primary">Send</button></form>
    </section>
    <details className="info" open={window.innerWidth > 1000}><summary>Visitor details</summary><dl>
      {conv.answers.map((a) => <div key={a.id}><dt>{a.label}</dt><dd>{a.value}</dd></div>)}
      <dt>Page</dt><dd>{conv.visitor.page || "Unknown"}</dd><dt>Browser</dt><dd>{conv.visitor.browser}</dd></dl></details>
  </>;
}
