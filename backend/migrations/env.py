import asyncio
from alembic import context
from app.core import engine
from app.models import Base

def run(conn):
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()

async def main():
    async with engine.connect() as conn:
        await conn.run_sync(run)

asyncio.run(main())
