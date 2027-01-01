import asyncio
import uuid
import bcrypt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from .deps import admin, get_db
from .models import Access, Conversation, Inbox, User
from .services import can_access, drain, publish

router = APIRouter(prefix="/api/agents")

class AgentUpdate(BaseModel):
    active: bool
    all_inboxes: bool
    inbox_ids: list[uuid.UUID] = Field(max_length=200)
    password: str | None = Field(None, min_length=8, max_length=72)

async def get_agent(agent_id: uuid.UUID, _=Depends(admin), db=Depends(get_db)) -> User:
    user = await db.get(User, agent_id)
    if not user or user.role != "agent":
        raise HTTPException(404, "agent not found")
    return user

async def release(db, agent: User, remove: bool = False):
    """Requeue chats the agent may no longer handle."""
    rows = (await db.scalars(select(Conversation).where(
        Conversation.assignee_id == agent.id, Conversation.status != "resolved"))).all()
    for conv in rows:
        if remove or not await can_access(db, agent, conv.inbox_id):
            conv.assignee_id = None

@router.get("")
async def list_agents(_=Depends(admin), db=Depends(get_db)):
    access: dict = {}
    for row in await db.scalars(select(Access)):
        access.setdefault(row.user_id, []).append(row.inbox_id)
    rows = await db.scalars(select(User).where(User.role == "agent").order_by(User.email))
    return [{"id": u.id, "email": u.email, "active": u.active, "status": u.status,
             "all_inboxes": u.all_inboxes, "inbox_ids": access.get(u.id, [])} for u in rows]

@router.patch("/{agent_id}")
async def edit_agent(data: AgentUpdate, agent: User = Depends(get_agent), db=Depends(get_db)):
    agent.active, agent.all_inboxes = data.active, data.all_inboxes
    if data.password:
        hashed = await asyncio.to_thread(bcrypt.hashpw, data.password.encode(), bcrypt.gensalt())
        agent.password_hash = hashed.decode()
    await db.execute(delete(Access).where(Access.user_id == agent.id))
    valid = await db.scalars(select(Inbox.id).where(Inbox.id.in_(data.inbox_ids)))
    db.add_all(Access(user_id=agent.id, inbox_id=i) for i in valid)
    await db.flush()
    if not agent.active:
        agent.status = "offline"
    await release(db, agent, remove=not agent.active)
    await db.commit()
    await publish([f"agent:{agent.id}"], {"type": "revoke"})
    await drain(db)
    return {"ok": True}

@router.delete("/{agent_id}", status_code=204)
async def delete_agent(agent: User = Depends(get_agent), db=Depends(get_db)):
    agent_id = agent.id
    await db.execute(update(Conversation).where(Conversation.assignee_id == agent_id).values(assignee_id=None))
    await db.delete(agent)
    await db.commit()
    await publish([f"agent:{agent_id}"], {"type": "revoke"})
    await drain(db)
