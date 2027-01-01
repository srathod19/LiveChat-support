import time
import jwt
from pydantic_settings import BaseSettings
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

class Settings(BaseSettings):
    database_url: str
    redis_url: str
    jwt_secret: str
    admin_email: str
    admin_password: str
    max_open_chats: int = 200
    session_limit_per_min: int = 1500   # per IP; must allow 20 new chats/s
    login_limit_per_min: int = 100      # per IP; failed logins lock after 5
    smtp_host: str = "mailpit"
    smtp_port: int = 1025

cfg = Settings()
engine = create_async_engine(cfg.database_url, pool_size=10, max_overflow=10)
Session = async_sessionmaker(engine, expire_on_commit=False)
redis = Redis.from_url(cfg.redis_url, decode_responses=True, max_connections=20000)

def make_token(sub, kind: str, hours: int = 12) -> str:
    return jwt.encode({"sub": str(sub), "kind": kind, "exp": int(time.time()) + hours * 3600},
                      cfg.jwt_secret, algorithm="HS256")

def read_token(token: str, kind: str) -> str:
    data = jwt.decode(token, cfg.jwt_secret, algorithms=["HS256"])
    if data["kind"] != kind:
        raise jwt.InvalidTokenError("wrong token kind")
    return data["sub"]

async def over_limit(key: str, limit: int, window: int) -> bool:
    async with redis.pipeline() as p:
        p.incr(key)
        p.expire(key, window, nx=True)
        count, _ = await p.execute()
    return count > limit
