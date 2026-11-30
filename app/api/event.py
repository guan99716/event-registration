from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.schemas.event import EventCreate
from app.dependencies import require_admin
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
