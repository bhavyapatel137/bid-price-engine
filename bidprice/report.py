"""Data-quality report: is this dataset good enough to price from or train on?"""
from __future__ import annotations

from collections import Counter
from statistics import median

from .backtest import backtest
from .models import BidResult
from .normalize import clean_dataset, quality_flags

READY = 30   # usable single-product results a category needs before price curves are trusted


def quality_report(results: list[BidResult], *, ready: int = READY) -> dict:
    flags = Counter(f for r in results for f in quality_flags(r))
    keep, cleaning = clean_dataset(list(results))
    cats = Counter(r.category for r in keep)
    ready_cats = {c: n for c, n in cats.most_common() if n >= ready}
    dates = sorted(r.end_at for r in results if r.end_at)
    bidders = [r.n_priced for r in keep]
    mse_known = sum(1 for r in keep if r.l1 and r.l1.mse is not None)
    refs = Counter(r.ref for r in results)
    per_cat_backtest = {}
    for c in list(ready_cats)[:8]:
        b = backtest([r for r in keep if r.category == c], max_cases=300)
        per_cat_backtest[c] = {k: b.get(k) for k in ("cases", "brier", "brier_baseline", "skill")} if b.get("ok") else {"skipped": b.get("reason")}
    return {
        "rows": len(results),
        "date_range": [dates[0].date().isoformat(), dates[-1].date().isoformat()] if dates else None,
        "duplicate_refs": sum(n - 1 for n in refs.values() if n > 1),
        "flags_on_all_rows": dict(flags),
        "cleaning": cleaning,
        "usable": len(keep),
        "categories_usable": len(cats),
        "categories_ready": ready_cats,
        "categories_close": {c: n for c, n in cats.most_common() if 10 <= n < ready},
        "single_result_categories": sum(1 for n in cats.values() if n == 1),
        "bidders_per_bid": {"median": median(bidders) if bidders else None, "single_bidder": sum(b == 1 for b in bidders)},
        "mse_flag_coverage_pct": round(100 * mse_known / len(keep), 1) if keep else None,
        "backtest_by_ready_category": per_cat_backtest,
        "backtest_pooled": backtest(keep, max_cases=600),
    }
