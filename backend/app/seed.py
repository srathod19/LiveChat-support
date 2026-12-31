import asyncio
import bcrypt
from sqlalchemy import select
from .core import Session, cfg
from .models import User

async def main():
    async with Session() as db:
        if not await db.scalar(select(User.id).where(User.role == "admin")):
            hashed = bcrypt.hashpw(cfg.admin_password.encode(), bcrypt.gensalt()).decode()
            db.add(User(email=cfg.admin_email.lower(), password_hash=hashed, role="admin"))
            await db.commit()

asyncio.run(main())
