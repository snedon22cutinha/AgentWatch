from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.schemas.common import Name, OptionalText


class ProjectCreate(BaseModel):
    name: Name
    description: OptionalText | None = None
    is_demo: bool = False  # labels generated sample data; cannot be changed later


class ProjectUpdate(BaseModel):
    name: Name | None = None
    description: OptionalText | None = None
    retention_days: Annotated[int, Field(ge=1, le=3650, strict=True)] | None = None

    @model_validator(mode="after")
    def _name_not_null(self) -> ProjectUpdate:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    is_demo: bool
    retention_days: int | None  # null = telemetry is kept forever
    role: Literal["owner", "viewer"]  # the requesting user's role
    created_at: datetime
    updated_at: datetime


class MemberAdd(BaseModel):
    email: EmailStr


class MemberRead(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str | None
    added_at: datetime
