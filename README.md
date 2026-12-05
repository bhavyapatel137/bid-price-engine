# Bid Price Engine

Pricing intelligence for Indian government (GeM) tenders. It answers three questions a vendor actually asks:

1. **"How much money did I leave on the table?"** On every win, how far below L2 you were. On every loss, how far above L1 you were, and whether you were inside the MSE band.
2. **"What did comparable bids actually go for?"** A clean, unit-price dataset built from GeM's public bid results.
3. **"What should I quote?"** A price-vs-win-odds curve built from your own cost, with three suggested prices: **safe**, **best** (highest expected profit) and **aggressive**.

This is a standalone service with no dependency on any other app's code. Any app can call it over HTTP or import it as a Python package.

## Quick start

```bash
pip install -e ".[api,dev]"
bidprice demo                       # SYNTHETIC data: runs steps 1-3 and the backtest
pytest -q                           # 18 tests, no network needed

# real data (run from a machine that can reach bidplus.gem.gov.in)
bidprice harvest "laptop" --days 90 --max 200
bidprice stats
bidprice left  --vendor "Your Company Pvt Ltd"
bidprice curve --title "Laptop - Notebook" --qty 20 --cost 58000 --mse
bidprice backtest

uvicorn bidprice.api:app --reload   # POST /money-left, POST /price-curve, GET /stats
```

## How each step works

### Step 1: money left on the table (`money_left.py`)
| Outcome | What we report |
|---|---|
| Won (you are L1) | `headroom = L2 − your price`, as a total, per unit and as a %. This is money you could have added and still won. |
| Only bidder | No L2, so headroom is **unknown**, not zero. Compare with the estimate or past L1s instead. |
| Lost on price | Gap to L1 (₹ and %), your rank, and whether you were within **L1 + 15%** (MSE purchase-preference band). |
| Lost technically | Your price never opened. Price advice doesn't apply. |

The portfolio summary adds total headroom, median headroom % and median loss gap %, near misses (lost by ≤ 2%), and a plain-language nudge: *"you are underpricing: try ~X% higher"* or *"your prices are on the high side"*. Results followed by a reverse auction are excluded, because the bid-stage price is not the final price.

### Step 2: the price dataset (`harvester.py`, `gem_parser.py`, `normalize.py`, `store.py`)
- A nightly job searches closed GeM bids whose price bids are open. It reads each result page once (a priced result never changes), with one request at a time, 2 s apart, and a cap per run.
- It keeps every bidder (name, total price, rank, MSE/MII, technical status), plus quantity, buyer, state and date.
- **Normalisation:** a category key taken from GeM's category name, and **unit L1 = total L1 ÷ quantity**. Comparing totals across different quantities is the most common mistake in tender price analysis.
- **Quality gates:** drops reverse-auction results, schedule-wise (item-by-item) evaluations, results with no quantity or no prices, and unit-price outliers (more than 4 robust SDs from the category median, usually a quantity typo). Every drop is counted in a `data_report`.

### Step 3: price vs win odds (`comparables.py`, `odds.py`)
1. **Comparables.** Past results are weighted by title similarity (same GeM category = 1), quantity similarity (bulk orders price differently), recency (half-life 180 days) and same buyer or state. The Kish *effective n* tells you how much evidence you really have.
2. **Win odds.** Past L1 is the lowest price in that field, so you would have won if your price was below it. `P(win | p)` is the weighted share of comparables with L1 > p, smoothed on log-price.
3. **Field size.** If the tender is expected to draw *n* rivals versus an average of *k̄* in the comparables, `P(win) = P_hist(win)^(n/k̄)`. More bidders means lower odds at the same price.
4. **Expected profit.** `E(p) = (p − unit cost) × qty × P(win | p)`. **best** = the price with the highest E(p), **safe** = the highest price with ≥ 70% odds, **aggressive** = the highest price with ≥ 35% odds.
5. **MSE mode.** If the L1 is not an MSE and you are within L1 + 15%, you may match L1 for ≥ 25% of the quantity. That option value is added to E(p), so an MSE's optimal price is often *higher* than a non-MSE's.
6. **Guard rails.** It refuses to answer with effective n < 5. Confidence is low, medium or high. It warns when the median L1 is below your cost, when the best price is barely above cost, and when the suggestion is above the buyer's estimate.

### Is it honest? (`backtest.py`)
Leave-one-out on real results, using only earlier comparables. Every priced bidder becomes a test case (their price, and whether they were L1). It reports the Brier score against a no-skill baseline and a reliability table (predicted vs actual win rate). **Run this on real harvested data before showing odds to users.** On the synthetic demo it scores a skill of about 0.4 over baseline. Real data will be noisier.

## Roadmap (step 4: ML, after the data exists)
Don't start step 4 until there are thousands of clean priced results per major category.
- **Quantile regression / gradient boosting (LightGBM)** for the L1 unit-price distribution, with features like category, log quantity, buyer org, state, month, bidder count, MSE share and estimate ratio. It replaces the comparables kernel when it beats it on `backtest`.
- **Bidder-aware model:** price distributions of the usual winners in a category or buyer ("Seller X bids ~4% under market at AIIMS").
- **Bidder-count prediction** from category, value and buyer history, feeding the field-size adjustment.
- **Calibration layer** (isotonic) on the win-odds output.

## Limits and rules (read before going live)
- **GeM terms:** results pages are public, but check GeM's terms of use before harvesting commercially. Keep the rate limits.
- **Reverse-auction detection is unverified** (`looks_reverse_auction`). Confirm the real GeM field on a known RA bid.
- **Competition law:** in July 2026 the CCI penalised a GeM bid-rigging hub-and-spoke cartel. This engine must only use **public results** and each vendor's **own** cost. Never use one customer's private bids or costs to advise another, and never tell two users bidding the same live tender anything about each other.
- **It's a range, not a promise.** History can't see a new aggressive entrant. Always show the comparables behind a suggestion.

## Layout
```
bidprice/
  models.py        Bidder, BidResult
  names.py         company-name matching
  money_left.py    step 1
  gem_parser.py    GeM result page parser
  harvester.py     step 2 nightly job (network injected, testable offline)
  normalize.py     category key, unit price, quality gates, outliers
  store.py         SQLite (schema mirrors docs/schema.sql for Postgres)
  comparables.py   weighted comparables
  odds.py          step 3 win-odds and expected-profit curve
  backtest.py      calibration check
  synthetic.py     SYNTHETIC demo data (never mix with real data)
  api.py, cli.py
```
