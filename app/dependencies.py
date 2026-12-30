from fastapi import HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
import jwt

from app.models.user import User
from app.models.event import Event
from app.database import get_db
from app.services.auth import decode_access_token

bearer_auth = HTTPBearer()


def get_current_user(
    auth: HTTPAuthorizationCredentials = Depends(bearer_auth),
    db: Session = Depends(get_db),
) -> User:
    # use Depencds(bearer_auth) to get bearer token (i.e. access token)
    # payload should contains sub and exp
    try:
        payload = decode_access_token(auth.credentials)
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    sub = payload["sub"]

    # user_id should be integer
    try:
        user_id = int(sub)
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid user id")

    # query the user table to find user data, where User.id == user_id
    stmt = select(User).where(User.id == user_id)
    user = db.execute(stmt).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid user id")

    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role == "admin":
        return user
    else:
        raise HTTPException(status_code=403, detail="Forbidden")


def get_event_or_404(event_id: int, db: Session) -> Event:
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return event
