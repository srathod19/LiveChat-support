import asyncio
import json
import secrets
import uuid
from contextlib import suppress
from typing import Literal
import bcrypt
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import select, update
from .agents import router as agent_router
from .core import Session, cfg, make_token, over_limit, read_token, redis
from .models import Access, Conversation, Inbox, Message, User
from .deps import admin, current_user, get_db
from .admin import check_answers, inbox_out, router
from .conversations import router as conversation_router
from .services import as_event, assign, can_access, drain, notify, publish, save_message

app = FastAPI(title="Live Chat")
# Tokens travel in headers, not cookies. The real origin check is in the handlers.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.include_router(router)
app.include_router(conversation_router)
app.include_router(agent_router)

class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=72)

class NewAgent(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    inbox_ids: list[uuid.UUID] = []
    all_inboxes: bool = False

class NewInbox(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    allowed_origins: list[str]

class Status(BaseModel):
    status: Literal["online", "busy", "offline"]

class NewSession(BaseModel):
    widget_key: str = Field(max_length=100)
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    page: str = Field("", max_length=500)

class Send(BaseModel):
    client_msg_id: str = Field(min_length=1, max_length=64)
    body: str = Field(min_length=1, max_length=4000)

@app.post("/api/login")
async def login(data: Login, request: Request, db=Depends(get_db)):
    ip = request.headers.get("x-real-ip", "?")
    fails = f"fail:{data.email.lower()}:{ip}"
    if await over_limit(f"login:{ip}", cfg.login_limit_per_min, 60) or int(await redis.get(fails) or 0) >= 5:
        raise HTTPException(429, "too many attempts")
    user = await db.scalar(select(User).where(User.email == data.email.lower(), User.active))
    ok = user and await asyncio.to_thread(bcrypt.checkpw, data.password.encode(), user.password_hash.encode())
    if not ok:
        await over_limit(fails, 5, 900)
        raise HTTPException(401, "wrong email or password")
    await redis.delete(fails)
    return {"token": make_token(user.id, "staff"), "role": user.role}

@app.post("/api/agents", status_code=201)
async def add_agent(data: NewAgent, _=Depends(admin), db=Depends(get_db)):
    email = data.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "email already used")
    hashed = await asyncio.to_thread(bcrypt.hashpw, data.password.encode(), bcrypt.gensalt())
    user = User(email=email, password_hash=hashed.decode(), role="agent", all_inboxes=data.all_inboxes)
    db.add(user)
    await db.flush()
    db.add_all(Access(user_id=user.id, inbox_id=i) for i in set(data.inbox_ids))
    await db.commit()
    return {"id": user.id}

@app.post("/api/inboxes", status_code=201)
async def add_inbox(data: NewInbox, _=Depends(admin), db=Depends(get_db)):
    inbox = Inbox(name=data.name, widget_key=secrets.token_urlsafe(24),
                  allowed_origins=[o.rstrip("/") for o in data.allowed_origins])
    db.add(inbox)
    await db.commit()
    return {"id": inbox.id, "widget_key": inbox.widget_key}

@app.put("/api/me/status")
async def set_status(data: Status, user: User = Depends(current_user), db=Depends(get_db)):
    user.status = data.status
    await db.commit()
    if data.status == "online":
        await drain(db)
    return {"status": data.status}

@app.post("/api/widget/sessions", status_code=201)
async def new_session(data: NewSession, request: Request, origin: str = Header(""), db=Depends(get_db)):
    if await over_limit(f"session:{request.headers.get('x-real-ip', '?')}", cfg.session_limit_per_min, 60):
        raise HTTPException(429, "slow down")
    inbox = await db.scalar(select(Inbox).where(Inbox.widget_key == data.widget_key))
    if not inbox or not inbox.enabled or origin not in inbox.allowed_origins:
        raise HTTPException(403, "widget not allowed")
    conv = Conversation(inbox_id=inbox.id, answers=check_answers(inbox, data.answers),
                        visitor={"page": data.page, "browser": request.headers.get("user-agent", "")[:300]})
    db.add(conv)
    await db.commit()  # durable first, before taking the assignment lock
    done = await assign(db, conv)
    await db.commit()
    if done:
        await publish([f"agent:{conv.assignee_id}"], {"type": "assigned", "conversation_id": str(conv.id)})
    return {"conversation_id": conv.id, "token": make_token(conv.id, "visitor", 24 * 7)}

async def forward(ws: WebSocket, pubsub):
    try:
        async for item in pubsub.listen():
            if item["type"] == "message":
                if item["data"] == '{"type": "revoke"}':
                    return await ws.close(code=4001)  # access changed: reconnect and re-check
                await ws.send_text(item["data"])
    except Exception:
        with suppress(Exception):  # the client may already be gone
            await ws.close(code=1012)  # Redis lost: client reconnects and resyncs

async def replay(ws: WebSocket, db, conv_id, after: int):
    rows = await db.scalars(select(Message).where(Message.conversation_id == conv_id, Message.seq > after)
                            .order_by(Message.seq))
    for m in rows:
        await ws.send_json(as_event(m))

async def typing(conv_id, sender: str):
    if not await over_limit(f"typing:{sender}:{conv_id}", 10, 10):
        await publish([f"conv:{conv_id}"], {"type": "typing", "conversation_id": str(conv_id), "sender": sender})

async def handle_send(ws: WebSocket, db, conv_id, sender: str, frame: dict, limit_key: str, user: User | None = None):
    try:
        data = Send.model_validate(frame)
    except ValidationError:
        return await ws.send_json({"type": "error", "detail": "invalid message"})
    if await over_limit(limit_key, 20, 10):
        return await ws.send_json({"type": "error", "detail": "rate limited",
                                   "client_msg_id": data.client_msg_id})
    msg, conv, changed = await save_message(db, conv_id, sender, data.client_msg_id, data.body, user)
    await ws.send_json({"type": "ack", "client_msg_id": data.client_msg_id, "seq": msg.seq})
    channels = [f"conv:{conv.id}"] + ([f"agent:{conv.assignee_id}"] if conv.assignee_id else [])
    await publish(channels, as_event(msg))
    if changed:
        await notify(conv)

@app.websocket("/ws/visitor")
async def visitor_ws(ws: WebSocket):
    await ws.accept()
    pubsub, task = redis.pubsub(), None
    try:
        hello = await asyncio.wait_for(ws.receive_json(), 10)  # token stays out of URL logs
        conv_id = uuid.UUID(read_token(hello["token"], "visitor"))
        async with Session() as db:
            conv = await db.get(Conversation, conv_id)
            inbox = conv and await db.get(Inbox, conv.inbox_id)
            if not inbox or ws.headers.get("origin") not in inbox.allowed_origins:
                return await ws.close(code=1008)
            await pubsub.subscribe(f"conv:{conv_id}")  # subscribe BEFORE replay: no gap
            await replay(ws, db, conv_id, int(hello.get("after_seq", 0)))
        task = asyncio.create_task(forward(ws, pubsub))
        while True:
            frame = await ws.receive_json()
            if frame.get("type") == "typing":
                await typing(conv_id, "visitor")
                continue
            async with Session() as db:
                await handle_send(ws, db, conv_id, "visitor", frame, f"msg:{conv_id}")
    except (WebSocketDisconnect, RuntimeError):  # RuntimeError: socket already closed
        pass
    except (jwt.PyJWTError, KeyError, ValueError, TypeError, asyncio.TimeoutError):
        await ws.close(code=1008)
    finally:
        if task:
            task.cancel()
        await pubsub.aclose()

@app.websocket("/ws/staff")
async def staff_ws(ws: WebSocket):
    await ws.accept()
    pubsub, task = redis.pubsub(), None
    try:
        hello = await asyncio.wait_for(ws.receive_json(), 10)
        user_id = uuid.UUID(read_token(hello["token"], "staff"))
        async with Session() as db:
            user = await db.get(User, user_id)
            if not user or not user.active:
                return await ws.close(code=1008)
        await pubsub.subscribe(f"agent:{user_id}")
        task = asyncio.create_task(forward(ws, pubsub))
        while True:
            frame = await ws.receive_json()
            conv_id = uuid.UUID(frame["conversation_id"])
            async with Session() as db:  # access is re-checked on every frame
                user = await db.get(User, user_id)
                conv = await db.get(Conversation, conv_id)
                if not conv or not await can_access(db, user, conv.inbox_id):
                    await ws.send_json({"type": "error", "detail": "forbidden"})
                elif frame["type"] == "join":
                    await pubsub.subscribe(f"conv:{conv_id}", f"staff:{conv_id}")
                    await replay(ws, db, conv_id, int(frame.get("after_seq", 0)))
                elif frame["type"] == "typing":
                    await typing(conv_id, "staff")
                elif frame["type"] == "read":
                    seq = min(int(frame["seq"]), conv.last_seq)
                    await db.execute(update(Conversation).where(Conversation.id == conv_id,
                                     Conversation.staff_read_seq < seq).values(staff_read_seq=seq))
                    await db.commit()
                elif frame["type"] == "send":
                    await handle_send(ws, db, conv_id, "staff", frame, f"msg:{user_id}:{conv_id}", user)
    except (WebSocketDisconnect, RuntimeError):  # RuntimeError: socket already closed
        pass
    except (jwt.PyJWTError, KeyError, ValueError, TypeError, asyncio.TimeoutError):
        await ws.close(code=1008)
    finally:
        if task:
            task.cancel()
        await pubsub.aclose()

async def visible_inboxes(db, user: User):
    q = select(Inbox).order_by(Inbox.name)
    if user.role != "admin" and not user.all_inboxes:
        q = q.where(Inbox.id.in_(select(Access.inbox_id).where(Access.user_id == user.id)))
    return (await db.scalars(q)).all()

@app.get("/api/inboxes")
async def list_inboxes(user: User = Depends(current_user), db=Depends(get_db)):
    return [inbox_out(i) for i in await visible_inboxes(db, user)]

