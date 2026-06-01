"""Shared state passed between agents (supervisor tools write to this)."""

from dataclasses import dataclass, field


@dataclass
class HousingContext:
    price: int | None = None
    bedrooms: int | None = None
    distance_from_campus: float | None = None
    matched_listings: list = field(default_factory=list)


def is_ready(ctx: HousingContext) -> bool:
    return (
        ctx.price is not None
        and ctx.bedrooms is not None
        and ctx.distance_from_campus is not None
    )
