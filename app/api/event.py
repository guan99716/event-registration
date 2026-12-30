from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select
from typing import Literal
from app.schemas.event import EventCreate, EventResponse, EventUpdate
from app.dependencies import require_admin, get_current_user
from app.database import get_db
from app.models import User, Event

event_router = APIRouter(prefix="/events")


@event_router.post("", status_code=201)
def create_event(
    data: EventCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    event = Event(
        title=data.title,
        description=data.description,
        location=data.location,
        start_at=data.start_at,
        end_at=data.end_at,
        capacity=data.capacity,
        created_by=admin.id,
    )
    db.add(event)
    db.commit()
    return {"id": event.id}


@event_router.get("/{event_id}", status_code=200, response_model=EventResponse)
def get_event(
    event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    # look up event by event_id in database
    stmt = select(Event).where(Event.id == event_id)
    event = db.execute(stmt).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status == "draft" and user.role != "admin":
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@event_router.get("", status_code=200, response_model=list[EventResponse])
def list_events(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Literal["draft", "published", "cancelled"] | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # user can see all events except draft
    stmt = select(Event)
    if status:
        stmt = stmt.where(Event.status == status)
    if user.role != "admin":
        stmt = stmt.where(Event.status != "draft")
    stmt = stmt.order_by(Event.start_at, Event.id).limit(limit).offset(offset)
    events = db.execute(stmt).scalars().all()
    return events


@event_router.patch("/{event_id}", response_model=EventResponse)
def update_event(
    event_id: int,
    data: EventUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(Event).where(Event.id == event_id)
    event = db.execute(stmt).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status == "cancelled":
        raise HTTPException(
            status_code=409, detail="Cancelled events cannot be modified"
        )
    updates = data.model_dump(exclude_unset=True)
    # updated capacity should not smaller than current registered count
    if "capacity" in updates and updates["capacity"] < event.registered_count:
        raise HTTPException(
            status_code=409, detail="Capacity cannot be less than registered count"
        )
    new_start = updates.get("start_at", event.start_at)
    new_end = updates.get("end_at", event.end_at)
    if new_end <= new_start:
        raise HTTPException(
            status_code=422, detail="end_at must be later than start_at"
        )
    for key, value in updates.items():
        setattr(event, key, value)
    db.commit()
    return event


@event_router.post("/{event_id}/publish", response_model=EventResponse)
def publish_event(
    event_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    stmt = select(Event).where(Event.id == event_id)
    event = db.execute(stmt).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status != "draft":
        raise HTTPException(
            status_code=409, detail="Only draft events can be published"
        )
    event.status = "published"
    db.commit()
    return event


@event_router.post("/{event_id}/cancel", response_model=EventResponse)
def cancel_event(
    event_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    stmt = select(Event).where(Event.id == event_id)
    event = db.execute(stmt).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status == "cancelled":
        raise HTTPException(status_code=409, detail="Event already cancelled")
    event.status = "cancelled"
    db.commit()
    return event
