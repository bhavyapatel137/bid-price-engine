import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from bidprice.backtest import backtest
from bidprice.comparables import Tender, effective_n, find
from bidprice.gem_parser import parse_result_page
from bidprice.harvester import harvest, result_path
from bidprice.models import Bidder, BidResult
from bidprice.money_left import money_left, outcome_for
from bidprice.names import same_company
from bidprice.normalize import category_key, clean_dataset, quality_flags
from bidprice.odds import price_curve
from bidprice.store import Store
from bidprice.synthetic import generate

FIX = Path(__file__).parent / "fixtures"


def res(ref, prices, qty=10, names=None, **kw):
    names = names or [f"Seller {i}" for i in range(len(prices))]
    bs = [Bidder(name=n, price=p, rank=f"L{i + 1}") for i, (n, p) in enumerate(sorted(zip(names, prices), key=lambda x: x[1]))]
    return BidResult(ref=ref, title=kw.pop("title", "Office Chair"), category=kw.pop("category", "office chair"), quantity=qty,
                     bidders=bs, end_at=kw.pop("end_at", datetime(2026, 11, 1, tzinfo=timezone.utc)), **kw)


# ---- names ----
def test_same_company_variants():
    assert same_company("M/S Om Infotech Pvt. Ltd.", "OM INFOTECH PRIVATE LIMITED")
    assert same_company("Shree Enterprises", "shree enterprises")
    assert not same_company("Shree Enterprises", "Shree Traders")
    assert not same_company("", "x")


# ---- parser ----
def test_parse_result_page():
    r = parse_result_page((FIX / "gem_result.html").read_text())
    assert r.ref == "GEM/2026/B/6543210"
    assert r.organisation == "Indian Institute of Technology"
    assert r.end_at.year == 2026 and r.end_at.month == 10
    assert r.l1.name == "SHREE TRADERS PVT LTD" and r.l1.price == 980000 and r.l1.mse is True
    assert r.l2.name == "OM INFOTECH" and r.l2.price == 1050000 and r.l2.mse is False
    bad = [b for b in r.bidders if b.name == "BAD BIDDER LLP"][0]
    assert bad.price is None and bad.status == "Disqualified"


# ---- step 1 ----
def test_money_left_won_lost_single():
    won = res("A", [100_000, 112_000, 130_000], names=["Us Pvt Ltd", "B", "C"])
    o = outcome_for(won, "US PRIVATE LIMITED")
    assert o.status == "won" and o.headroom == 12_000 and o.headroom_pct == 12.0 and o.headroom_unit == 1200

    lost = res("B", [100_000, 110_000], names=["Rival", "Us Pvt Ltd"])
    o = outcome_for(lost, "Us")
    assert o.status == "lost_price" and o.gap_pct == 10.0 and o.in_mse_band is True and o.our_rank == "L2"

    single = res("C", [90_000], names=["Us Pvt Ltd"])
    assert outcome_for(single, "Us").status == "single_bidder_win"
    assert outcome_for(single, "Someone else").status == "not_found"


def test_money_left_technical_and_summary():
    r = res("D", [100_000], names=["Rival"])
    r.bidders.append(Bidder(name="Us Pvt Ltd", price=None, status="Disqualified"))
    assert outcome_for(r, "Us").status == "lost_technical"

    rs = [res(f"W{i}", [100_000, 120_000], names=["Us", "X"]) for i in range(3)] + \
         [res(f"L{i}", [100_000, 103_000], names=["X", "Us"]) for i in range(3)]
    s = money_left(rs, "Us")["summary"]
    assert s["counts"]["won"] == 3 and s["money_left_total"] == 60_000
    assert s["median_headroom_pct"] == 20.0 and s["median_loss_gap_pct"] == 3.0
    assert "underpricing" in s["nudge"]


def test_reverse_auction_excluded_from_summary():
    r = res("RA", [100_000, 150_000], names=["Us", "X"], reverse_auction=True)
    s = money_left([r], "Us")["summary"]
    assert s["counts"]["won"] == 0 and s["counts"]["reverse_auction_excluded"] == 1


# ---- step 2 ----
def test_category_and_flags():
    assert category_key("Laptop - Notebook (V2)") == "laptop notebook"
    r = res("Q", [100], qty=None)
    assert "no_quantity" in quality_flags(r)


