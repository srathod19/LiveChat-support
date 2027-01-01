import re
import uuid
from typing import Literal
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from .deps import admin, current_user, get_db
from .models import Inbox, User

router = APIRouter()
EMAIL = r"[^@\s]+@[^@\s]+\.[^@\s]+"
PHONE = r"\+?[0-9 ()-]{6,20}"

class FormField(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    label: str = Field(min_length=1, max_length=100)
    type: Literal["text", "email", "phone", "dropdown", "textarea"]
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def dropdown_has_options(self):
        if self.type == "dropdown" and not self.options:
            raise ValueError("dropdown needs options")
        return self

class InboxSettings(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    website_url: str = Field("", max_length=300)
    allowed_origins: list[str] = Field(max_length=20)
    greeting: str = Field(max_length=200)
    theme_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    enabled: bool
    auto_assign: bool
    form_enabled: bool
    form_fields: list[FormField] = Field(max_length=20)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({f.id for f in self.form_fields}) != len(self.form_fields):
            raise ValueError("field ids must be unique")
        return self

def inbox_out(i: Inbox) -> dict:
    return {"id": i.id, "widget_key": i.widget_key,
            **{k: getattr(i, k) for k in InboxSettings.model_fields}}

def check_answers(inbox: Inbox, answers: dict[str, str]) -> list[dict]:
    """Validate against the current form; returns what staff will see."""
    fields = inbox.form_fields if inbox.form_enabled else []
    if set(answers) - {f["id"] for f in fields}:
        raise HTTPException(422, "unknown field")
    out = []
    for f in fields:
        value, label = answers.get(f["id"], "").strip(), f["label"]
        if not value:
            if f["required"]:
                raise HTTPException(422, f"{label} is required")
            continue
        if (len(value) > 2000
                or f["type"] == "email" and not re.fullmatch(EMAIL, value)
                or f["type"] == "phone" and not re.fullmatch(PHONE, value)
                or f["type"] == "dropdown" and value not in f["options"]):
            raise HTTPException(422, f"{label} is invalid")
        out.append({"id": f["id"], "label": label, "type": f["type"], "value": value})
    return out

@router.put("/api/inboxes/{inbox_id}")
async def update_inbox(inbox_id: uuid.UUID, data: InboxSettings, _=Depends(admin), db=Depends(get_db)):
    inbox = await db.get(Inbox, inbox_id)
    if not inbox:
        raise HTTPException(404, "not found")
    for key, value in data.model_dump().items():
        setattr(inbox, key, value)
    inbox.allowed_origins = [o.strip().rstrip("/") for o in data.allowed_origins if o.strip()]
    await db.commit()
    return inbox_out(inbox)

@router.get("/api/widget/config")
async def widget_config(widget_key: str, origin: str = Header(""), db=Depends(get_db)):
    inbox = await db.scalar(select(Inbox).where(Inbox.widget_key == widget_key))
    if not inbox or not inbox.enabled or origin not in inbox.allowed_origins:
        raise HTTPException(403, "widget not allowed")
    return {"greeting": inbox.greeting, "theme_color": inbox.theme_color,
            "form_enabled": inbox.form_enabled, "fields": inbox.form_fields}

@router.get("/api/me")
async def me(user: User = Depends(current_user)):
    return {"email": user.email, "role": user.role, "status": user.status}
