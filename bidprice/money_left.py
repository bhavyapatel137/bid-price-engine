"""Step 1: money left on the table.

For a vendor and a set of published results:
  won  (we are L1)  -> how much higher we could have priced and still been L1:
                       headroom = L2 price - our price (total and per unit).
  lost on price     -> how far above L1 we were, and whether we were inside the
                       MSE purchase-preference band (L1 + 15%), where an MSE can
                       match L1 for a share of the quantity.
Then a portfolio summary: total headroom left, typical % headroom, and a
plain-language pricing nudge.

Nothing is guessed: a single-bidder win has no L2, so headroom is unknown
(reported as such, not as zero).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from statistics import median
from typing import Optional

from .models import BidResult
from .names import same_company

MSE_BAND = 0.15  # Public Procurement Policy for MSEs: quote within L1 + 15% may match L1


@dataclass
class Outcome:
    ref: str
    title: Optional[str]
    status: str                    # won | lost_price | lost_technical | not_found | single_bidder_win
    our_price: Optional[float] = None
    our_rank: Optional[str] = None
    l1_price: Optional[float] = None
    l1_name: Optional[str] = None
    l2_price: Optional[float] = None
    l2_name: Optional[str] = None
    quantity: Optional[float] = None
    headroom: Optional[float] = None        # won: L2 - ours (rupees, total)
    headroom_pct: Optional[float] = None    # won: headroom / ours * 100
    headroom_unit: Optional[float] = None
    gap: Optional[float] = None             # lost: ours - L1 (rupees, total)
    gap_pct: Optional[float] = None         # lost: gap / L1 * 100
    in_mse_band: Optional[bool] = None      # lost: within L1 + 15%
    reverse_auction: bool = False
    note: Optional[str] = None

    def to_dict(self):
        return asdict(self)


def _r(x, nd=2):
    return None if x is None else round(x, nd)


def outcome_for(result: BidResult, vendor: str) -> Outcome:
    """Our outcome on one published result."""
    base = dict(ref=result.ref, title=result.title, quantity=result.quantity, reverse_auction=result.reverse_auction)
    priced = result.priced()
    ours = next((b for b in priced if same_company(b.name, vendor)), None)
    l1, l2 = result.l1, result.l2
    ra_note = "A reverse auction followed this bid; final prices may differ from these bid-stage prices." if result.reverse_auction else None

    if ours is None:
        tech = next((b for b in result.bidders if same_company(b.name, vendor)), None)
        if tech and tech.status and any(w in tech.status.lower() for w in ("disqualif", "not qualif", "reject")):
            return Outcome(**base, status="lost_technical", l1_price=l1.price if l1 else None, l1_name=l1.name if l1 else None,
                           note="Disqualified at technical stage; price never opened.")
        return Outcome(**base, status="not_found", note="Vendor not found among priced bidders.")

    if ours is l1:
        if l2 is None:
            return Outcome(**base, status="single_bidder_win", our_price=ours.price, our_rank="L1",
                           l1_price=ours.price, l1_name=ours.name,
                           note="Only priced bidder: no L2 to measure headroom against. Compare with the buyer's estimate or past L1s instead.")
        head = l2.price - ours.price
        return Outcome(**base, status="won", our_price=ours.price, our_rank="L1", l1_price=ours.price, l1_name=ours.name,
                       l2_price=l2.price, l2_name=l2.name, headroom=_r(head), headroom_pct=_r(head / ours.price * 100),
                       headroom_unit=_r(head / result.quantity) if result.quantity else None, note=ra_note)

    gap = ours.price - l1.price
    return Outcome(**base, status="lost_price", our_price=ours.price, our_rank=ours.rank or f"L{priced.index(ours) + 1}",
                   l1_price=l1.price, l1_name=l1.name, l2_price=l2.price if l2 else None, l2_name=l2.name if l2 else None,
                   gap=_r(gap), gap_pct=_r(gap / l1.price * 100), in_mse_band=ours.price <= l1.price * (1 + MSE_BAND),
                   note=ra_note)


def summarise(outcomes: list[Outcome]) -> dict:
    """Portfolio view over many outcomes."""
    wins = [o for o in outcomes if o.status == "won" and not o.reverse_auction]
    losses = [o for o in outcomes if o.status == "lost_price" and not o.reverse_auction]
    head_pcts = [o.headroom_pct for o in wins]
    gap_pcts = [o.gap_pct for o in losses]
    near_misses = [o for o in losses if o.gap_pct is not None and o.gap_pct <= 2]
    total_left = sum(o.headroom for o in wins)

    nudge = None
    if len(wins) >= 3 and len(losses) >= 3:
        mh, mg = median(head_pcts), median(gap_pcts)
        if mh > mg:
            nudge = (f"When you win you leave a median {mh:.1f}% on the table; when you lose you miss by a median {mg:.1f}%. "
                     f"You are underpricing more than overpricing: try pricing about {min(mh / 2, mh - 0.5):.1f}% higher on similar bids.")
        else:
            nudge = (f"You lose by a median {mg:.1f}% but leave only {mh:.1f}% when you win. "
                     f"Your prices are on the high side: check costs or bid more selectively.")
    elif len(wins) >= 3:
        nudge = f"Across {len(wins)} wins you left a median {median(head_pcts):.1f}% between your price and L2."

    return {
        "counts": {
            "won": len(wins), "lost_price": len(losses),
            "lost_technical": sum(o.status == "lost_technical" for o in outcomes),
            "single_bidder_win": sum(o.status == "single_bidder_win" for o in outcomes),
            "reverse_auction_excluded": sum(o.reverse_auction for o in outcomes if o.status in ("won", "lost_price")),
        },
        "money_left_total": _r(total_left),
        "median_headroom_pct": _r(median(head_pcts)) if head_pcts else None,
        "median_loss_gap_pct": _r(median(gap_pcts)) if gap_pcts else None,
        "near_misses": len(near_misses),      # lost by 2% or less
        "lost_inside_mse_band": sum(bool(o.in_mse_band) for o in losses),
        "nudge": nudge,
        "biggest_leaks": [o.to_dict() for o in sorted(wins, key=lambda o: -o.headroom)[:5]],
    }


def money_left(results: list[BidResult], vendor: str) -> dict:
    outs = [outcome_for(r, vendor) for r in results]
    return {"vendor": vendor, "summary": summarise(outs), "outcomes": [o.to_dict() for o in outs if o.status != "not_found"]}


def market_left(results: list[BidResult]) -> dict:
    """Market view, no vendor needed: on every result with an L2, how much the winner
    left between their price and L2. This is the size of the prize for better pricing."""
    rows = [r for r in results if r.n_priced >= 2 and not r.reverse_auction]
    if not rows:
        return {"results": 0}
    gaps = sorted((r.l2.price - r.l1.price) / r.l1.price * 100 for r in rows)
    q = lambda p: gaps[min(len(gaps) - 1, int(p * len(gaps)))]
    return {
        "results": len(rows),
        "total_left_by_winners": _r(sum(r.l2.price - r.l1.price for r in rows)),
        "headroom_pct": {"p25": _r(q(0.25)), "median": _r(median(gaps)), "p75": _r(q(0.75))},
        "winners_within_1pct": sum(g < 1 for g in gaps),
        "winners_over_10pct": sum(g > 10 for g in gaps),
        "l2_within_mse_band": sum(g <= MSE_BAND * 100 for g in gaps),
        "single_bidder": sum(r.n_priced == 1 for r in results),
        "biggest": [{"ref": r.ref, "title": (r.title or "")[:80], "l1": r.l1.price, "l2": r.l2.price,
                     "left": _r(r.l2.price - r.l1.price), "left_pct": _r((r.l2.price - r.l1.price) / r.l1.price * 100)}
                    for r in sorted(rows, key=lambda r: -(r.l2.price - r.l1.price))[:5]],
    }
