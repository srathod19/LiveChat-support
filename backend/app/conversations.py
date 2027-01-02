import uuid
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from .deps import current_user, get_db
from .jobs import queue_transcript
from .models import Access, Conversation, Event, Inbox, Message, User
from .services import access_clause, can_access, drain, notify

router = APIRouter(prefix="/api/conversations")

async def allowed(conv_id: uuid.UUID, user: User = Depends(current_user), db=Depends(get_db)) -> Conversation:
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(404, "not found")
    if not await can_access(db, user, conv.inbox_id):
        raise HTTPException(403, "no access to this inbox")
    return conv

async def lock(db, conv: Conversation):
    # Same order as round robin (advisory lock, then row) so the two cannot deadlock.
    await db.execute(text("SELECT pg_advisory_xact_lock(1)"))
    await db.refresh(conv, with_for_update=True)

class Transfer(BaseModel):
    user_id: uuid.UUID
    note: str = Field("", max_length=1000)

class NewStatus(BaseModel):
    status: Literal["open", "pending", "resolved"]

@router.get("")
async def list_conversations(view: Literal["all", "mine", "unassigned"] = "all",
                             status: Literal["open", "pending", "resolved"] | None = None,
                             inbox_id: uuid.UUID | None = None,
                             user: User = Depends(current_user), db=Depends(get_db)):
    unread = (select(func.count()).select_from(Message)
              .where(Message.conversation_id == Conversation.id, Message.sender == "visitor",
                     Message.seq > Conversation.staff_read_seq).scalar_subquery())
    q = (select(Conversation, Inbox.name, User.email, unread)
         .join(Inbox, Inbox.id == Conversation.inbox_id)
         .outerjoin(User, User.id == Conversation.assignee_id)
         .order_by(Conversation.created_at.desc()).limit(100))
    if user.role != "admin" and not user.all_inboxes:
        q = q.where(Conversation.inbox_id.in_(select(Access.inbox_id).where(Access.user_id == user.id)))
    if view == "mine":
        q = q.where(Conversation.assignee_id == user.id)
    if view == "unassigned":
        q = q.where(Conversation.assignee_id.is_(None))
    if status:
        q = q.where(Conversation.status == status)
    if inbox_id:
        q = q.where(Conversation.inbox_id == inbox_id)
    return [{"id": c.id, "inbox": inbox, "status": c.status, "assignee": email,
             "answers": c.answers, "visitor": c.visitor, "created_at": c.created_at, "unread": n}
            for c, inbox, email, n in await db.execute(q)]

@router.get("/{conv_id}/targets")
async def targets(conv: Conversation = Depends(allowed), db=Depends(get_db)):
    rows = await db.scalars(select(User).where(User.active, access_clause(conv.inbox_id)).order_by(User.email))
    return [{"id": u.id, "email": u.email, "role": u.role, "status": u.status} for u in rows]

@router.get("/{conv_id}/events")
async def events(conv: Conversation = Depends(allowed), db=Depends(get_db)):
    rows = await db.scalars(select(Event).where(Event.conversation_id == conv.id).order_by(Event.created_at))
    return [{"id": e.id, "body": e.body, "at": e.created_at} for e in rows]

@router.post("/{conv_id}/transfer")
async def transfer(data: Transfer, conv: Conversation = Depends(allowed),
                   user: User = Depends(current_user), db=Depends(get_db)):
    await lock(db, conv)
    target = await db.get(User, data.user_id)
    if not target or not await can_access(db, target, conv.inbox_id):
        raise HTTPException(422, "that person cannot access this inbox")
    if conv.status == "resolved":
        raise HTTPException(409, "reopen the conversation first")
    old = conv.assignee_id
    if old != target.id:
        conv.assignee_id = target.id
        verb = "transferred" if old else "assigned"
        db.add(Event(conversation_id=conv.id, body=f"{user.email} {verb} this to {target.email}"))
        await db.flush()
    if data.note.strip():  # its own entry, so the dashboard can highlight it
        db.add(Event(conversation_id=conv.id, body=f"Internal note from {user.email}: {data.note.strip()}"))
    await db.commit()
    await notify(conv, old)
    return {"assignee": target.email}

@router.post("/{conv_id}/status")
async def change_status(data: NewStatus, conv: Conversation = Depends(allowed),
                        user: User = Depends(current_user), db=Depends(get_db)):
    await lock(db, conv)
    before = conv.status
    if before != data.status:
        conv.status = data.status
        label = {"resolved": "resolved", "pending": "marked pending",
                 "open": "reopened" if before == "resolved" else "marked open"}[data.status]
        db.add(Event(conversation_id=conv.id, body=f"{user.email} {label} this"))
    await db.commit()
    await notify(conv)
    if data.status == "resolved":
        await queue_transcript(conv.id)
    await drain(db)  # capacity freed, or a reopened chat needs an agent
    return {"status": data.status}
