"""Step 3: price vs win odds, and the price that maximises expected profit.

Model (empirical, explainable, no training):

  Past L1 in a comparable bid is the lowest price among its bidders. If we bid
  unit price p, we beat that field when p < L1. So

      P_hist(win | p) = weighted share of comparables with L1 > p

  smoothed with a logistic kernel on log-price (bandwidth h), so the curve is
  smooth and never exactly 0 or 1.

  Field-size adjustment. If each rival's price is drawn from the same
  distribution with survival S(p), then the L1 of k rivals has survival S(p)^k.
  Historical fields averaged k_bar bidders, so for an expected n rivals:

      P(win | p) = P_hist(win | p) ** (n / k_bar)

  Expected profit:  E(p) = (p - unit_cost) * quantity * P(win | p)

  MSE purchase preference (optional, vendor is an MSE): when the L1 is not an
  MSE and our quote is within L1 + 15%, we may match L1 for (at least) 25% of
  the quantity. That adds

      P(L1 in [p/1.15, p)) * P(L1 not MSE) * share * quantity * (E[L1 | band] - cost)

  The three suggested prices:
      best        argmax E(p)
      safe        highest price with P(win) >= 70%
      aggressive  highest price with P(win) >= 35%
"""
from __future__ import annotations

import math
from typing import Optional

from .comparables import Comp, Tender, effective_n, find
from .models import BidResult

MSE_BAND = 0.15
MSE_SHARE = 0.25


