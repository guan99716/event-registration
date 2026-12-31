from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from typing import Literal
from app.schemas.event import EventCreate, EventResponse, EventUpdate, RegistrationResponse
from app.dependencies import require_admin, get_current_user, get_event_or_404
from app.database import get_db
from app.models import User, Event, Registration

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


@event_router.get("/{event_id}", response_model=EventResponse)
def get_event(
    event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    event = get_event_or_404(event_id, db)
    if event.status == "draft" and user.role != "admin":
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@event_router.get("", response_model=list[EventResponse])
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
    event = get_event_or_404(event_id, db)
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
    event = get_event_or_404(event_id, db)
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
    event = get_event_or_404(event_id, db)
    if event.status == "cancelled":
        raise HTTPException(status_code=409, detail="Event already cancelled")
    event.status = "cancelled"
    db.commit()
    return event


@event_router.post(
    "/{event_id}/registrations",
    status_code=201,
    response_model=RegistrationResponse,
)
def register_event(
    event_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    event = get_event_or_404(event_id, db)
    # user can't register draft event
    if user.role != "admin" and event.status == "draft":
        raise HTTPException(status_code=404, detail="Event not found")
    # user and admin can only register published events
    if event.status != "published":
        raise HTTPException(
            status_code=409, detail="Only published events can be registered"
        )
    # user can't register twice
    registration = db.execute(
        select(Registration).where(
            Registration.event_id == event_id, Registration.user_id == user.id
        )
    ).scalar_one_or_none()
    if registration:
        raise HTTPException(status_code=409, detail="Already registered")
    # conditional update
    result = db.execute(
        update(Event)
        .where(Event.id == event_id, Event.registered_count < Event.capacity)
        .values(registered_count=Event.registered_count + 1)
    )
    if result.rowcount == 1:
        status = "confirmed"
    elif result.rowcount == 0:
        status = "waitlisted"
    db.add(Registration(user_id=user.id, event_id=event_id, status=status))
    db.commit()
