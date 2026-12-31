(() => {
  const script = document.currentScript;
  const api = script.dataset.apiUrl, key = script.dataset.widgetKey, store = "livechat:" + key;
  const start = () => {
    const root = document.body.appendChild(document.createElement("div")).attachShadow({ mode: "open" });
    root.innerHTML = `<style>
      *{box-sizing:border-box;font-family:sans-serif}
      #box{position:fixed;right:16px;bottom:64px;width:300px;height:380px;background:#fff;color:#111;
        border:1px solid #ccc;border-radius:8px;display:flex;flex-direction:column;z-index:99999}
      #box[hidden]{display:none} #log{flex:1;overflow:auto;padding:8px} #log div{margin:4px 0;white-space:pre-wrap}
      #state{font-size:12px;padding:0 8px;color:#666} input{width:100%;padding:8px}
      #open{position:fixed;right:16px;bottom:16px;padding:10px 16px;z-index:99999}
    </style><div id="box" hidden><div id="log"></div><div id="state"></div>
    <form><input maxlength="4000" placeholder="Type and press Enter"></form></div><button id="open">Chat</button>`;
    const $ = (s) => root.querySelector(s);
    const seen = new Set(), outbox = new Map();
    let session = JSON.parse(localStorage.getItem(store) || "null"), ws, cursor = 0, starting = false;

    const show = (m) => {
      if (seen.has(m.seq)) return;
      seen.add(m.seq);
      const el = document.createElement("div");
      el.dataset.seq = m.seq;
      el.textContent = (m.sender === "visitor" ? "You: " : "Support: ") + m.body; // textContent: no XSS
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
      ws = new WebSocket(api.replace(/^http/, "ws") + "/ws/visitor");
      ws.onopen = () => { ws.send(JSON.stringify({ token: session.token, after_seq: cursor })); $("#state").textContent = ""; flush(); };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === "message") show(m);
        if (m.type === "ack") outbox.delete(m.client_msg_id);
      };
      ws.onclose = (e) => {
        if (e.code === 1008) { localStorage.removeItem(store); session = null; $("#state").textContent = "Session ended. Reopen the chat."; return; }
        $("#state").textContent = "Reconnecting...";
        setTimeout(connect, 1000 + Math.random() * 2000);
      };
    };
    const open = async () => {
      if (starting) return;
      starting = true;
      if (!session) {
        const res = await fetch(api + "/api/widget/sessions", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ widget_key: key }) });
        if (!res.ok) { $("#state").textContent = "Chat is unavailable."; starting = false; return; }
        session = await res.json();
        localStorage.setItem(store, JSON.stringify(session));
        seen.clear(); outbox.clear(); cursor = 0; $("#log").textContent = "";
        connect();
      } else if (!ws) connect();
      starting = false;
    };
    $("#open").onclick = () => { $("#box").hidden = !$("#box").hidden; if (!$("#box").hidden) open(); };
    $("form").onsubmit = (e) => {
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
