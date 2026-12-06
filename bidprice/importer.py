"""Import GeM result pages saved by hand from a browser (Ctrl+S on a "Bid Result" page).

This is the manual, terms-friendly path: a person opens public result pages in
their own browser, saves them into a folder, and this command reads them.

Title and quantity are not always on the result page. Put them in an optional
`bids.csv` in the same folder:  ref,title,quantity
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .gem_parser import parse_result_page
from .normalize import category_key
from .store import Store


def _meta(folder: Path) -> dict:
    f = folder / "bids.csv"
    if not f.exists():
        return {}
    with f.open(newline="", encoding="utf-8-sig") as fh:
        return {row["ref"].strip().upper(): row for row in csv.DictReader(fh) if row.get("ref")}


def import_folder(store: Store, folder: str | Path) -> dict:
    folder = Path(folder)
    meta = _meta(folder)
    saved, skipped, problems = 0, 0, []
    for p in sorted(list(folder.glob("*.htm")) + list(folder.glob("*.html"))):
        page = p.read_text(encoding="utf-8", errors="replace")
        r = parse_result_page(page)
        if not r.ref:
            skipped += 1
            problems.append(f"{p.name}: no GeM bid number found (is this a Bid Result page?)")
            continue
        m = meta.get(r.ref.upper(), {})
        text = re.sub(r"<[^>]+>", " ", page)
        title = m.get("title") or (re.search(r"Item Category\s*:?\s*([^\n<]{3,200})", text) or [None, None])[1]
        qty = m.get("quantity") or (re.search(r"Total Quantity\s*:?\s*([\d,]+)", text) or [None, None])[1]
        r.title = title.strip() if title else None
        r.category = category_key(r.title)
        r.quantity = float(str(qty).replace(",", "")) if qty else None
        if not r.n_priced:
            skipped += 1
            problems.append(f"{p.name}: {r.ref} has no prices yet (price bid not opened)")
            continue
        if not r.quantity:
            problems.append(f"{p.name}: {r.ref} saved without quantity; add it to bids.csv to use it for pricing")
        store.save(r)
        saved += 1
    return {"folder": str(folder), "saved": saved, "skipped": skipped, "problems": problems}
