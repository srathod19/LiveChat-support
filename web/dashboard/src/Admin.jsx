import { useEffect, useState } from "react";
import { API, call, values } from "./main.jsx";
import Agents from "./Agents.jsx";

const TYPES = ["text", "email", "phone", "dropdown", "textarea"];

function InboxEditor({ inbox, onSaved }) {
  const [d, setD] = useState(inbox);
  const [note, setNote] = useState("");
  const set = (k, v) => setD({ ...d, [k]: v });
  const setField = (n, patch) => set("form_fields", d.form_fields.map((f, i) => (i === n ? { ...f, ...patch } : f)));
  const move = (n, by) => {
    const list = [...d.form_fields];
    if (!list[n + by]) return;
    [list[n], list[n + by]] = [list[n + by], list[n]];
    set("form_fields", list);
  };
  const save = () => {
    const form_fields = d.form_fields.map((f) => ({ ...f, options: f.options.map((o) => o.trim()).filter(Boolean) }));
    call(`/api/inboxes/${d.id}`, "PUT", { ...d, form_fields })
      .then(() => { setNote("Saved"); onSaved(); }, () => setNote("Not saved: check labels and dropdown options"));
  };
  const text = (k, label) => <label>{label}<input value={d[k]} onChange={(e) => set(k, e.target.value)} /></label>;
  const check = (k, label) => <label className="row"><input type="checkbox" checked={d[k]} onChange={(e) => set(k, e.target.checked)} />{label}</label>;
  return <div className="card">
    {text("name", "Name")}{text("website_url", "Website URL")}{text("greeting", "Greeting")}
    <label>Allowed origins (comma separated)<input value={d.allowed_origins.join(",")} onChange={(e) => set("allowed_origins", e.target.value.split(","))} /></label>
    <label>Theme colour<input type="color" value={d.theme_color} onChange={(e) => set("theme_color", e.target.value)} /></label>
    {check("enabled", "Inbox enabled")}{check("auto_assign", "Auto-assignment")}{check("form_enabled", "Pre-chat form")}
    <h4>Form fields</h4>
    {d.form_fields.map((f, n) => <div className="row" key={f.id}>
      <input value={f.label} placeholder="Label" onChange={(e) => setField(n, { label: e.target.value })} />
      <select value={f.type} onChange={(e) => setField(n, { type: e.target.value })}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select>
      {f.type === "dropdown" && <input placeholder="Options, comma separated" value={f.options.join(",")} onChange={(e) => setField(n, { options: e.target.value.split(",") })} />}
      <label className="row"><input type="checkbox" checked={f.required} onChange={(e) => setField(n, { required: e.target.checked })} />Required</label>
      <button onClick={() => move(n, -1)}>↑</button><button onClick={() => move(n, 1)}>↓</button>
      <button onClick={() => set("form_fields", d.form_fields.filter((_, i) => i !== n))}>Remove</button>
    </div>)}
    <button onClick={() => set("form_fields", [...d.form_fields, { id: "f" + Date.now().toString(36), label: "", type: "text", required: false, options: [] }])}>Add field</button>
    <button className="primary" onClick={save}>Save inbox</button> <small>{note}</small>
    <pre>{`<script src="http://localhost:8080/widget.js" data-widget-key="${d.widget_key}" data-api-url="${API}" async></script>`}</pre>
  </div>;
}

export default function Admin() {
  const [inboxes, setInboxes] = useState([]);
  const [selected, setSelected] = useState("");
  const load = () => call("/api/inboxes").then(setInboxes);
  useEffect(() => { load(); }, []);
  const inbox = inboxes.find((i) => i.id === selected);
  const addInbox = async (e) => {
    const f = values(e);
    await call("/api/inboxes", "POST", { name: f.name, allowed_origins: [f.origin] });
    e.target.reset(); load();
  };
  return <div className="admin"><h2>Setup</h2>
    <form onSubmit={addInbox}><input name="name" placeholder="New inbox name" required />
      <input name="origin" defaultValue="http://localhost:8080" required /><button>Create inbox</button></form>
    <select value={selected} onChange={(e) => setSelected(e.target.value)}><option value="">Edit an inbox...</option>
      {inboxes.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
    {inbox && <InboxEditor key={inbox.id} inbox={inbox} onSaved={load} />}
    <Agents inboxes={inboxes} />
  </div>;
}
