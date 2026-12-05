"""Is the win-odds curve honest? Leave-one-out calibration on real results.

For each held-out result, every priced bidder is a test case: the bidder's
unit price p, outcome 1 if they were L1. We predict P(win | p) from all the
*other* results (field size set to the held-out bid's actual rival count) and
score with the Brier score against a no-skill baseline (always predicting
1/k). Also returns a reliability table: predicted vs actual win rate by bucket.
"""
from __future__ import annotations

from .comparables import Tender, effective_n, find
from .odds import bandwidth, p_hist, _avg_field
from .models import BidResult


def backtest(results: list[BidResult], *, max_cases: int = 400, min_effective: float = 5.0) -> dict:
    cases = []
    for r in results:
        if len(cases) >= max_cases:
            break
        if not r.unit_l1 or r.n_priced < 2:
            continue
        others = [x for x in results if x.ref != r.ref]
        t = Tender(title=r.title or "", quantity=r.quantity, category=r.category, organisation=r.organisation,
                   state=r.state, as_of=r.end_at)
        comps = [c for c in find(t, others) if not (c.result.end_at and r.end_at and c.result.end_at > r.end_at)]
        if effective_n(comps) < min_effective:
            continue
        h, k_bar = bandwidth(comps), _avg_field(comps)
        priced = r.priced()
        rivals = len(priced) - 1
        for i, b in enumerate(priced):
            p = b.price / r.quantity
            pred = p_hist(p, comps, h) ** (rivals / k_bar)
            cases.append((pred, 1 if i == 0 else 0, 1 / len(priced)))
    if not cases:
        return {"ok": False, "reason": "No result had enough earlier comparables to test."}
    brier = sum((p - y) ** 2 for p, y, _ in cases) / len(cases)
    base = sum((b - y) ** 2 for _, y, b in cases) / len(cases)
    buckets = []
    for lo in (0, 0.2, 0.4, 0.6, 0.8):
        sel = [(p, y) for p, y, _ in cases if lo <= p < lo + 0.2 or (lo == 0.8 and p == 1)]
        if sel:
            buckets.append({"predicted": f"{int(lo * 100)}-{int(lo * 100) + 20}%", "n": len(sel),
                            "mean_predicted": round(sum(p for p, _ in sel) / len(sel), 3),
                            "actual_win_rate": round(sum(y for _, y in sel) / len(sel), 3)})
    return {"ok": True, "cases": len(cases), "brier": round(brier, 4), "brier_baseline": round(base, 4),
            "skill": round(1 - brier / base, 3) if base else None, "reliability": buckets}
