import { useEffect, useState } from "react";
import { call, values } from "./main.jsx";

function Access({ agent, inboxes, onChange }) {
  const toggle = (id) => onChange({ inbox_ids: agent.inbox_ids.includes(id)
    ? agent.inbox_ids.filter((x) => x !== id) : [...agent.inbox_ids, id] });
  return <div className="row">
    <label className="row"><input type="checkbox" checked={agent.all_inboxes} onChange={(e) => onChange({ all_inboxes: e.target.checked })} />All inboxes</label>
    {!agent.all_inboxes && inboxes.map((i) => <label className="row" key={i.id}>
      <input type="checkbox" checked={agent.inbox_ids.includes(i.id)} onChange={() => toggle(i.id)} />{i.name}</label>)}
  </div>;
}

export default function Agents({ inboxes }) {
  const [agents, setAgents] = useState([]);
  const [note, setNote] = useState("");
  const load = () => call("/api/agents").then(setAgents);
  useEffect(() => { load(); }, []);
  const run = (promise) => promise.then(() => { setNote("Saved"); load(); }, (e) => setNote(e.message));
  const [access, setAccess] = useState({ all_inboxes: true, inbox_ids: [] });
  const add = (e) => {
    const f = values(e);
    run(call("/api/agents", "POST", { ...f, ...access }));
    e.target.reset();
  };
  const patch = (n, change) => setAgents(agents.map((a, i) => (i === n ? { ...a, ...change } : a)));
  return <>
    <h2>Agents</h2>
    <form onSubmit={add}><input name="email" type="email" placeholder="New agent email" required />
      <input name="password" type="password" placeholder="Password (8+)" minLength={8} required />
      <button className="primary">Add agent</button>
      <Access agent={access} inboxes={inboxes} onChange={(c) => setAccess({ ...access, ...c })} /></form>
    <p role="status">{note}</p>
    {agents.map((a, n) => <div className="card" key={a.id}>
      <strong>{a.email}</strong> <small>{a.status}</small>
      <Access agent={a} inboxes={inboxes} onChange={(c) => patch(n, c)} />
      <label className="row"><input type="checkbox" checked={a.active} onChange={(e) => patch(n, { active: e.target.checked })} />Active</label>
      <input type="password" placeholder="New password (optional)" value={a.password || ""} onChange={(e) => patch(n, { password: e.target.value })} />
      <button onClick={() => run(call(`/api/agents/${a.id}`, "PATCH", { ...a, password: a.password || null }))}>Save</button>
      <button onClick={(e) => {
        if (e.target.textContent === "Delete") { e.target.textContent = "Confirm delete"; return; }
        run(call(`/api/agents/${a.id}`, "DELETE"));
      }}>Delete</button>
    </div>)}
  </>;
}
