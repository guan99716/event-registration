from fastapi.testclient import TestClient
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
def test_create_event_success(admin_headers, event_data):
    # send valid event data to POST /events with the access token
    response = client.post("/events", json=event_data, headers=admin_headers)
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


def test_create_event_forbidden(user_headers, event_data):
    response = client.post("/events", json=event_data, headers=user_headers)
    assert response.status_code == 403
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_invalid_token(event_data):
    headers = {"Authorization": "Bearer invalid-token"}
    response = client.post("/events", json=event_data, headers=headers)
    assert response.status_code == 401
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_without_token(event_data):
    response = client.post("/events", json=event_data)
    assert response.status_code == 401
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_expired_token(event_data):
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


def test_create_event_invalid_capacity(admin_headers, event_data):
    # send valid event data to POST /events with the access token
    # set capacity to 0
    event_data["capacity"] = 0
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_invalid_time_order(admin_headers, event_data):
    # send valid event data to POST /events with the access token
    # set end_at earlier than start_at
    event_data["end_at"] = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


def test_create_event_without_timezone(admin_headers, event_data):
    # set start_at without timezone information
    event_data["start_at"] = (datetime.now() - timedelta(days=7)).isoformat()
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 422
    with Session(engine) as db:
        stmt = select(Event)
        result = db.execute(stmt).scalar_one_or_none()
        assert result is None


# get event
def test_get_event_published_success(admin_headers, user_headers, event_data):
    # test every user (or admin) can get event that published
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    # change the event to "published"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        event.status = "published"
        db.commit()

    response = client.get(f"/events/{event_id}", headers=user_headers)
    assert response.status_code == 200
    assert response.json()["id"] == event_id
    assert response.json()["title"] == event_data["title"]


def test_get_event_not_found(user_headers):
    response = client.get("/events/999999", headers=user_headers)
    assert response.status_code == 404


def test_get_event_draft_hidden_from_user(admin_headers, user_headers, event_data):
    # check user can't see the event that is draft
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]

    response = client.get(f"/events/{event_id}", headers=user_headers)
    assert response.status_code == 404
    assert response.json()["detail"] == "Event not found"


