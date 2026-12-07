from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.common import Name


class ApiKeyCreate(BaseModel):
    name: Name


class ApiKeyRead(BaseModel):
    """Never contains the raw key or its hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    key_prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyRead):
    """Returned once, at creation. The raw key cannot be retrieved again."""

    key: str
