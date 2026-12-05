"""SYNTHETIC GeM-like results for demos and tests. Not real data, never mix with the real store.

Each category has a true market unit price; every bidder quotes
market * (1 + margin), margin ~ Normal(mu, sd), with bulk discount on quantity.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .models import Bidder, BidResult
from .normalize import category_key

CATEGORIES = {
    "Laptop - Notebook": 62000,
    "Multifunction Machine MFM": 28000,
    "Office Chair": 6500,
    "Reverse Osmosis RO Water Purifier": 18000,
    "LED Light": 450,
}
SELLERS = [f"{a} {b} Pvt Ltd" for a in ("Shree", "Om", "Bharat", "Sai", "Ganesh", "Apex", "Metro", "Nova") for b in ("Traders", "Infotech", "Enterprises", "Systems")]
STATES = ["Gujarat", "Maharashtra", "Delhi", "Uttar Pradesh", "Karnataka"]


def generate(n: int = 600, seed: int = 7, vendor: str | None = "Om Infotech Pvt Ltd", vendor_share: float = 0.15) -> list[BidResult]:
    rng = random.Random(seed)
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    out = []
    for i in range(n):
        cat = rng.choice(list(CATEGORIES))
        qty = max(1, int(rng.lognormvariate(2.0, 1.1)))
        market = CATEGORIES[cat] * (1 - 0.04 * min(3, max(0, (qty - 1) / 30)))
        k = max(1, min(12, int(rng.gammavariate(2.2, 1.6)) + 1))
        names = rng.sample(SELLERS, k)
        if vendor and rng.random() < vendor_share and vendor not in names:
            names[-1] = vendor
        bidders = []
        for nm in names:
            margin = rng.gauss(0.10, 0.07) if nm != vendor else rng.gauss(0.06, 0.05)
            bidders.append(Bidder(name=nm, price=round(market * qty * (1 + margin), 2), mse=rng.random() < 0.55))
        bidders.sort(key=lambda b: b.price)
        for j, b in enumerate(bidders):
            b.rank, b.status = f"L{j + 1}", "Qualified"
        out.append(BidResult(
            ref=f"GEM/2026/B/{7000000 + i}", title=cat, category=category_key(cat), quantity=qty,
            organisation=rng.choice(["Indian Railways", "AIIMS", "IIT", "Municipal Corporation", "Police HQ"]),
            state=rng.choice(STATES), end_at=now - timedelta(days=rng.randint(3, 360)),
            estimated_value=round(market * qty * 1.2, 2), bidders=bidders, reverse_auction=rng.random() < 0.05,
        ))
    return out
