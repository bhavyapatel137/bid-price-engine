"""Parse GeM's public "Bid Result" page (bidplus.gem.gov.in/bidding/bid/getBidResultView/<id>).

The page has a buyer block ("Ministry: … Department: … Organisation: … Office: …")
and two tables: the technical evaluation (Seller Name, Participated On, MSE/MII,
Status) and, once price bids open, the financial evaluation (Seller Name, Total
Price, Rank). Masked values (****) are kept as None; nothing is guessed.
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime, timedelta, timezone

from .models import Bidder, BidResult

IST = timezone(timedelta(hours=5, minutes=30))


def _clean(s: str) -> str:
    s = re.sub(r"<span[^>]*display:\s*none[^>]*>.*?</span>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return " ".join(_html.unescape(s).split())


def _masked(s: str | None) -> bool:
    return not s or re.fullmatch(r"\*+", s.strip()) is not None


def _tables(page: str):
    for t in re.findall(r"<table.*?</table>", page, flags=re.S | re.I):
        head = [_clean(h).lower() for h in re.findall(r"<th[^>]*>(.*?)</th>", t, flags=re.S | re.I)]
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)
            if len(cells) >= 3:
                rows.append(cells)
        yield head, rows


def _col(head: list[str], name: str) -> int:
    for i, h in enumerate(head):
        if (h == name) if name == "status" else (name in h):
            return i
    return -1


def _flag(text: str | None, word: str):
    if not text:
        return None
    t = text.lower()
    if word in t:
        return not re.search(rf"(non|not)[\s-]*{word}", t)
    return None


def parse_result_page(page: str) -> BidResult:
    text = _clean(re.sub(r"<(script|style).*?</\1>", " ", page, flags=re.S | re.I))

    def between(a, b):
        m = re.search(rf"\b{a}:\s*(.*?)\s+(?:{b}):", text)
        v = m.group(1).strip() if m else None
        return None if _masked(v) else v

    ref = (re.search(r"Bid Number:\s*(GEM/\d{4}/[BR]/\d+)", text) or [None, None])[1]
    end = re.search(r"Bid End Date\s*/\s*Time:\s*(\d{2})-(\d{2})-(\d{4})\s+(\d{2}):(\d{2})", text)
    r = BidResult(
        ref=ref or "",
        ministry=between("Ministry", "Department|Organisation|Office"),
        department=between("Department", "Organisation|Office"),
        organisation=between("Organisation", "Office|Consignees"),
        end_at=datetime(int(end[3]), int(end[2]), int(end[1]), int(end[4]), int(end[5]), tzinfo=IST) if end else None,
    )

    tech: dict[str, dict] = {}
    for head, rows in _tables(page):
        if _col(head, "participated on") >= 0:
            for c in rows:
                name = _clean(c[_col(head, "seller name")])
                mse_mii = _clean(c[_col(head, "mse/mii")]) if _col(head, "mse/mii") >= 0 else None
                st = _clean(c[_col(head, "status")]) if _col(head, "status") >= 0 else None
                tech[name] = {"status": st or None, "mse": _flag(mse_mii, "mse"), "mii": _flag(mse_mii, "mii")}
        elif _col(head, "total price") >= 0:
            for c in rows:
                raw = re.split(r"<br\s*/?>", c[_col(head, "seller name")], flags=re.I)[0]
                name = _clean(raw)
                price_txt = re.sub(r"[^\d.]", "", _clean(c[_col(head, "total price")]))
                rank = re.search(r"L\d+", _clean(c[_col(head, "rank")])) if _col(head, "rank") >= 0 else None
                note = _clean(c[_col(head, "seller name")])
                r.bidders.append(Bidder(
                    name=None if _masked(name) else name,
                    price=float(price_txt) if price_txt else None,
                    rank=rank.group(0) if rank else None,
                    mse=True if re.search(r"MSE\s*Category", note, re.I) else None,
                ))

    # Attach technical facts to priced bidders; add technical-only bidders (e.g. disqualified).
    for b in r.bidders:
        t = tech.pop(b.name, None) if b.name else None
        if t:
            b.status = t["status"]
            b.mse = b.mse if b.mse is not None else t["mse"]
            b.mii = t["mii"]
    for name, t in tech.items():
        r.bidders.append(Bidder(name=None if _masked(name) else name, price=None, status=t["status"], mse=t["mse"], mii=t["mii"]))
    return r
