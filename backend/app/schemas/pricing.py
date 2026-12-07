from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, computed_field

# USD per 1,000,000 tokens (how providers publish prices). 8 decimal places of precision.
Price = Annotated[Decimal, Field(ge=0, le=Decimal("1000000"), max_digits=18, decimal_places=8)]
Slug = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1)]
MILLION = Decimal(1_000_000)


class PricingCreate(BaseModel):
    """A price for one provider+model. Prices are append-only: changing a price creates the
    next version (see ``effective_from``)."""

    provider: Annotated[Slug, Field(max_length=80)]
    model: Annotated[Slug, Field(max_length=160)]
    match_prefix: bool = Field(
        default=False,
        description="Opt in: apply to every model whose name starts with `model`.",
    )
    input_price_per_mtok: Price
    output_price_per_mtok: Price
    cached_input_price_per_mtok: Price | None = Field(
        default=None,
        description="Price of cached input tokens. If omitted, cached tokens are charged at "
        "the input price (an upper-bound estimate, flagged in the cost details).",
    )
    effective_from: AwareDatetime | None = Field(
        default=None,
        description="When this price starts to apply (default: now). Must be later than the "
        "latest existing entry for the same provider+model; the first entry may be in the past "
        "so older spans can be priced.",
    )
    source_note: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None
    ) = Field(default=None, description="Where the price came from (URL, date checked).")


class PricingUpdate(BaseModel):
    """Only the end of validity and the note can change; prices themselves are immutable."""

    effective_to: AwareDatetime | None = None
    source_note: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None
    ) = None


class PricingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID | None
    provider: str
    model: str
    match_prefix: bool
    input_price_per_mtok: Decimal
    output_price_per_mtok: Decimal
    cached_input_price_per_mtok: Decimal | None
    currency: str
    version: int
    effective_from: datetime
    effective_to: datetime | None
    source_note: str | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def scope(self) -> Literal["project", "global"]:
        return "global" if self.project_id is None else "project"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def input_price_per_token(self) -> Decimal:
        return self.input_price_per_mtok / MILLION

    @computed_field  # type: ignore[prop-decorator]
    @property
    def output_price_per_token(self) -> Decimal:
        return self.output_price_per_mtok / MILLION


class RecalculateRequest(BaseModel):
    include_priced: bool = Field(
        default=False,
        description="Also re-evaluate spans that already have an estimate (normally unnecessary: "
        "each span keeps the price version that applied when it ran).",
    )


class RecalculateResult(BaseModel):
    examined: int
    estimated: int
    no_usage: int
    no_pricing: int
    changed: int
