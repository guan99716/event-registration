from fastapi.testclient import TestClient
import pytest
import jwt
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.main import app
from app.services.auth import (
    create_access_token,
    decode_access_token,
    hash_refresh_token,
)
from app.config import settings
from app.models.refresh_token import RefreshToken
from app.models.user import User

client = TestClient(app)
engine = create_engine(settings.database_url)


# register
def test_register_success():
    data = {"email": "test@example.com", "password": "Test123456!"}

    response = client.post("/auth/register", json=data)

    assert response.status_code == 201
    assert "password" not in response.json()


def test_register_invalid_email():
    data = {"email": "invalid-email", "password": "Test123456!"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 422


def test_register_duplicate_email():
    data = {"email": "duplicate@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 201
    response = client.post("/auth/register", json=data)
    assert response.status_code == 409


# login
def test_login_success():
    # register a valid account first
    user_data = {"email": "valid-email@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=user_data)
    assert response.status_code == 201
    # use this data to login, and it is expected to login successfully
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # login data: "access_token", "refresh_token", "token_type"
    token_data = response.json()
    # access token
    assert "access_token" in token_data
    assert isinstance(token_data["access_token"], str)
    assert token_data["access_token"] != ""
    # refresh_token
    assert "refresh_token" in token_data
    assert token_data["token_type"] == "bearer"
    assert isinstance(token_data["refresh_token"], str)
    assert token_data["refresh_token"] != ""
    # check refresh is stored in database
    with Session(engine) as db:
        stmt = select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(token_data["refresh_token"])
        )
        stored_token = db.execute(stmt).scalar_one_or_none()
        # get user_id
        stmt = select(User).where(User.email == user_data["email"])
        user = db.execute(stmt).scalar_one_or_none()
        assert stored_token is not None
        assert stored_token.user_id == user.id


def test_login_wrong_password():
    data = {"email": "valid-email@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 201
    wrong_data = {"email": "valid-email@example.com", "password": "wrong-password"}
    response = client.post("/auth/login", json=wrong_data)
    assert response.status_code == 401


def test_login_nonexistent_user():
    nonexistent_data = {
        "email": "nonexistent-email@example.com",
        "password": "password",
    }
    response = client.post("/auth/login", json=nonexistent_data)
    assert response.status_code == 401


# logout
def test_logout_success():
    # register
    user_data = {"email": "valid-email@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=user_data)
    assert response.status_code == 201
    # login
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # get refresh token
    refresh_token = response.json()["refresh_token"]
    token_data = {"refresh_token": refresh_token}
    # logout
    response = client.post("/auth/logout", json=token_data)
    assert response.status_code == 200
    # check refresh_token is revoked
    with Session(engine) as db:
        refresh_token_hashed = hash_refresh_token(refresh_token)
        stmt = select(RefreshToken).where(
            RefreshToken.token_hash == refresh_token_hashed
        )
        token = db.execute(stmt).scalar_one_or_none()
        assert token is not None
        assert token.revoked_at is not None
    # logout again
    response = client.post("/auth/logout", json=token_data)
    assert response.status_code == 401
    # refresh
    response = client.post("/auth/refresh", json=token_data)
    assert response.status_code == 401


def test_logout_invalid():
    token_data = {"refresh_token": "this_is_an_invalid_refresh_token"}
    response = client.post("/auth/logout", json=token_data)
    assert response.status_code == 401


def test_logout_expired():
    refresh_token = "this_is_a_test_refresh_token"
    refresh_token_hashed = hash_refresh_token(refresh_token)
    with Session(engine) as db:
        user = User(id=123, email="valid-email@example.com", hashed_password="abcdefg")
        test_token = RefreshToken(
            user_id=123,
            token_hash=refresh_token_hashed,
            expires_at=datetime.now(timezone.utc) - timedelta(days=7),
        )
        db.add(user)
        db.flush()
        db.add(test_token)
        db.commit()
    token_data = {"refresh_token": refresh_token}
    response = client.post("/auth/logout", json=token_data)
    assert response.status_code == 401


# decode access token
def test_decode_access_token():
    access_token = create_access_token(123)
    decoded_payload = decode_access_token(access_token)
    assert decoded_payload["sub"] == "123"


def test_decode_invalid_token():
    payload = {
        "sub": str(123),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
    }
    wrong_key = "this-is-a-different-test-secret-key-12345"
    invalid_token = jwt.encode(payload=payload, key=wrong_key, algorithm="HS256")
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(invalid_token)


def test_decode_expired_token():
    payload = {
        "sub": str(123),
        "exp": datetime.now(timezone.utc) - timedelta(minutes=15),
    }
    token = jwt.encode(payload=payload, key=settings.jwt_secret_key, algorithm="HS256")
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


# refresh token success
def test_refresh_token_success():
    # register
    user_data = {"email": "valid-email@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=user_data)
    assert response.status_code == 201
    # login
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # get refresh token
    old_refresh_token = response.json()["refresh_token"]
    token_data = {"refresh_token": old_refresh_token}
    # get new tokens
    response = client.post("/auth/refresh", json=token_data)
    assert response.status_code == 200
    new_token_data = response.json()
    new_refresh_token = new_token_data["refresh_token"]
    new_access_token = new_token_data["access_token"]
    assert new_token_data["token_type"] == "bearer"
    assert isinstance(new_refresh_token, str)
    assert new_refresh_token != ""
    assert isinstance(new_access_token, str)
    assert new_access_token != ""
    # differ from the older one
    assert new_refresh_token != old_refresh_token

    # query by token_hash
    new_refresh_token_hashed = hash_refresh_token(new_refresh_token)
    old_refresh_token_hashed = hash_refresh_token(old_refresh_token)

    with Session(engine) as db:
        # check old refresh token is revoked in database
        stmt1 = select(RefreshToken).where(
            old_refresh_token_hashed == RefreshToken.token_hash
        )
        stored_token_old = db.execute(stmt1).scalar_one_or_none()
        assert stored_token_old is not None
        assert stored_token_old.revoked_at is not None

        # check new refresh token is in the database, and is not revoked
        stmt2 = select(RefreshToken).where(
            new_refresh_token_hashed == RefreshToken.token_hash
        )
        stored_token_new = db.execute(stmt2).scalar_one_or_none()
        assert stored_token_new is not None
        assert stored_token_new.revoked_at is None
        # check user_id is the same
        assert stored_token_new.user_id == stored_token_old.user_id


# refresh token invalid
def test_refresh_token_invalid():
    token_data = {"refresh_token": "this_is_an_invalid_refresh_token"}
    response = client.post("/auth/refresh", json=token_data)
    assert response.status_code == 401


# expired
def test_refresh_token_expired():
    refresh_token = "this_is_a_test_refresh_token"
    refresh_token_hashed = hash_refresh_token(refresh_token)
    with Session(engine) as db:
        user = User(id=123, email="valid-email@example.com", hashed_password="abcdefg")
        test_token = RefreshToken(
            user_id=123,
            token_hash=refresh_token_hashed,
            expires_at=datetime.now(timezone.utc) - timedelta(days=7),
        )
        db.add(user)
        db.flush()
        db.add(test_token)
        db.commit()
    token_data = {"refresh_token": refresh_token}
    response = client.post("/auth/refresh", json=token_data)
    assert response.status_code == 401


# haven't expired, but revoked
def test_refresh_token_revoked():
    refresh_token = "this_is_a_test_refresh_token"
    refresh_token_hashed = hash_refresh_token(refresh_token)
    with Session(engine) as db:
        user = User(id=123, email="valid-email@example.com", hashed_password="abcdefg")
        test_token = RefreshToken(
            user_id=123,
            token_hash=refresh_token_hashed,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            revoked_at=datetime.now(timezone.utc),
        )
        db.add(user)
        db.flush()
        db.add(test_token)
        db.commit()
    token_data = {"refresh_token": refresh_token}
    response = client.post("/auth/refresh", json=token_data)
    assert response.status_code == 401


def test_refresh_token_concurrent():
    # register a user nad login
    data = {"email": "test@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 201
    # login and get refresh token
    response = client.post("/auth/login", json=data)
    assert response.status_code == 200
    refresh_token = response.json()["refresh_token"]
    token_data = {"refresh_token": refresh_token}
    barrier = Barrier(2, timeout=5)

    def task():
        barrier.wait()
        return client.post("/auth/refresh", json=token_data)

    with ThreadPoolExecutor(max_workers=2) as executor:
        future1 = executor.submit(task)
        future2 = executor.submit(task)
        response1 = future1.result()
        response2 = future2.result()
        # one of them would succeed
        assert (response1.status_code == 200 and response2.status_code == 401) or (
            response2.status_code == 200 and response1.status_code == 401
        )

    old_token = refresh_token
    if response1.status_code == 200:
        new_token = response1.json()["refresh_token"]
    elif response2.status_code == 200:
        new_token = response2.json()["refresh_token"]
    with Session(engine) as db:
        # check there are only 2 records
        tokens = db.execute(select(RefreshToken)).all()
        assert len(tokens) == 2
        old_token_hash = hash_refresh_token(old_token)
        new_token_hash = hash_refresh_token(new_token)
        # check old token is revoked
        stmt1 = select(RefreshToken).where(RefreshToken.token_hash == old_token_hash)
        token1 = db.execute(stmt1).scalar_one_or_none()
        assert token1 is not None
        assert token1.revoked_at is not None
        # check new token is not revoked
        stmt2 = select(RefreshToken).where(RefreshToken.token_hash == new_token_hash)
        token2 = db.execute(stmt2).scalar_one_or_none()
        assert token2 is not None
        assert token2.revoked_at is None
        # check old and new tokens belong to the same user
        assert token1.user_id == token2.user_id


# me
def test_get_current_user_success():
    # register a user
    data = {"email": "test@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=data)
    assert response.status_code == 201
    # login and get access token
    response = client.post("/auth/login", json=data)
    assert response.status_code == 200
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 200
    # check email is correct
    assert response.json()["email"] == data["email"]
    # response doesn't contain hashed password
    assert "hashed_password" not in response.json()


def test_get_current_user_without_token():
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_get_current_user_invalid_token():
    headers = {"Authorization": "Bearer invalid-token"}
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 401
