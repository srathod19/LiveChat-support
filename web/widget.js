(() => {
  const script = document.currentScript;
  const api = script.dataset.apiUrl, key = script.dataset.widgetKey, store = "livechat:" + key;
  const start = () => {
    const root = document.body.appendChild(document.createElement("div")).attachShadow({ mode: "open" });
    root.innerHTML = `<style>
      *{box-sizing:border-box;font:15px/1.5 system-ui,sans-serif} [hidden]{display:none!important}
      #box{position:fixed;right:16px;bottom:80px;width:360px;height:520px;max-height:calc(100dvh - 96px);background:#fff;
        color:#111827;border-radius:16px;box-shadow:0 12px 40px #0003;display:flex;flex-direction:column;overflow:hidden;z-index:2147483646}
      #head{background:var(--c,#2563eb);color:#fff;padding:16px;font-weight:600;text-shadow:0 1px 2px #0006}
      #log{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:8px;background:#f8fafc}
      #log div{max-width:80%;padding:8px 12px;border-radius:14px;white-space:pre-wrap;overflow-wrap:anywhere}
      #log .visitor{align-self:flex-end;background:#1f2937;color:#fff} #log .staff{align-self:flex-start;background:#e5e7eb}
      #state{font-size:13px;padding:0 12px;color:#4b5563} #send{padding:12px;border-top:1px solid #e5e7eb}
      input,select,textarea{width:100%;min-height:44px;padding:8px 12px;border:1px solid #cbd5e1;border-radius:10px;font-size:16px}
      #pre{flex:1;overflow:auto;padding:16px} #pre label{display:block;margin-bottom:12px}
      button{min-height:44px;padding:0 20px;border:0;border-radius:22px;cursor:pointer;color:#fff;font-weight:600;
        background:var(--c,#2563eb);text-shadow:0 1px 2px #0006}
      :focus-visible{outline:3px solid #f59e0b;outline-offset:2px}
      #open{position:fixed;right:16px;bottom:16px;z-index:2147483647;box-shadow:0 4px 14px #0004}
      @media(max-width:480px){#box{inset:0 0 72px 0;width:auto;height:auto;max-height:none;border-radius:0}}
    </style><div id="box" hidden><div id="head">Chat</div><form id="pre" hidden></form><div id="log"></div><div id="state"></div>
    <form id="send"><input maxlength="4000" placeholder="Type and press Enter"></form></div><button id="open">Chat</button>`;
    const $ = (s) => root.querySelector(s);
    const seen = new Set(), outbox = new Map();
    let session = JSON.parse(localStorage.getItem(store) || "null"), ws, cursor = 0, starting = false, unread = 0, typedAt = 0, typingTimer;

    const show = (m) => {
      if (seen.has(m.seq)) return;
      seen.add(m.seq);
      if (m.sender === "staff") {
        $("#state").textContent = "";
        if ($("#box").hidden && m.seq > +(localStorage.getItem(store + ":read") || 0)) $("#open").textContent = `Chat (${++unread})`;
        else localStorage.setItem(store + ":read", Math.max(m.seq, +(localStorage.getItem(store + ":read") || 0)));
      }
      const el = document.createElement("div");
      el.dataset.seq = m.seq;
      el.className = m.sender;
      el.textContent = m.body; // textContent: no XSS
      const next = [...$("#log").children].find((c) => +c.dataset.seq > m.seq);
      $("#log").insertBefore(el, next || null);
      while (seen.has(cursor + 1)) cursor++;
      $("#log").scrollTop = $("#log").scrollHeight;
    };
    const flush = () => {
      if (ws?.readyState !== 1) return;
      for (const [id, body] of outbox) ws.send(JSON.stringify({ client_msg_id: id, body }));
    };
    const connect = () => {
      if (ws) { ws.onopen = ws.onmessage = ws.onclose = null; ws.close(); }
      const sock = new WebSocket(api.replace(/^http/, "ws") + "/ws/visitor");
      ws = sock;
      sock.onopen = () => {
        sock.send(JSON.stringify({ token: session.token, after_seq: cursor }));
        $("#state").textContent = "";
        flush();
      };
      sock.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === "message") {
          show(m);
          if (m.seq > cursor + 1) setTimeout(() => { if (ws === sock && m.seq > cursor + 1) connect(); }, 1500); // missed one: resync
        }
        if (m.type === "typing" && m.sender === "staff") {
          $("#state").textContent = "Support is typing...";
          clearTimeout(typingTimer);
          typingTimer = setTimeout(() => { $("#state").textContent = ""; }, 3000);
        }
        if (m.type === "ack") outbox.delete(m.client_msg_id);
        if (m.type === "error") $("#state").textContent = m.detail;
      };
      sock.onclose = (e) => {
        if (e.code === 1008) {
          localStorage.removeItem(store); localStorage.removeItem(store + ":read"); session = null;
          $("#state").textContent = "Session ended. Reopen the chat.";
          return;
        }
        $("#state").textContent = "Reconnecting...";
        setTimeout(() => { if (ws === sock) connect(); }, 1000 + Math.random() * 2000);
      };
    };
    const create = async (answers) => {
      const res = await fetch(api + "/api/widget/sessions", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ widget_key: key, answers, page: location.href.slice(0, 500) }) });
      if (!res.ok) {
        const detail = (await res.json().catch(() => ({}))).detail;
        $("#state").textContent = typeof detail === "string" ? detail : "Chat is unavailable.";
        return;
      }
      session = await res.json();
      localStorage.setItem(store, JSON.stringify(session));
      seen.clear(); outbox.clear(); cursor = 0; $("#log").textContent = "";
      view(false); $("#state").textContent = "";
      connect();
    };
    const view = (form) => { $("#pre").hidden = !form; $("#log").hidden = $("#send").hidden = form; };
    const preChat = (fields) => {
      $("#pre").textContent = "";
      for (const f of fields) {
        const label = document.createElement("label");
        label.textContent = f.label + (f.required ? " *" : "");
        const el = document.createElement(f.type === "dropdown" ? "select" : f.type === "textarea" ? "textarea" : "input");
        if (f.type === "dropdown") for (const o of ["", ...f.options]) el.add(new Option(o || "Choose...", o));
        if (f.type === "email" || f.type === "text") el.type = f.type;
        if (f.type === "phone") el.type = "tel";
        el.name = f.id; el.required = f.required;
        label.append(el); $("#pre").append(label);
      }
      const button = document.createElement("button");
      button.textContent = "Start chat";
      $("#pre").append(button);
      view(true);
    };
    const loadConfig = async () => {
      const res = await fetch(api + "/api/widget/config?widget_key=" + encodeURIComponent(key));
      if (!res.ok) return null;
      const c = await res.json();
      root.host.style.setProperty("--c", c.theme_color);
      $("#head").textContent = c.greeting;
      return c;
    };
    const open = async () => {
      if (starting) return;
      starting = true;
      const config = await loadConfig();
      if (!session) {
        if (!config) $("#state").textContent = "Chat is unavailable.";
        else if (config.form_enabled && config.fields.length) preChat(config.fields);
        else await create({});
      } else if (!ws) connect();
      starting = false;
    };
    $("#open").onclick = () => {
      $("#box").hidden = !$("#box").hidden;
      if ($("#box").hidden) return;
      unread = 0; $("#open").textContent = "Chat";
      if (seen.size) localStorage.setItem(store + ":read", Math.max(...seen));
      open();
    };
    $("#send input").oninput = () => {
      if (ws?.readyState === 1 && Date.now() - typedAt > 2000) { typedAt = Date.now(); ws.send('{"type":"typing"}'); }
    };
    if (session) connect(); // receive replies and show the unread count while closed
    $("#pre").onsubmit = (e) => { e.preventDefault(); create(Object.fromEntries(new FormData(e.target))); };
    loadConfig();
    $("#send").onsubmit = (e) => {
      e.preventDefault();
      const body = $("input").value.trim();
      if (!body) return;
      outbox.set(Date.now().toString(36) + Math.random().toString(36).slice(2), body);
      $("input").value = "";
      flush();
    };
    setInterval(flush, 5000);
  };
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
})();
