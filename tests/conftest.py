import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from pwdlib import PasswordHash
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from datetime import datetime, timedelta, timezone
from app.database import engine
from app.models.user import User
from app.config import settings
from app.main import app

client = TestClient(app)
engine = create_engine(settings.database_url)
password_hash = PasswordHash.recommended()


@pytest.fixture(autouse=True)
def clean_test_db():
    assert engine.url.database == "event_test_db"

    with Session(engine) as db:
        db.execute(
            text(
                "TRUNCATE TABLE users, events, registrations, "
                "refresh_tokens RESTART IDENTITY CASCADE"
            )
        )
        db.commit()


@pytest.fixture
def admin_headers():
    # 1. create the admin user
    password = "Test123456!"
    admin = User(
        id=123,
        email="admin@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # 2. log in and get the access token
    user_data = {"email": "admin@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    access_token = response.json()["access_token"]
    return {"Authorization": f"Bearer {access_token}"}


@pytest.fixture
def user_headers():
    # 1. create the regular user
    password = "Test123456!"
    user = User(
        id=456,
        email="user@example.com",
        hashed_password=password_hash.hash(password),
        role="user",
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
    # 2. log in and get the access token
    user_data = {"email": "user@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    access_token = response.json()["access_token"]
    return {"Authorization": f"Bearer {access_token}"}


@pytest.fixture
def event_data():
    return {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