def test_clean_dataset_drops_outliers_and_ra():
    rs = [res(f"N{i}", [1000 + i * 10, 1100], qty=10) for i in range(10)]
    rs.append(res("TYPO", [1000, 1100], qty=10_000))       # quantity typo -> unit price 1000x off
    rs.append(res("RA", [1000, 1100], reverse_auction=True))
    keep, rep = clean_dataset(rs)
    refs = {r.ref for r in keep}
    assert "TYPO" not in refs and "RA" not in refs and len(keep) == 10
    assert rep["dropped"]["unit_price_outlier"] == 1 and rep["dropped"]["reverse_auction"] == 1


def test_store_roundtrip(tmp_path):
    st = Store(tmp_path / "t.db")
    r = res("GEM/2026/B/1", [100, 120], names=["A", "B"])
    st.save(r)
    back = st.all()[0]
    assert back.l1.name == "A" and back.l2.price == 120 and st.has("GEM/2026/B/1")


class FakeHttp:
    def __init__(self, docs, page):
        self.docs, self.page, self.urls = docs, page, []

    def search(self, query, page, a, b):
        return {"docs": self.docs if page == 1 else []}

    def get(self, url):
        self.urls.append(url)
        return self.page


def test_harvest_filters_and_saves(tmp_path):
    page = (FIX / "gem_result.html").read_text()
    docs = [
        {"b_bid_number": ["GEM/2026/B/6543210"], "b_id": [11], "b_bid_type": [1], "b_buyer_status": [3], "bd_category_name": ["Office Chair"], "b_total_quantity": [10]},
        {"b_bid_number": ["GEM/2026/R/1"], "b_id": [12], "b_bid_type": [2], "b_buyer_status": [3]},          # RA itself
        {"b_bid_number": ["GEM/2026/B/2"], "b_id": [13], "b_bid_type": [1], "b_buyer_status": [1]},          # not opened
        {"b_bid_number": ["GEM/2026/B/3"], "b_id": [14], "b_bid_type": [1], "b_buyer_status": [3], "b_eval_type": [1]},  # schedule-wise
    ]
    st = Store(tmp_path / "h.db")
    http = FakeHttp(docs, page)
    out = harvest(st, "chair", http=http, log=lambda *_: None)
    assert out["saved"] == 1 and out["skipped"] == 3 and len(http.urls) == 1
    r = st.all()[0]
    assert r.quantity == 10 and r.category == "office chair" and r.unit_l1 == 98_000
    # second run does not re-read a priced result
    out2 = harvest(st, "chair", http=FakeHttp(docs, page), log=lambda *_: None)
    assert out2["saved"] == 0


def test_result_path():
    assert result_path({"ba_is_single_packet": [1]}) == "getSinglePacketResultView"
    assert result_path({}) == "getBidResultView"
    assert result_path({"b_eval_type": [2]}) is None


# ---- step 3 ----
@pytest.fixture(scope="module")
def synth():
    data, _ = clean_dataset(generate(n=500, seed=3))
    return data


def test_curve_shape_and_suggestions(synth):
    r = price_curve(Tender(title="Office Chair", quantity=20), synth, unit_cost=5800)
    assert r["ok"]
    ps = [x["p_win"] for x in r["curve"]]
    assert all(a >= b - 1e-12 for a, b in zip(ps, ps[1:])), "win odds must fall as price rises"
    s = {x["label"]: x for x in r["suggestions"]}
    assert s["safe"]["unit_price"] <= s["aggressive"]["unit_price"]
    assert s["safe"]["p_win"] >= 0.70 and s["aggressive"]["p_win"] >= 0.35
    best = max(r["curve"], key=lambda x: x["expected_profit"])
    assert s["best"]["unit_price"] == best["unit_price"]
    assert r["market"]["unit_l1_p25"] <= r["market"]["unit_l1_median"] <= r["market"]["unit_l1_p75"]


def test_more_rivals_lower_odds(synth):
    few = price_curve(Tender(title="Office Chair", quantity=20, expected_bidders=2), synth, unit_cost=5800)
    many = price_curve(Tender(title="Office Chair", quantity=20, expected_bidders=10), synth, unit_cost=5800)
    pf = {x["unit_price"]: x["p_win"] for x in few["curve"]}
    for x in many["curve"]:
        if x["unit_price"] in pf:
            assert x["p_win"] <= pf[x["unit_price"]] + 1e-12


def test_cost_above_market_warns(synth):
    r = price_curve(Tender(title="Office Chair", quantity=20), synth, unit_cost=9000)
    assert any("BELOW your unit cost" in w for w in r["warnings"])


