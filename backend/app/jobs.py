"""Transcript email. Run the worker with: arq app.jobs.Worker"""
import asyncio
import logging
import smtplib
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from arq import Retry, create_pool, cron
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from .core import Session, cfg
from .models import Conversation, Message, Transcript

_pool = None

async def queue_transcript(conv_id):
    global _pool
    try:
        _pool = _pool or await create_pool(RedisSettings.from_dsn(cfg.redis_url))
        await _pool.enqueue_job("send_transcript", str(conv_id))
    except Exception:
        logging.exception("enqueue failed; the worker sweep will pick it up")

def email_of(conv: Conversation):
    return next((a["value"] for a in conv.answers if a["type"] == "email"), None)

def deliver(msg: EmailMessage):
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as smtp:
        smtp.send_message(msg)

async def send_transcript(ctx, conv_id: str):
    cid = uuid.UUID(conv_id)
    async with Session() as db:
        conv = await db.get(Conversation, cid)
        if not conv or conv.status != "resolved" or not email_of(conv):
            return "skipped"
        await db.execute(insert(Transcript).values(conversation_id=cid).on_conflict_do_nothing())
        await db.commit()
        row = await db.scalar(select(Transcript).where(Transcript.conversation_id == cid)
                              .with_for_update(skip_locked=True))
        if not row or row.sent_at:
            return "already handled"
        messages = await db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.seq))
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = "support@example.com", email_of(conv), "Your chat transcript"
        msg.set_content("\n".join(f"{'You' if m.sender == 'visitor' else 'Support'}: {m.body}" for m in messages))
        try:
            await asyncio.to_thread(deliver, msg)
        except (OSError, smtplib.SMTPException):
            raise Retry(defer=ctx.get("job_try", 1) * 10)
        row.sent_at = datetime.now(timezone.utc)
        await db.commit()
        return "sent"

async def sweep(ctx):
    """Catches jobs lost while Redis or SMTP was down."""
    async with Session() as db:
        rows = await db.scalars(select(Conversation)
            .outerjoin(Transcript, Transcript.conversation_id == Conversation.id)
            .where(Conversation.status == "resolved", Transcript.sent_at.is_(None),
                   Conversation.answers.contains([{"type": "email"}])).limit(100))
        for conv in rows:
            await ctx["redis"].enqueue_job("send_transcript", str(conv.id))

class Worker:
    functions = [send_transcript]
    cron_jobs = [cron(sweep, second=0)]
    redis_settings = RedisSettings.from_dsn(cfg.redis_url)
    max_tries = 5