def _sigmoid(z: float) -> float:
    z = max(-35.0, min(35.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def _wquantile(vals: list[float], ws: list[float], q: float) -> float:
    pairs = sorted(zip(vals, ws))
    total = sum(ws)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total:
            return v
    return pairs[-1][0]


def bandwidth(comps: list[Comp]) -> float:
    """Silverman's rule on log unit-L1, floored at 2% so a tight market still has a slope."""
    logs = [math.log(c.unit_l1) for c in comps]
    ws = [c.weight for c in comps]
    W = sum(ws)
    mu = sum(l * w for l, w in zip(logs, ws)) / W
    sd = math.sqrt(sum(w * (l - mu) ** 2 for l, w in zip(logs, ws)) / W)
    n = max(effective_n(comps), 2)
    return max(0.02, 1.06 * sd * n ** -0.2)


def p_hist(p: float, comps: list[Comp], h: float) -> float:
    lp = math.log(p)
    W = sum(c.weight for c in comps)
    # logistic CDF scale s = h * sqrt(3)/pi matches a Gaussian kernel of sd h
    s = h * math.sqrt(3) / math.pi
    return sum(c.weight * _sigmoid((math.log(c.unit_l1) - lp) / s) for c in comps) / W


def _avg_field(comps: list[Comp]) -> float:
    ks = [(c.result.n_priced, c.weight) for c in comps if c.result.n_priced]
    W = sum(w for _, w in ks)
    return (sum(k * w for k, w in ks) / W) if W else 3.0


def _mse_l1_share(comps: list[Comp]) -> float:
    known = [(c.result.l1.mse, c.weight) for c in comps if c.result.l1 and c.result.l1.mse is not None]
    W = sum(w for _, w in known)
    return (sum(w for m, w in known if m) / W) if W else 0.5


def price_curve(tender: Tender, results: list[BidResult], *, unit_cost: float, vendor_is_mse: bool = False,
                points: int = 60, min_effective: float = 5.0) -> dict:
    comps = find(tender, results)
    n_eff = effective_n(comps)
    if not comps or n_eff < min_effective:
        return {"ok": False, "reason": f"Not enough comparable results (effective {n_eff:.1f}, need {min_effective:.0f}). "
                                       f"Harvest more results for this category first.",
                "comparables": len(comps)}

    h = bandwidth(comps)
    units = [c.unit_l1 for c in comps]
    ws = [c.weight for c in comps]
    q05, q25, q50, q75, q95 = (_wquantile(units, ws, q) for q in (0.05, 0.25, 0.5, 0.75, 0.95))

    k_bar = _avg_field(comps)
    # Expected rivals: given, else the comparables' average field (we would be one more bidder in it).
    n_rivals = tender.expected_bidders if tender.expected_bidders else k_bar
    exponent = n_rivals / k_bar
    mse_l1 = _mse_l1_share(comps)

    lo = max(unit_cost * 1.0001, q05 * 0.85)
    hi = max(q95 * 1.15, lo * 1.01)
    grid = [lo * (hi / lo) ** (i / (points - 1)) for i in range(points)]

    curve = []
    for p in grid:
        pw = p_hist(p, comps, h) ** exponent
        profit = (p - unit_cost) * tender.quantity * pw
        mse_extra = 0.0
        if vendor_is_mse:
            # probability the L1 falls in [p/1.15, p) and its expected value there (weighted over comparables)
            band = [(c.unit_l1, c.weight) for c in comps if p / (1 + MSE_BAND) <= c.unit_l1 < p]
            Wb = sum(w for _, w in band)
            if Wb:
                p_band = Wb / sum(ws)
                l1_band = sum(u * w for u, w in band) / Wb
                if l1_band > unit_cost:
                    mse_extra = p_band * (1 - mse_l1) * MSE_SHARE * tender.quantity * (l1_band - unit_cost)
        curve.append({"unit_price": round(p, 2), "p_win": round(pw, 4), "expected_profit": round(profit + mse_extra, 2),
                      "mse_match_value": round(mse_extra, 2) if vendor_is_mse else None})

    best = max(curve, key=lambda x: x["expected_profit"])

    def highest_with(pmin):
        ok = [x for x in curve if x["p_win"] >= pmin]
        return max(ok, key=lambda x: x["unit_price"]) if ok else None

    safe, aggressive = highest_with(0.70), highest_with(0.35)

    def card(x, label):
        if not x:
            return None
        return {"label": label, "unit_price": x["unit_price"], "total_price": round(x["unit_price"] * tender.quantity, 2),
                "p_win": x["p_win"], "margin_pct": round((x["unit_price"] - unit_cost) / x["unit_price"] * 100, 1),
                "expected_profit": x["expected_profit"]}

    confidence = "high" if n_eff >= 30 else "medium" if n_eff >= 12 else "low"
    warnings = []
    if best["unit_price"] <= unit_cost * 1.02:
        warnings.append("Best price is barely above your cost: the market L1 sits near or below your cost here.")
    if q50 < unit_cost:
        warnings.append("Median past L1 is BELOW your unit cost. You will rarely win this profitably; check cost or skip.")
    if tender.estimated_value and tender.quantity:
        est_unit = tender.estimated_value / tender.quantity
        if best["unit_price"] > est_unit:
            warnings.append("Suggested price is above the buyer's estimated unit value; the buyer may not award above it.")

    return {
        "ok": True,
        "suggestions": [c for c in (card(safe, "safe"), card(best, "best"), card(aggressive, "aggressive")) if c],
        "market": {"unit_l1_p05": round(q05, 2), "unit_l1_p25": round(q25, 2), "unit_l1_median": round(q50, 2),
                   "unit_l1_p75": round(q75, 2), "unit_l1_p95": round(q95, 2), "avg_bidders": round(k_bar, 1),
                   "mse_l1_share": round(mse_l1, 2)},
        "model": {"comparables": len(comps), "effective_n": round(n_eff, 1), "bandwidth_log": round(h, 4),
                  "rivals_assumed": round(n_rivals, 1), "field_exponent": round(exponent, 3), "confidence": confidence},
        "warnings": warnings,
        "curve": curve,
        "top_comparables": [{"ref": c.result.ref, "title": c.result.title, "unit_l1": round(c.unit_l1, 2),
                             "bidders": c.result.n_priced, "weight": round(c.weight, 3), "why": c.why,
                             "end_at": c.result.end_at.isoformat() if c.result.end_at else None,
                             "url": c.result.result_url} for c in comps[:10]],
    }
