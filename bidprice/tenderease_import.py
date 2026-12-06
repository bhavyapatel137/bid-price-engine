"""Load a CSV export of TenderEase's `tender_results` table into the engine's store.

Expected columns (as in TenderEase's schema): source, ref, title, ministry, department,
organisation, location, state, category, end_at, stage, participants, qualified,
sellers (JSON: [{name, status, mse_mii}]), ranking (JSON: [{rank, name, price, note}]),
l1_price, l1_seller, estimated_value, award_value, result_url, quantity.

Only rows with prices (stage = 'financial') are useful for pricing; others are counted and skipped.
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from .models import Bidder, BidResult
from .normalize import category_key
from .store import Store

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def _num(v):
    try:
        f = float(str(v).replace(",", ""))
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _json(v):
    if not v:
        return []
    try:
        x = json.loads(v)
        return x if isinstance(x, list) else []
    except json.JSONDecodeError:
        return []


def _date(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def _flag(text, word):
    if not text:
        return None
    t = str(text).lower()
    if word not in t:
        return None
    return not (f"non-{word}" in t or f"non {word}" in t or f"not {word}" in t)


def row_to_result(row: dict) -> BidResult:
    sellers = {s.get("name"): s for s in _json(row.get("sellers")) if isinstance(s, dict) and s.get("name")}
    bidders = []
    for x in _json(row.get("ranking")):
        if not isinstance(x, dict):
            continue
        s = sellers.pop(x.get("name"), {}) if x.get("name") else {}
        note = f"{x.get('note') or ''} {s.get('mse_mii') or ''}"
        bidders.append(Bidder(name=x.get("name"), price=_num(x.get("price")), rank=x.get("rank"),
                              mse=True if "mse category" in note.lower() else _flag(s.get("mse_mii"), "mse"),
                              mii=_flag(s.get("mse_mii"), "mii"), status=s.get("status")))
    for name, s in sellers.items():   # technical-only (e.g. disqualified)
        bidders.append(Bidder(name=name, price=None, status=s.get("status"),
                              mse=_flag(s.get("mse_mii"), "mse"), mii=_flag(s.get("mse_mii"), "mii")))
    title = row.get("title") or None
    return BidResult(
        ref=row.get("ref") or "", source=row.get("source") or "gem", title=title,
        category=category_key(title), quantity=_num(row.get("quantity")),
        ministry=row.get("ministry") or None, department=row.get("department") or None,
        organisation=row.get("organisation") or None, state=row.get("state") or None,
        end_at=_date(row.get("end_at")), estimated_value=_num(row.get("estimated_value")),
        bidders=bidders, result_url=row.get("result_url") or None,
    )


def import_csv(store: Store, path: str | Path, *, sources=("gem",)) -> dict:
    counts = {"rows": 0, "saved": 0, "no_prices": 0, "other_source": 0, "no_quantity": 0}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            counts["rows"] += 1
            if sources and (row.get("source") or "") not in sources:
                counts["other_source"] += 1
                continue
            r = row_to_result(row)
            if not r.ref or not r.n_priced:
                counts["no_prices"] += 1
                continue
            if not r.quantity:
                counts["no_quantity"] += 1
            store.save(r)
            counts["saved"] += 1
    return counts
