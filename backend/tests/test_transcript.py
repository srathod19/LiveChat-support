from app import jobs

def test_transcript_sent_once(api, monkeypatch):
    sent = []
    monkeypatch.setattr(jobs, "deliver", sent.append)
    s = api.c.post("/api/widget/sessions", headers={"Origin": "http://localhost:8080"}, json={
        "widget_key": "demo-public-key", "answers": {"name": "A", "email": "a@b.co"}}).json()
    conv = s["conversation_id"]
    api.c.post(f"/api/conversations/{conv}/status", headers=api.admin, json={"status": "resolved"})
    for _ in range(2):
        api.c.portal.call(jobs.send_transcript, {}, conv)
    assert len(sent) == 1
