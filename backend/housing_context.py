"""Shared state passed between agents (supervisor tools write to this)."""

from dataclasses import dataclass, field


@dataclass
class HousingContext:
    price: int | None = None
    bedrooms: int | None = None
    distance_from_campus: float | None = None
    matched_listings: list = field(default_factory=list)


def is_ready(ctx: HousingContext) -> bool:
    """True when supervisor has budget, bedrooms, and max miles from campus."""
    return (
        ctx.price is not None
        and ctx.bedrooms is not None
        and ctx.distance_from_campus is not None
    )


def to_frontend_collected(ctx: HousingContext) -> dict:
    """Shape the React app expects in `collected` / ResultsPanel."""
    return {
        "budget": ctx.price,
        "bedrooms": ctx.bedrooms,
        "distance": ctx.distance_from_campus,
    }
