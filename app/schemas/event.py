from pydantic import (
    BaseModel,
    Field,
    AwareDatetime,
    model_validator,
    ConfigDict,
    field_validator,
)
from typing import Self


class EventCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    location: str = Field(min_length=1, max_length=200)
    start_at: AwareDatetime
    end_at: AwareDatetime
    capacity: int = Field(gt=0)

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.start_at >= self.end_at:
            raise ValueError("end_at must be later than start_at")
        return self


class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    capacity: int
    registered_count: int
    title: str
    location: str
    status: str
    description: str | None = None
    start_at: AwareDatetime
    end_at: AwareDatetime
    created_at: AwareDatetime


class EventUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    location: str | None = Field(default=None, min_length=1, max_length=200)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    capacity: int | None = Field(default=None, gt=0)

    # should not send the data like {"capacity": null}
    @field_validator("title", "location", "start_at", "end_at", "capacity")
    @classmethod
    def not_null(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        return value

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if (
            self.start_at is not None
            and self.end_at is not None
            and self.start_at >= self.end_at
        ):
            raise ValueError("end_at must be later than start_at")
        return self


class RegistrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    event_id: int
    status: str
    created_at: AwareDatetime
    cancelled_at: AwareDatetime | None
