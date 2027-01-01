"""Integration tests against real PostgreSQL and Redis, in a separate database."""
import asyncio
import os
import uuid
import asyncpg
import pytest

base = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
os.environ["DATABASE_URL"] = base + "/chat_test"
os.environ["REDIS_URL"] = os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/1"

async def create_db():
    conn = await asyncpg.connect(base.replace("+asyncpg", "") + "/postgres")
    if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname='chat_test'"):
        await conn.execute("CREATE DATABASE chat_test")
    await conn.close()

asyncio.run(create_db())

from fastapi.testclient import TestClient  # noqa: E402
from app.core import cfg, engine, redis  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app import seed  # noqa: F401,E402

ORIGIN = "http://shop.test"

async def reset():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await redis.flushdb()

class Api:
    def __init__(self, client):
        self.c = client
        self.admin = self.login(cfg.admin_email, cfg.admin_password)

    def login(self, email, password="password123"):
        r = self.c.post("/api/login", json={"email": email, "password": password})
        return {"Authorization": "Bearer " + r.json()["token"]}

    def inbox(self):
        return self.c.post("/api/inboxes", headers=self.admin,
                           json={"name": "t", "allowed_origins": [ORIGIN]}).json()

    def agent(self, *inboxes, online=True):
        email = f"{uuid.uuid4().hex[:8]}@test.com"
        agent_id = self.c.post("/api/agents", headers=self.admin, json={
            "email": email, "password": "password123", "inbox_ids": [i["id"] for i in inboxes]}).json()["id"]
        auth = self.login(email)
        if online:
            self.c.put("/api/me/status", headers=auth, json={"status": "online"})
        return {"id": agent_id, "email": email, "auth": auth}

    def session(self, inbox):
        return self.c.post("/api/widget/sessions", headers={"Origin": ORIGIN},
                           json={"widget_key": inbox["widget_key"]}).json()

@pytest.fixture
def api():
    with TestClient(app) as client:
        # seed.py ran once at import, before the schema existed or after it was dropped
        client.portal.call(reset)
        client.portal.call(seed.main)
        yield Api(client)
        client.portal.call(engine.dispose)
        client.portal.call(redis.connection_pool.disconnect)
