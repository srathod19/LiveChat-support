import json
import logging
from sqlalchemy import func, or_, select, text
from redis.exceptions import RedisError
from .core import cfg, redis
from .models import Access, Conversation, Event, Inbox, Message, User

def access_clause(inbox_id):
    return or_(User.role == "admin", User.all_inboxes,
               User.id.in_(select(Access.user_id).where(Access.inbox_id == inbox_id)))

async def can_access(db, user: User, inbox_id) -> bool:
    return bool(await db.scalar(select(User.id).where(User.id == user.id, User.active, access_clause(inbox_id))))

async def publish(channels: list[str], event: dict):
    """Call only after commit. If Redis is down, clients resync when they reconnect."""
    try:
        for ch in channels:
            await redis.publish(ch, json.dumps(event))
    except RedisError:
        logging.exception("publish failed")

async def assign(db, conv: Conversation) -> bool:
    """Round robin. The advisory lock serialises assignment across all instances
    and is released at commit, so the caller must commit promptly."""
    await db.execute(text("SELECT pg_advisory_xact_lock(1)"))
    # Don't hold the global lock while the disk flushes. Safe here: the conversation is already
    # durable, so a lost assignment only leaves it queued. Messages stay fully synchronous.
    await db.execute(text("SET LOCAL synchronous_commit = off"))
    await db.refresh(conv, with_for_update=True)
    inbox = await db.get(Inbox, conv.inbox_id)
    if conv.assignee_id or conv.status != "open" or not inbox.auto_assign:
        return False
    load = (select(func.count()).select_from(Conversation)
            .where(Conversation.assignee_id == User.id, Conversation.status == "open")
            .scalar_subquery())
    agent = await db.scalar(
        select(User).where(User.role == "agent", User.active, User.status == "online",
                           access_clause(conv.inbox_id), load < cfg.max_open_chats)
        .order_by(User.last_assigned_at.asc().nulls_first(), User.id).limit(1))
    if not agent:
        return False
    conv.assignee_id = agent.id
    agent.last_assigned_at = func.clock_timestamp()
    db.add(Event(conversation_id=conv.id, body=f"Assigned to {agent.email}"))
    await db.flush()
    return True

def as_event(m: Message) -> dict:
    return {"type": "message", "conversation_id": str(m.conversation_id), "seq": m.seq,
            "client_msg_id": m.client_msg_id, "sender": m.sender, "body": m.body,
            "at": m.created_at.isoformat()}

async def save_message(db, conv_id, sender: str, client_msg_id: str, body: str, user: User | None = None):
    """Idempotent: a retried client_msg_id returns the stored row."""
    conv = await db.get(Conversation, conv_id, with_for_update=True, populate_existing=True)
    key = f"{sender}:{client_msg_id}"
    msg = await db.scalar(select(Message).where(Message.conversation_id == conv.id,
                                                Message.client_msg_id == key))
    changed = False
    if not msg:
        conv.last_seq += 1
        msg = Message(conversation_id=conv.id, seq=conv.last_seq, client_msg_id=key,
                      sender=sender, body=body)
        db.add(msg)
        if user and conv.last_replier_id != user.id:
            conv.last_replier_id = user.id
            changed = True
            db.add(Event(conversation_id=conv.id, body=f"{user.email} started replying"))
        if not user and conv.status == "resolved":
            conv.status = "open"
            changed = True
            db.add(Event(conversation_id=conv.id, body="Reopened by a visitor message"))
    await db.commit()
    return msg, conv, changed

async def notify(conv: Conversation, *extra):
    """Tell staff dashboards that a conversation or its timeline changed."""
    ids = {conv.assignee_id, *extra} - {None}
    await publish([f"staff:{conv.id}", *(f"agent:{i}" for i in ids)],
                  {"type": "changed", "conversation_id": str(conv.id)})

async def drain(db):
    """Give queued conversations to eligible agents, oldest first."""
    queued = (await db.scalars(select(Conversation)
              .where(Conversation.assignee_id.is_(None), Conversation.status == "open")
              .order_by(Conversation.created_at))).all()
    for conv in queued:
        done = await assign(db, conv)
        await db.commit()
        if done:
            await notify(conv)
