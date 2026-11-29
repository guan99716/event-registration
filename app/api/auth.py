from fastapi import APIRouter, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
from pwdlib import PasswordHash
from datetime import datetime, timezone, timedelta

from app.schemas.user import UserCreate, UserLogin
from app.schemas.auth import RefreshTokenRequest
from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.database import get_db
from app.dependencies import get_current_user
from app.services.auth import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)

auth_router = APIRouter(prefix="/auth")
bearer_auth = HTTPBearer()

password_hash = PasswordHash.recommended()


# register
@auth_router.post("/register", status_code=201)
def register(user_data: UserCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    stmt = select(User).where(User.email == user_data.email)
    # email is unique, each email appears at most once
    existing_user = db.execute(stmt).scalar_one_or_none()
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")
    else:
        hashed_password = password_hash.hash(user_data.password)
        new_user = User(email=user_data.email, hashed_password=hashed_password)
        db.add(new_user)  # add to session
        db.commit()  # write into db
        return {"message": "Registration complete"}


# login
@auth_router.post("/login", status_code=200)
def login(user_data: UserLogin, db: Session = Depends(get_db)) -> dict[str, str]:
    stmt = select(User).where(User.email == user_data.email)
    user = db.execute(stmt).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    else:
        # if password valid, return access token, else raise error
        valid = password_hash.verify(user_data.password, user.hashed_password)
        if valid:
            access_token = create_access_token(user.id)
            refresh_token = generate_refresh_token()
            refresh_token_hashed = hash_refresh_token(refresh_token)
            # store refresh_token_hashed to database
            new_refresh_token_hashed = RefreshToken(
                user_id=user.id,
                token_hash=refresh_token_hashed,
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            )
            db.add(new_refresh_token_hashed)
            db.commit()
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
            }
        else:
            raise HTTPException(status_code=401, detail="Invalid email or password")


# logout
@auth_router.post("/logout", status_code=200)
def logout(data: RefreshTokenRequest, db: Session = Depends(get_db)):
    refresh_token_hashed = hash_refresh_token(data.refresh_token)
    stmt = (
        select(RefreshToken)
        .where(refresh_token_hashed == RefreshToken.token_hash)
        .with_for_update()
    )
    stored_token = db.execute(stmt).scalar_one_or_none()
    if not stored_token:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    elif (
        datetime.now(timezone.utc) >= stored_token.expires_at
        or stored_token.revoked_at is not None
    ):
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    else:
        stored_token.revoked_at = datetime.now(timezone.utc)
        db.commit()
        return {"message": "log out successful"}


# me
@auth_router.get("/me", status_code=200)
def get_me(user: User = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "role": user.role}


# refresh
@auth_router.post("/refresh", status_code=200)
def request_refresh_token(data: RefreshTokenRequest, db: Session = Depends(get_db)):
    refresh_token_hashed = hash_refresh_token(data.refresh_token)
    stmt = (
        select(RefreshToken)
        .where(refresh_token_hashed == RefreshToken.token_hash)
        .with_for_update()
    )
    stored_token = db.execute(stmt).scalar_one_or_none()
    if not stored_token:
        raise HTTPException(status_code=401, detail="Invalid fresh token")
    else:
        if (
            stored_token.expires_at <= datetime.now(timezone.utc)
            or stored_token.revoked_at is not None
        ):
            raise HTTPException(status_code=401, detail="Invalid fresh token")
        else:
            # generate new access and refresh tokens
            access_token = create_access_token(stored_token.user_id)
            refresh_token = generate_refresh_token()
            refresh_token_hashed = hash_refresh_token(refresh_token)
            stored_token.revoked_at = datetime.now(timezone.utc)
            new_token = RefreshToken(
                user_id=stored_token.user_id,
                token_hash=refresh_token_hashed,
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            )
            db.add(new_token)
            db.commit()

            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
            }
