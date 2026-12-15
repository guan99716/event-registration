from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import jwt
from app.models.user import User
from app.models.event import Event
from app.main import app
from app.config import settings
from pwdlib import PasswordHash


client = TestClient(app)
engine = create_engine(settings.database_url)
password_hash = PasswordHash.recommended()

# create event
def test_create_event_success():
    # create an admin account
    password = "Test123456!"
    admin = User(
        id=123,
        email="valid-email@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # log in and obtain an access token
    user_data = {"email": "valid-email@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # send valid event data to POST /events with the access token
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=event_data, headers=headers)
    assert response.status_code == 201
    assert "id" in response.json()
    event_id = response.json()["id"]
    with Session(engine) as db:
        stmt = select(Event).where(Event.id == event_id)
        event = db.execute(stmt).scalar_one_or_none()
        assert event is not None
        assert event.title == event_data["title"]
        assert event.description == event_data["description"]
        assert event.location == event_data["location"]
        assert event.start_at == datetime.fromisoformat(event_data["start_at"])
        assert event.end_at == datetime.fromisoformat(event_data["end_at"])
        assert event.capacity == event_data["capacity"]
        assert event.created_by == 123
        assert event.registered_count == 0
        assert event.status == "draft"


def test_create_event_forbidden():
    # register
    user_data = {"email": "valid-email@example.com", "password": "Test123456!"}
    response = client.post("/auth/register", json=user_data)
    assert response.status_code == 201
    # login and obtain an access token
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # send valid event data to POST /events with the access token
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=event_data, headers=headers)
    assert response.status_code == 403
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_invalid_token():
    headers = {"Authorization": "Bearer invalid-token"}
    event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=event_data, headers=headers)
    assert response.status_code == 401
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_without_token():
    event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=event_data)
    assert response.status_code == 401
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_expired_token():
    # create an admin account
    password = "Test123456!"
    admin = User(
        id=123,
        email="valid-email@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # create event with expired access token
    event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    payload = {
        "sub": str(123),
        "exp": datetime.now(timezone.utc) - timedelta(minutes=15),
    }
    expired_token = jwt.encode(
        payload=payload, key=settings.jwt_secret_key, algorithm="HS256"
    )
    headers = {"Authorization": f"Bearer {expired_token}"}
    response = client.post("/events", json=event_data, headers=headers)
    assert response.status_code == 401
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_invalid_capacity():
    # create an admin account
    password = "Test123456!"
    admin = User(
        id=123,
        email="valid-email@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # log in and obtain an access token
    user_data = {"email": "valid-email@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # send valid event data to POST /events with the access token
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    # set capacity to 0
    invalid_event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "capacity": 0,
    }
    response = client.post("/events", json=invalid_event_data, headers=headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_invalid_time_order():
    # create an admin account
    password = "Test123456!"
    admin = User(
        id=123,
        email="valid-email@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # log in and obtain an access token
    user_data = {"email": "valid-email@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # send valid event data to POST /events with the access token
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    # set end_at earlier than start_at
    invalid_event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": datetime.now(timezone.utc).isoformat(),
        "end_at": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=invalid_event_data, headers=headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_without_timezone():
    # create an admin account
    password = "Test123456!"
    admin = User(
        id=123,
        email="valid-email@example.com",
        hashed_password=password_hash.hash(password),
        role="admin",
    )
    with Session(engine) as db:
        db.add(admin)
        db.commit()
    # log in and obtain an access token
    user_data = {"email": "valid-email@example.com", "password": password}
    response = client.post("/auth/login", json=user_data)
    assert response.status_code == 200
    # send valid event data to POST /events with the access token
    access_token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    # set start_at without timezone information
    invalid_event_data = {
        "title": "test_title",
        "description": "test_desc",
        "location": "test_location",
        "start_at": (datetime.now() - timedelta(days=7)).isoformat(),
        "end_at": datetime.now(timezone.utc).isoformat(),
        "capacity": 100,
    }
    response = client.post("/events", json=invalid_event_data, headers=headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None  