def test_mse_adds_value(synth):
    t = Tender(title="Office Chair", quantity=20)
    plain = price_curve(t, synth, unit_cost=5800)
    mse = price_curve(t, synth, unit_cost=5800, vendor_is_mse=True)
    assert max(x["expected_profit"] for x in mse["curve"]) >= max(x["expected_profit"] for x in plain["curve"])


def test_too_few_comparables():
    r = price_curve(Tender(title="Hydraulic excavator", quantity=1), [res("X", [100, 120])], unit_cost=50)
    assert r["ok"] is False


def test_effective_n_and_weights(synth):
    comps = find(Tender(title="Office Chair", quantity=20), synth)
    assert comps and all(0 < c.weight <= 1 for c in comps)
    assert 1 <= effective_n(comps) <= len(comps)


def test_backtest_beats_baseline(synth):
    b = backtest(synth, max_cases=120)
    assert b["ok"] and b["brier"] < b["brier_baseline"]


# ---- API ----
def test_api(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import bidprice.api as api
    db = tmp_path / "api.db"
    st = Store(db)
    for r in generate(n=300, seed=5):
        st.save(r)
    monkeypatch.setattr(api, "DB", str(db))
    c = TestClient(api.app)
    assert c.get("/stats").json()["n"] == 300
    j = c.post("/money-left", json={"vendor": "Om Infotech Pvt Ltd"}).json()
    assert j["summary"]["counts"]["won"] >= 1
    j = c.post("/price-curve", json={"title": "LED Light", "quantity": 100, "unit_cost": 400, "include_curve": False}).json()
    assert j["ok"] and "curve" not in j and len(j["suggestions"]) >= 1
    assert c.post("/price-curve", json={"title": "Submarine", "quantity": 1, "unit_cost": 1}).status_code == 422


def test_import_saved_pages(tmp_path):
    from bidprice.importer import import_folder
    (tmp_path / "r.html").write_text((FIX / "gem_result.html").read_text(), encoding="utf-8")
    (tmp_path / "bids.csv").write_text("ref,title,quantity\nGEM/2026/B/6543210,Office Chair,10\n", encoding="utf-8")
    (tmp_path / "junk.html").write_text("<html>not a result</html>", encoding="utf-8")
    st = Store(tmp_path / "i.db")
    out = import_folder(st, tmp_path)
    assert out["saved"] == 1 and out["skipped"] == 1
    assert st.all()[0].unit_l1 == 98_000


def test_tenderease_csv(tmp_path):
    import csv, json
    from bidprice.tenderease_import import import_csv
    f = tmp_path / "tr.csv"
    with f.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["source", "ref", "title", "stage", "sellers", "ranking", "quantity", "end_at", "organisation"])
        w.writeheader()
        w.writerow({"source": "gem", "ref": "GEM/2026/B/1", "title": "Office Chair", "stage": "financial", "quantity": "10",
                    "end_at": "2026-10-14T09:30:00+00:00", "organisation": "IIT",
                    "sellers": json.dumps([{"name": "A", "status": "Qualified", "mse_mii": "MSE"}, {"name": "C", "status": "Disqualified", "mse_mii": None}]),
                    "ranking": json.dumps([{"rank": "L1", "name": "A", "price": 1000, "note": None}, {"rank": "L2", "name": "B", "price": 1100, "note": None}])})
        w.writerow({"source": "gem", "ref": "GEM/2026/B/2", "title": "X", "stage": "technical", "sellers": "[]", "ranking": "[]"})
        w.writerow({"source": "worldbank", "ref": "WB1", "title": "Y", "stage": "financial", "sellers": "[]", "ranking": "[]"})
    st = Store(tmp_path / "te.db")
    out = import_csv(st, f)
    assert out == {"rows": 3, "saved": 1, "no_prices": 1, "other_source": 1, "no_quantity": 0}
    r = st.all()[0]
    assert r.l1.name == "A" and r.l1.mse is True and r.l2.price == 1100 and r.unit_l1 == 100
    assert any(b.name == "C" and b.status == "Disqualified" for b in r.bidders)


def test_multi_item_and_market_left():
    from bidprice.normalize import is_multi_item
    from bidprice.money_left import market_left
    assert is_multi_item("A4 Printer (MFP),Entry and Mid Level Desktop Computer,Laptop - Notebook")
    assert not is_multi_item("Entry and Mid Level Laptop - Notebook")
    m = market_left([res("A", [100, 110]), res("B", [100, 130]), res("C", [100])])
    assert m["results"] == 2 and m["total_left_by_winners"] == 40 and m["single_bidder"] == 1
