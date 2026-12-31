# Live chat (stage 2: backend, widget, dashboard)
Run: `cp .env.example .env`, edit the secrets, `docker compose up --build`.
API docs: http://localhost:8000/docs. Admin login comes from ADMIN_EMAIL / ADMIN_PASSWORD.

## WebSocket protocol
First frame: `{"token": "...", "after_seq": 0}` (`after_seq` is visitor only).
Visitor sends `{"client_msg_id","body"}`.
Staff sends `{"type":"join","conversation_id","after_seq"}` or
`{"type":"send","conversation_id","client_msg_id","body"}`.
Server sends `message`, `ack`, `assigned`, `error`.
Clients must dedupe by conversation and seq, and reconnect to resync if they see a gap.

## Not built yet
(Admin edit screens) pre-chat form, transfer, timeline, resolve/reopen,
list/edit/delete endpoints, typing, unread counts, transcript worker, tests, load test,
architecture doc.
