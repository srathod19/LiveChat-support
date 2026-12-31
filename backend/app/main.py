import asyncio
import json
import secrets
import uuid
from typing import Literal
import bcrypt
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import select
from .core import Session, make_token, over_limit, read_token, redis
from .models import Access, Conversation, Inbox, Message, User
from .services import as_event, assign, can_access, publish, save_message

app = FastAPI(title="Live Chat")
# Tokens travel in headers, not cookies. The real origin check is in the handlers.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
bearer = HTTPBearer()

async def get_db():
    async with Session() as db:
        yield db

async def current_user(c: HTTPAuthorizationCredentials = Depends(bearer), db=Depends(get_db)) -> User:
    try:
        user = await db.get(User, uuid.UUID(read_token(c.credentials, "staff")))
    except (jwt.PyJWTError, ValueError):
        user = None
    if not user or not user.active:
        raise HTTPException(401, "not authenticated")
    return user

def admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "admin only")
    return user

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

class Send(BaseModel):
    client_msg_id: str = Field(min_length=1, max_length=64)
    body: str = Field(min_length=1, max_length=4000)

@app.post("/api/login")
async def login(data: Login, request: Request, db=Depends(get_db)):
    ip = request.headers.get("x-real-ip", "?")
    fails = f"fail:{data.email.lower()}:{ip}"
    if await over_limit(f"login:{ip}", 20, 60) or int(await redis.get(fails) or 0) >= 5:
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
    if data.status == "online":  # drain the queue, oldest first
        queued = (await db.scalars(select(Conversation)
                  .where(Conversation.assignee_id.is_(None), Conversation.status == "open")
                  .order_by(Conversation.created_at))).all()
        for conv in queued:
            done = await assign(db, conv)
            await db.commit()
            if done:
                await publish([f"agent:{conv.assignee_id}"],
                              {"type": "assigned", "conversation_id": str(conv.id)})
    return {"status": data.status}

@app.post("/api/widget/sessions", status_code=201)
async def new_session(data: NewSession, request: Request, origin: str = Header(""), db=Depends(get_db)):
    if await over_limit(f"session:{request.headers.get('x-real-ip', '?')}", 30, 60):
        raise HTTPException(429, "slow down")
    inbox = await db.scalar(select(Inbox).where(Inbox.widget_key == data.widget_key))
    if not inbox or not inbox.enabled or origin not in inbox.allowed_origins:
        raise HTTPException(403, "widget not allowed")
    conv = Conversation(inbox_id=inbox.id)
    db.add(conv)
    await db.flush()
    done = await assign(db, conv)
    await db.commit()
    if done:
        await publish([f"agent:{conv.assignee_id}"], {"type": "assigned", "conversation_id": str(conv.id)})
    return {"conversation_id": conv.id, "token": make_token(conv.id, "visitor", 24 * 7)}

async def forward(ws: WebSocket, pubsub):
    try:
        async for item in pubsub.listen():
            if item["type"] == "message":
                await ws.send_text(item["data"])
    except Exception:
        await ws.close(code=1012)  # Redis lost: client reconnects and resyncs

async def replay(ws: WebSocket, db, conv_id, after: int):
    rows = await db.scalars(select(Message).where(Message.conversation_id == conv_id, Message.seq > after)
                            .order_by(Message.seq))
    for m in rows:
        await ws.send_json(as_event(m))

async def handle_send(ws: WebSocket, db, conv_id, sender: str, frame: dict, limit_key: str):
    try:
        data = Send.model_validate(frame)
    except ValidationError:
        return await ws.send_json({"type": "error", "detail": "invalid message"})
    if await over_limit(limit_key, 20, 10):
        return await ws.send_json({"type": "error", "detail": "rate limited",
                                   "client_msg_id": data.client_msg_id})
    msg, conv = await save_message(db, conv_id, sender, data.client_msg_id, data.body)
    await ws.send_json({"type": "ack", "client_msg_id": data.client_msg_id, "seq": msg.seq})
    channels = [f"conv:{conv.id}"] + ([f"agent:{conv.assignee_id}"] if conv.assignee_id else [])
    await publish(channels, as_event(msg))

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
            async with Session() as db:
                await handle_send(ws, db, conv_id, "visitor", frame, f"msg:{conv_id}")
    except WebSocketDisconnect:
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
                    await pubsub.subscribe(f"conv:{conv_id}")
                    await replay(ws, db, conv_id, int(frame.get("after_seq", 0)))
                elif frame["type"] == "send":
                    await handle_send(ws, db, conv_id, "staff", frame, f"msg:{user_id}:{conv_id}")
    except WebSocketDisconnect:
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
    return [{"id": i.id, "name": i.name, "widget_key": i.widget_key,
             "allowed_origins": i.allowed_origins} for i in await visible_inboxes(db, user)]

@app.get("/api/conversations")
async def list_conversations(user: User = Depends(current_user), db=Depends(get_db)):
    names = {i.id: i.name for i in await visible_inboxes(db, user)}
    rows = await db.scalars(select(Conversation).where(Conversation.inbox_id.in_(names))
                            .order_by(Conversation.created_at.desc()).limit(100))
    return [{"id": c.id, "inbox": names[c.inbox_id], "status": c.status,
             "assignee_id": c.assignee_id, "mine": c.assignee_id == user.id} for c in rows]
