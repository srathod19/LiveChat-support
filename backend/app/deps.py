import uuid
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .core import Session, read_token
from .models import User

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
