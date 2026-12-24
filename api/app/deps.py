from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from .db import get_pool
from .security import decode_token

_bearer = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    id: int
    username: str
    role: str


async def user_from_token(token) -> CurrentUser | None:
    """None for a bad or expired token, and for an account that was switched off after it signed in. The role
    comes from the database too, so a change counts at once. With Postgres down this raises: that is a server
    error, not a reason to sign everyone out."""
    try:
        user_id = int(decode_token(token)["sub"])
    except Exception:
        return None
    row = await get_pool().fetchrow("SELECT id, username, role FROM users WHERE id = $1 AND is_active", user_id)
    return CurrentUser(**row) if row else None


async def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if creds is None:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    user = await user_from_token(creds.credentials)
    if user is None:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_role(*roles: str):
    async def dep(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(403, "Insufficient role")
        return user
    return dep


analyst_or_admin = require_role("analyst", "admin")
admin_only = require_role("admin")
