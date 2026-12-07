from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import Name, OptionalText


class AgentCreate(BaseModel):
    name: Name
    description: OptionalText | None = None
    framework: str | None = Field(default=None, max_length=80)
    version: str | None = Field(default=None, max_length=80)
    attributes: dict[str, Any] = Field(default_factory=dict)


class AgentUpdate(BaseModel):
    name: Name | None = None
    description: OptionalText | None = None
    framework: str | None = Field(default=None, max_length=80)
    version: str | None = Field(default=None, max_length=80)
    is_active: bool | None = None
    attributes: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _non_nullable(self) -> AgentUpdate:
        for field in ("name", "is_active", "attributes"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AgentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None
    framework: str | None
    version: str | None
    is_active: bool
    attributes: dict[str, Any]
    created_at: datetime
    updated_at: datetime