def test_get_event_draft_visible_to_admin(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.get(f"/events/{event_id}", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["id"] == event_id
    assert response.json()["status"] == "draft"


# list events
def test_list_events_hides_drafts_from_user(admin_headers, user_headers, event_data):
    # create two events
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    published_id = response.json()["id"]

    # publish the second event
    with Session(engine) as db:
        event = db.get(Event, published_id)
        event.status = "published"
        db.commit()

    # list events by user
    response = client.get("/events", headers=user_headers)
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["id"] == published_id


def test_list_events_admin_sees_all(admin_headers, event_data):
    # create two events
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    draft_id = response.json()["id"]
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    published_id = response.json()["id"]
    # publish the second event
    with Session(engine) as db:
        event = db.get(Event, published_id)
        event.status = "published"
        db.commit()
    # list events by admin
    response = client.get("/events", headers=admin_headers)
    assert response.status_code == 200
    ids = [event["id"] for event in response.json()]
    events = response.json()
    assert len(events) == 2
    assert draft_id in ids
    assert published_id in ids


def test_list_events_sorted_by_start_at(admin_headers, event_data):
    # create two events, the first starts later than the second
    event_data["start_at"] = (
        datetime.now(timezone.utc) + timedelta(days=1)
    ).isoformat()
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    later_id = response.json()["id"]

    event_data["start_at"] = datetime.now(timezone.utc).isoformat()
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    earlier_id = response.json()["id"]

    # list events by admin
    response = client.get("/events", headers=admin_headers)
    assert response.status_code == 200
    ids = [event["id"] for event in response.json()]
    assert ids == [earlier_id, later_id]


def test_list_events_limit(admin_headers, event_data):
    # create three events
    for _ in range(3):
        response = client.post("/events", json=event_data, headers=admin_headers)
        assert response.status_code == 201
    # list events with limit
    response = client.get("/events?limit=2", headers=admin_headers)
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 2


def test_list_events_offset(admin_headers, event_data):
    # Assume there are A, B, and C, limit=2 & offset=2. We expect that the output is [C]
    ids = []
    for _ in range(3):
        response = client.post("/events", json=event_data, headers=admin_headers)
        assert response.status_code == 201
        ids.append(response.json()["id"])
    response = client.get("/events?limit=2&offset=2", headers=admin_headers)
    events = response.json()
    assert len(events) == 1
    assert events[0]["id"] == ids[-1]


def test_list_events_invalid_pagination(user_headers):
    response = client.get("/events?limit=0", headers=user_headers)
    assert response.status_code == 422
    response = client.get("/events?limit=101", headers=user_headers)
    assert response.status_code == 422
    response = client.get("/events?offset=-1", headers=user_headers)
    assert response.status_code == 422


def test_list_events_filter_by_status(admin_headers, event_data):
    # create two events
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    published_id = response.json()["id"]
    # publish the second event
    with Session(engine) as db:
        event = db.get(Event, published_id)
        event.status = "published"
        db.commit()
    response = client.get("/events?status=published", headers=admin_headers)
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["id"] == published_id


def test_list_events_user_filter_draft_returns_empty(
    user_headers, admin_headers, event_data
):
    # create a draft event
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201

    response = client.get("/events?status=draft", headers=user_headers)
    assert response.status_code == 200
    assert response.json() == []


# update event
def test_update_event_success(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.patch(
        f"/events/{event_id}", json={"title": "New title"}, headers=admin_headers
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New title"
    assert response.json()["location"] == event_data["location"]
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.title == "New title"
        assert event.location == event_data["location"]


def test_update_event_forbidden(admin_headers, user_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.patch(
        f"/events/{event_id}", json={"title": "New title"}, headers=user_headers
    )
    assert response.status_code == 403
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.title == event_data["title"]


def test_update_event_not_found(admin_headers):
    response = client.patch(
        "/events/999999", json={"title": "New title"}, headers=admin_headers
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Event not found"


def test_update_event_cancelled(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    with Session(engine) as db:
        event = db.get(Event, event_id)
        event.status = "cancelled"
        db.commit()
    response = client.patch(
        f"/events/{event_id}", json={"title": "New title"}, headers=admin_headers
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Cancelled events cannot be modified"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.title == event_data["title"]


def test_update_event_capacity_below_registered(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    with Session(engine) as db:
        event = db.get(Event, event_id)
        event.registered_count = 50
        db.commit()
    response = client.patch(
        f"/events/{event_id}", json={"capacity": 30}, headers=admin_headers
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Capacity cannot be less than registered count"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.capacity == event_data["capacity"]


def test_update_event_end_before_existing_start(admin_headers, event_data):
    # start_at = now, end_at = now + 7 days
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    # change end_at = now - 1 day
    end_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    response = client.patch(
        f"/events/{event_id}", json={"end_at": end_at}, headers=admin_headers
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "end_at must be later than start_at"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.end_at == datetime.fromisoformat(event_data["end_at"])


def test_update_event_null_field(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    # patch {"title": None}
    response = client.patch(
        f"/events/{event_id}", json={"title": None}, headers=admin_headers
    )
    assert response.status_code == 422
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.title == event_data["title"]
    # patch {"capacity": None}
    response = client.patch(
        f"/events/{event_id}", json={"capacity": None}, headers=admin_headers
    )
    assert response.status_code == 422
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.capacity == event_data["capacity"]


def test_create_event_blank_title(admin_headers, event_data):
    event_data["title"] = "   "
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 422
    with Session(engine) as db:
        event = db.execute(select(Event)).scalar_one_or_none()
        assert event is None


def test_update_event_blank_title(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.patch(
        f"/events/{event_id}", json={"title": "    "}, headers=admin_headers
    )
    assert response.status_code == 422
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.title == event_data["title"]


def test_update_event_unknown_field(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.patch(
        f"/events/{event_id}", json={"status": "cancelled"}, headers=admin_headers
    )
    assert response.status_code == 422
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "draft"


def test_update_event_clear_description(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.patch(
        f"/events/{event_id}", json={"description": None}, headers=admin_headers
    )
    assert response.status_code == 200
    assert response.json()["description"] is None
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.description is None


# publish
def test_publish_event_success(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/publish", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "published"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "published"


def test_publish_event_forbidden(admin_headers, user_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/publish", headers=user_headers)
    assert response.status_code == 403
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "draft"


def test_publish_event_not_found(admin_headers):
    response = client.post("/events/999999/publish", headers=admin_headers)
    assert response.status_code == 404
    assert response.json()["detail"] == "Event not found"


def test_publish_event_already_published(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/publish", headers=admin_headers)
    assert response.status_code == 200
    response = client.post(f"/events/{event_id}/publish", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["detail"] == "Only draft events can be published"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "published"


def test_publish_event_cancelled(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    with Session(engine) as db:
        event = db.get(Event, event_id)
        event.status = "cancelled"
        db.commit()
    response = client.post(f"/events/{event_id}/publish", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["detail"] == "Only draft events can be published"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "cancelled"


# cancel event
def test_cancel_event_draft_success(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/cancel", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "cancelled"


def test_cancel_event_published_success(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/publish", headers=admin_headers)
    assert response.status_code == 200
    response = client.post(f"/events/{event_id}/cancel", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "cancelled"


def test_cancel_event_forbidden(admin_headers, user_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/cancel", headers=user_headers)
    assert response.status_code == 403
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "draft"


def test_cancel_event_not_found(admin_headers):
    response = client.post("/events/999999/cancel", headers=admin_headers)
    assert response.status_code == 404
    assert response.json()["detail"] == "Event not found"


def test_cancel_event_already_cancelled(admin_headers, event_data):
    response = client.post("/events", json=event_data, headers=admin_headers)
    assert response.status_code == 201
    event_id = response.json()["id"]
    response = client.post(f"/events/{event_id}/cancel", headers=admin_headers)
    assert response.status_code == 200
    response = client.post(f"/events/{event_id}/cancel", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["detail"] == "Event already cancelled"
    with Session(engine) as db:
        event = db.get(Event, event_id)
        assert event.status == "cancelled"
