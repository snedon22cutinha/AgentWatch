from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.common import Name, OptionalText


class ProjectCreate(BaseModel):
    name: Name
    description: OptionalText | None = None


class ProjectUpdate(BaseModel):
    name: Name | None = None
    description: OptionalText | None = None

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
    created_at: datetime
    updated_at: datetime
