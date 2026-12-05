"""Plain data shapes shared by every module. No I/O here."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class Bidder:
    name: Optional[str]           # None when GeM masks it (****)
    price: Optional[float]        # total quoted price, rupees, as published
    rank: Optional[str] = None    # "L1", "L2" ... as printed
    mse: Optional[bool] = None    # seller declared MSE
    mii: Optional[bool] = None    # seller declared Make in India
    status: Optional[str] = None  # technical status as printed ("Qualified", "Disqualified" ...)

    @property
    def rank_no(self) -> Optional[int]:
        m = re.fullmatch(r"L(\d{1,3})", (self.rank or "").strip().upper())
        return int(m.group(1)) if m else None


@dataclass
class BidResult:
    ref: str                                  # GEM/2026/B/1234567
    title: Optional[str] = None               # GeM category / item name
    category: Optional[str] = None            # normalised category key (see normalize.category_key)
    quantity: Optional[float] = None
    ministry: Optional[str] = None
    department: Optional[str] = None
    organisation: Optional[str] = None
    state: Optional[str] = None
    end_at: Optional[datetime] = None
    estimated_value: Optional[float] = None
    reverse_auction: bool = False             # an RA followed: bid-stage L1 is not the final price
    schedule_wise: bool = False               # evaluated item by item: one total price is meaningless
    bidders: list[Bidder] = field(default_factory=list)
    result_url: Optional[str] = None
    source: str = "gem"

    # ---- derived ----
    def priced(self) -> list[Bidder]:
        """Bidders with a price, lowest rank first (rank as printed, else by price)."""
        ps = [b for b in self.bidders if b.price and b.price > 0]
        return sorted(ps, key=lambda b: (b.rank_no or 10_000, b.price))

    @property
    def l1(self) -> Optional[Bidder]:
        p = self.priced()
        return p[0] if p else None

    @property
    def l2(self) -> Optional[Bidder]:
        p = self.priced()
        return p[1] if len(p) > 1 else None

    @property
    def n_priced(self) -> int:
        return len(self.priced())

    @property
    def unit_l1(self) -> Optional[float]:
        l1 = self.l1
        if not l1 or not self.quantity or self.quantity <= 0:
            return None
        return l1.price / self.quantity

    def to_dict(self) -> dict:
        d = asdict(self)
        d["end_at"] = self.end_at.isoformat() if self.end_at else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "BidResult":
        d = dict(d)
        d["bidders"] = [Bidder(**b) for b in d.get("bidders") or []]
        if isinstance(d.get("end_at"), str):
            d["end_at"] = datetime.fromisoformat(d["end_at"])
        allowed = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in d.items() if k in allowed})
