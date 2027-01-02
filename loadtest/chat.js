// docker compose run --rm k6            (full test)
// docker compose run --rm -e VISITORS=50 -e DURATION=60 k6   (quick check)
import http from "k6/http";
import ws from "k6/ws";
import { check, sleep } from "k6";
import { Counter, Trend } from "k6/metrics";

const API = __ENV.API || "http://lb";
const VISITORS = Number(__ENV.VISITORS || 1000);
const DURATION = Number(__ENV.DURATION || 600);
const AGENTS = 50, ORIGIN = "http://load.test";
const RATE = Number(__ENV.RATE || 200);     // total messages per second
const EVERY = Math.max(1, VISITORS / RATE); // seconds between messages per visitor
const sent = new Counter("messages_sent"), acked = new Counter("messages_acked");
const delivered = new Counter("messages_delivered"), delivery = new Trend("delivery_ms", true);

export const options = {
  setupTimeout: "5m",
  scenarios: {
    agents: { executor: "per-vu-iterations", vus: AGENTS, iterations: 1, exec: "agent", maxDuration: `${DURATION + 120}s` },
    visitors: { executor: "per-vu-iterations", vus: VISITORS, iterations: 1, exec: "visitor", startTime: "10s", maxDuration: `${DURATION + 120}s` },
  },
    thresholds: { "http_req_duration{scenario:visitors}": ["p(95)<300"], delivery_ms: ["p(95)<500"], http_req_failed: ["rate<0.005"] },
};

const json = (auth) => ({ headers: { "Content-Type": "application/json", ...(auth && { Authorization: auth }) } });
const login = (email, password) => {
  const res = http.post(`${API}/api/login`, JSON.stringify({ email, password }), json());
  return "Bearer " + (res.status === 200 ? res.json("token") : null);
};

export function setup() {
  const admin = login(__ENV.ADMIN_EMAIL, __ENV.ADMIN_PASSWORD);
  if (admin === "Bearer null") throw new Error("admin login failed: check ADMIN_EMAIL and ADMIN_PASSWORD");
  const inbox = http.post(`${API}/api/inboxes`, JSON.stringify({ name: "load", allowed_origins: [ORIGIN] }), json(admin)).json();
  const run = Date.now(), tokens = [];
  for (let i = 0; i < AGENTS; i++) {
    const email = `load${run}_${i}@example.com`;
    http.post(`${API}/api/agents`, JSON.stringify({ email, password: "password123", inbox_ids: [inbox.id] }), json(admin));
    const token = login(email, "password123");
    http.put(`${API}/api/me/status`, JSON.stringify({ status: "online" }), json(token));
    tokens.push(token.slice(7));
  }
  return { key: inbox.widget_key, tokens };
}

const socket = (path) => API.replace("http", "ws") + path;

export function agent(data) {
  ws.connect(socket("/ws/staff"), {}, (s) => {
    s.on("open", () => s.send(JSON.stringify({ token: data.tokens[(__VU - 1) % AGENTS] })));
    s.on("message", (raw) => {
      const m = JSON.parse(raw);
      if (m.type === "message" && m.sender === "visitor") {
        delivered.add(1);
        delivery.add(Date.now() - Number(m.body));
      }
    });
    s.setTimeout(() => s.close(), (DURATION + 60) * 1000);
  });
}

export function visitor(data) {
  sleep(Math.random() * 30); // ramp up: about 33 new chats/s with 1,000 visitors
  const res = http.post(`${API}/api/widget/sessions`, JSON.stringify({ widget_key: data.key }),
    { headers: { "Content-Type": "application/json", Origin: ORIGIN } });
  if (!check(res, { "session created": (r) => r.status === 201 })) return;
  ws.connect(socket("/ws/visitor"), { headers: { Origin: ORIGIN } }, (s) => {
    let n = 0;
    const stopAt = Date.now() + (DURATION - 3) * 1000; // let the last acks arrive
    s.on("open", () => {
      s.send(JSON.stringify({ token: res.json("token") }));
      s.setInterval(() => { if (Date.now() > stopAt) return; s.send(JSON.stringify({ client_msg_id: String(++n), body: String(Date.now()) })); sent.add(1); }, EVERY * 1000);
    });
    s.on("message", (raw) => { if (JSON.parse(raw).type === "ack") acked.add(1); });
    s.setTimeout(() => s.close(), DURATION * 1000);
  });
}
