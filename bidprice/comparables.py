"""Find past results comparable to a new tender, each with a weight in (0, 1].

weight = title similarity x quantity similarity x recency x (buyer / state bonus)
  title:    1.0 for the same GeM category, else token Jaccard (min 0.5 to count)
  quantity: exp(-|log q - log q0| / 1.5): 10x more units ~ 0.22 (bulk prices differ)
  recency:  half-life 180 days
  buyer:    x1.3 same organisation, x1.15 same state (capped at 1)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .models import BidResult
from .normalize import category_key, jaccard, tokens


@dataclass
class Tender:
    title: str
    quantity: float
    category: Optional[str] = None
    organisation: Optional[str] = None
    state: Optional[str] = None
    estimated_value: Optional[float] = None
    expected_bidders: Optional[int] = None   # if known (e.g. from pre-bid interest); else taken from comparables
    as_of: Optional[datetime] = None


@dataclass
class Comp:
    result: BidResult
    weight: float
    unit_l1: float
    why: str


def weigh(t: Tender, r: BidResult, *, half_life_days: float = 180, min_title: float = 0.5) -> Optional[Comp]:
    if not r.unit_l1:
        return None
    tc = t.category or category_key(t.title)
    if tc and r.category and tc == r.category:
        w_title, why = 1.0, "same category"
    else:
        j = jaccard(tokens(t.title), tokens(r.title))
        if j < min_title:
            return None
        w_title, why = j, f"similar title ({j:.0%})"
    w_qty = math.exp(-abs(math.log(max(t.quantity, 1e-9)) - math.log(max(r.quantity or 1, 1e-9))) / 1.5)
    now = t.as_of or datetime.now(timezone.utc)
    if r.end_at:
        end = r.end_at if r.end_at.tzinfo else r.end_at.replace(tzinfo=timezone.utc)
        age = max(0.0, (now - end).days)
        w_time = 0.5 ** (age / half_life_days)
    else:
        w_time = 0.5
    bonus = 1.0
    if t.organisation and r.organisation and t.organisation.lower() == r.organisation.lower():
        bonus, why = 1.3, why + ", same buyer"
    elif t.state and r.state and t.state.lower() == r.state.lower():
        bonus, why = 1.15, why + ", same state"
    return Comp(result=r, weight=min(1.0, w_title * w_qty * w_time * bonus), unit_l1=r.unit_l1, why=why)


def find(t: Tender, results: list[BidResult], *, limit: int = 200, min_weight: float = 0.02) -> list[Comp]:
    comps = [c for r in results if (c := weigh(t, r)) and c.weight >= min_weight]
    comps.sort(key=lambda c: -c.weight)
    return comps[:limit]


def effective_n(comps: list[Comp]) -> float:
    """Kish effective sample size: how many 'full' comparables the weights are worth."""
    s = sum(c.weight for c in comps)
    s2 = sum(c.weight ** 2 for c in comps)
    return (s * s / s2) if s2 else 0.0
