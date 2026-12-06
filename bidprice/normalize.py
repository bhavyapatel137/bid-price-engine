"""Step 2 (part): turn raw results into a clean, comparable price dataset.

- category key: GeM's category name, lower-cased, version tags and punctuation removed
- unit price: total L1 / bid quantity
- quality flags: anything that makes a result unsafe to price from
"""
from __future__ import annotations

import math
import re
from statistics import median

from .models import BidResult

_STOP = {
    "supply", "installation", "testing", "commissioning", "procurement", "providing", "services", "service",
    "of", "for", "and", "the", "with", "based", "above", "below", "type", "hiring", "purchase", "item", "items",
    "various", "on", "in", "at", "to", "a", "an", "under", "conforming", "is", "as", "per", "or", "by", "units", "unit",
}


def category_key(title: str | None) -> str | None:
    if not title:
        return None
    t = title.lower()
    t = re.sub(r"\((?:v\d+|q\d|[^)]*version[^)]*)\)", " ", t)   # "(V2)", "(Q3)"
    t = re.sub(r"[^a-z0-9]+", " ", t)
    t = " ".join(t.split())
    return t or None


def tokens(title: str | None) -> set[str]:
    words = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).split()
    return {w for w in words if len(w) > 1 and w not in _STOP and not w.isdigit()}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def is_multi_item(title: str | None) -> bool:
    """A bid for several different products in one total ("Desktop, Laptop, Printer (V2)").
    Its total / quantity is not a unit price of anything. Seen in ~half of real GeM results."""
    if not title:
        return False
    parts = [p.strip() for p in re.split(r",(?![^()]*\))", title.split(";")[0]) if p.strip()]
    return len({category_key(p) for p in parts}) >= 2


def quality_flags(r: BidResult) -> list[str]:
    flags = []
    if r.reverse_auction:
        flags.append("reverse_auction")
    if r.schedule_wise:
        flags.append("schedule_wise")
    if not r.quantity or r.quantity <= 0:
        flags.append("no_quantity")
    if r.n_priced == 0:
        flags.append("no_prices")
    elif r.n_priced == 1:
        flags.append("single_bidder")
    if is_multi_item(r.title):
        flags.append("multi_item")
    if r.l1 and r.l1.name is None:
        flags.append("masked_l1")
    return flags


def usable_for_pricing(r: BidResult) -> bool:
    """Single-bidder results stay usable (they are real L1s); the rest are not."""
    bad = {"reverse_auction", "schedule_wise", "no_quantity", "no_prices", "multi_item"}
    return not (set(quality_flags(r)) & bad)


def mark_outliers(results: list[BidResult], k: float = 4.0) -> set[str]:
    """Refs whose unit L1 is far from its category median (log scale, MAD-based).
    Usually a quantity typo (1 vs 1000) or a different item under the same category."""
    by_cat: dict[str, list[BidResult]] = {}
    for r in results:
        if r.unit_l1:
            by_cat.setdefault(r.category or category_key(r.title) or "?", []).append(r)
    out = set()
    for rs in by_cat.values():
        if len(rs) < 5:
            continue
        logs = [math.log(r.unit_l1) for r in rs]
        med = median(logs)
        mad = median(abs(x - med) for x in logs) or 0.05
        for r, x in zip(rs, logs):
            if abs(x - med) / (1.4826 * mad) > k:
                out.add(r.ref)
    return out


def clean_dataset(results: list[BidResult]) -> tuple[list[BidResult], dict]:
    """Usable results (category filled in, outliers dropped) plus a report of what was dropped and why."""
    for r in results:
        r.category = r.category or category_key(r.title)
    dropped: dict[str, int] = {}
    keep = []
    for r in results:
        if usable_for_pricing(r):
            keep.append(r)
        else:
            for f in quality_flags(r):
                dropped[f] = dropped.get(f, 0) + 1
    outliers = mark_outliers(keep)
    if outliers:
        dropped["unit_price_outlier"] = len(outliers)
        keep = [r for r in keep if r.ref not in outliers]
    return keep, {"input": len(results), "kept": len(keep), "dropped": dropped}
