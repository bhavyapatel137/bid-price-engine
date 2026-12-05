"""Step 2: build the price dataset from GeM's public bid results.

Runs as a nightly job (cron / scheduler) per keyword or category the users care
about: searches closed bids whose price bids are open, then reads each result
page once (priced results never change, so they are never re-read).

Politeness is a feature, not an option: one request at a time, a fixed gap
between requests (default 2 s), a hard cap per run, and a clear User-Agent.
Check GeM's terms of use before running this commercially.

Network access is injected (`http`), so the logic is testable offline.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from http.cookiejar import CookieJar
from typing import Callable, Optional

from .gem_parser import parse_result_page
from .models import BidResult
from .normalize import category_key
from .store import Store

BASE = "https://bidplus.gem.gov.in"
UA = "bid-price-engine/0.1 (+research; contact via repository)"


def first(v):
    return v[0] if isinstance(v, list) and v else v


class GemHttp:
    """Minimal session against bidplus.gem.gov.in (cookie + CSRF token)."""

    def __init__(self, gap_s: float = 2.0, timeout: int = 45):
        self.gap_s, self.timeout = gap_s, timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.csrf: Optional[str] = None
        self._last = 0.0

    def _wait(self):
        dt = time.monotonic() - self._last
        if dt < self.gap_s:
            time.sleep(self.gap_s - dt)
        self._last = time.monotonic()

    def get(self, url: str) -> str:
        self._wait()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": f"{BASE}/all-bids"})
        with self.opener.open(req, timeout=self.timeout) as res:
            return res.read().decode("utf-8", "replace")

    def open_session(self):
        page = self.get(f"{BASE}/all-bids")
        m = re.search(r"['\"]csrf_bd_gem_nk['\"]\s*:\s*['\"]([0-9a-f]+)['\"]", page, re.I)
        if not m:
            raise RuntimeError("GeM search page changed: CSRF token not found")
        self.csrf = m.group(1)

    def search(self, query: str, page: int, end_from: str, end_to: str) -> dict:
        if not self.csrf:
            self.open_session()
        payload = {
            "page": page,
            "param": {"searchBid": query, "searchType": "fullText"},
            "filter": {"bidStatusType": "bidrastatus", "byType": "all", "highBidValue": "",
                       "byEndDate": {"from": end_from, "to": end_to}, "sort": "Bid-End-Date-Latest"},
        }
        body = urllib.parse.urlencode({"payload": json.dumps(payload), "csrf_bd_gem_nk": self.csrf}).encode()
        self._wait()
        req = urllib.request.Request(f"{BASE}/all-bids-data", data=body, headers={
            "User-Agent": UA, "Referer": f"{BASE}/all-bids", "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        with self.opener.open(req, timeout=self.timeout) as res:
            data = json.loads(res.read().decode("utf-8", "replace"))
        return (data.get("response") or {}).get("response") or {}


def result_path(doc: dict) -> Optional[str]:
    """Which result page a search hit uses; None for layouts we do not read."""
    if int(first(doc.get("b_eval_type")) or 0) > 0:      # schedule-wise evaluation
        return None
    return "getSinglePacketResultView" if int(first(doc.get("ba_is_single_packet")) or 0) == 1 else "getBidResultView"


def looks_reverse_auction(doc: dict) -> bool:
    """UNVERIFIED against live data: treats any truthy b_ra_* / ra_* field as 'an RA followed'.
    Confirm the real field on a known RA bid before trusting RA exclusion."""
    return any((k.startswith("b_ra") or k.startswith("ra_")) and first(v) not in (None, "", 0, "0", False)
               for k, v in doc.items())


def harvest(store: Store, query: str, *, days: int = 90, max_pages: int = 10, max_results: int = 200,
            http: Optional[GemHttp] = None, log: Callable[[str], None] = print) -> dict:
    """Read closed GeM bids for `query` from the last `days` days into the store."""
    http = http or GemHttp()
    today = date.today()
    end_from, end_to = (today - timedelta(days=days)).isoformat(), (today - timedelta(days=2)).isoformat()
    saved = skipped = seen = 0
    for page in range(1, max_pages + 1):
        resp = http.search(query, page, end_from, end_to)
        docs = resp.get("docs") or []
        page_saved = 0
        for d in docs:
            seen += 1
            ref = str(first(d.get("b_bid_number")) or "").strip()
            if not ref or int(first(d.get("b_bid_type")) or 0) == 2:        # the RA itself
                skipped += 1
                continue
            if int(first(d.get("b_buyer_status")) or 0) < 3:                # price bids not opened yet
                skipped += 1
                continue
            path = result_path(d)
            if not path or store.has(ref):
                skipped += 1
                continue
            url = f"{BASE}/bidding/bid/{path}/{first(d.get('b_id'))}"
            try:
                r = parse_result_page(http.get(url))
            except Exception as e:  # one bad page must not stop the run
                log(f"result page failed {ref}: {e}")
                continue
            title = first(d.get("bd_category_name")) or first(d.get("b_category_name"))
            r.ref = r.ref or ref
            r.title, r.category = title, category_key(title)
            r.quantity = float(first(d.get("b_total_quantity")) or 0) or None
            r.reverse_auction = looks_reverse_auction(d)
            r.result_url = url
            if r.n_priced:
                store.save(r)
                saved += 1
                page_saved += 1
            if saved >= max_results:
                break
        store.log(query, page, len(docs), page_saved)
        if saved >= max_results or len(docs) < 10:
            break
    return {"query": query, "seen": seen, "saved": saved, "skipped": skipped}
