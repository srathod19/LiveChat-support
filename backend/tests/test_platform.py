import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from starlette.websockets import WebSocketDisconnect
from .conftest import ORIGIN

def read_until(ws, kind):
    while True:
        frame = ws.receive_json()
        if frame["type"] == kind:
            return frame

def visitor(api, session, origin=ORIGIN):
    ws = api.c.websocket_connect("/ws/visitor", headers={"origin": origin})
    return ws

def test_login_and_lockout(api):
    bad = {"email": "admin@example.com", "password": "wrong"}
    for _ in range(5):
        assert api.c.post("/api/login", json=bad).status_code == 401
    assert api.c.post("/api/login", json=bad).status_code == 429

def test_agent_cannot_use_admin_endpoints(api):
    agent = api.agent(api.inbox())
    assert api.c.get("/api/agents", headers=agent["auth"]).status_code == 403
    assert api.c.post("/api/inboxes", headers=agent["auth"],
                      json={"name": "x", "allowed_origins": []}).status_code == 403

def test_inbox_access(api):
    a, b = api.inbox(), api.inbox()
    agent = api.agent(a)
    conv = api.session(b)["conversation_id"]
    assert api.c.get(f"/api/conversations/{conv}/events", headers=agent["auth"]).status_code == 403
    assert api.c.get("/api/conversations", headers=agent["auth"]).json() == []
    with api.c.websocket_connect("/ws/staff") as ws:
        ws.send_json({"token": agent["auth"]["Authorization"][7:]})
        ws.send_json({"type": "join", "conversation_id": conv})
        assert read_until(ws, "error")["detail"] == "forbidden"

def test_origin_is_checked_on_server(api):
    inbox = api.inbox()
    r = api.c.post("/api/widget/sessions", headers={"Origin": "http://evil.test"},
                   json={"widget_key": inbox["widget_key"]})
    assert r.status_code == 403

def test_visitor_isolation_and_idempotency(api):
    inbox = api.inbox()
    one, two = api.session(inbox), api.session(inbox)
    with visitor(api, one) as ws:
        ws.send_json({"token": one["token"]})
        for _ in range(2):  # same client_msg_id twice
            ws.send_json({"client_msg_id": "1", "body": "secret"})
            assert read_until(ws, "ack")["seq"] == 1
    assert api.c.get("/api/conversations",
                     headers={"Authorization": "Bearer " + two["token"]}).status_code == 401
    with visitor(api, two) as ws:
        ws.send_json({"token": two["token"], "conversation_id": one["conversation_id"]})
        ws.send_json({"client_msg_id": "9", "body": "mine"})
        assert read_until(ws, "message")["body"] == "mine"  # never "secret"

def test_bad_token_is_rejected(api):
    inbox = api.inbox()
    with pytest.raises(WebSocketDisconnect):
        with visitor(api, api.session(inbox)) as ws:
            ws.send_json({"token": "nonsense"})
            ws.receive_json()

def test_round_robin_is_fair_under_concurrency(api):
    inbox = api.inbox()
    agents = [api.agent(inbox) for _ in range(3)]
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda _: api.session(inbox), range(30)))
    rows = api.c.get("/api/conversations", headers=api.admin).json()
    assert [sum(r["assignee"] == a["email"] for r in rows) for a in agents] == [10, 10, 10]

def test_queue_drains_when_agent_comes_online(api):
    inbox = api.inbox()
    agent = api.agent(inbox, online=False)
    api.session(inbox)
    api.c.put("/api/me/status", headers=agent["auth"], json={"status": "online"})
    assert api.c.get("/api/conversations?view=mine", headers=agent["auth"]).json()

def test_transfer(api):
    inbox = api.inbox()
    first = api.agent(inbox)
    conv = api.session(inbox)["conversation_id"]
    second, outsider = api.agent(inbox), api.agent(api.inbox())
    url = f"/api/conversations/{conv}/transfer"
    assert api.c.post(url, headers=first["auth"], json={"user_id": outsider["id"]}).status_code == 422
    assert api.c.post(url, headers=first["auth"], json={"user_id": second["id"]}).status_code == 200
    events = api.c.get(f"/api/conversations/{conv}/events", headers=first["auth"]).json()
    assert "transferred" in json.dumps(events)

def test_form_validation(api):
    r = api.c.post("/api/widget/sessions", headers={"Origin": "http://localhost:8080"},
                   json={"widget_key": "demo-public-key", "answers": {"name": "A"}})
    assert r.status_code == 422 and "Email" in r.json()["detail"]
