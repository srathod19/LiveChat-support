import asyncio
import bcrypt
from sqlalchemy import select
from .core import Session, cfg
from .models import Inbox, User

async def main():
    async with Session() as db:
        if not await db.scalar(select(User.id).where(User.role == "admin")):
            hashed = bcrypt.hashpw(cfg.admin_password.encode(), bcrypt.gensalt()).decode()
            db.add(User(email=cfg.admin_email.lower(), password_hash=hashed, role="admin"))
            await db.commit()
        if not await db.scalar(select(Inbox.id).where(Inbox.widget_key == "demo-public-key")):
            db.add(Inbox(name="Demo shop", website_url="http://localhost:8080", widget_key="demo-public-key",
                         allowed_origins=["http://localhost:8080"], form_enabled=True, form_fields=[
                {"id": "name", "label": "Name", "type": "text", "required": True, "options": []},
                {"id": "email", "label": "Email", "type": "email", "required": True, "options": []}]))
            await db.commit()

if __name__ == "__main__":
    asyncio.run(main())
