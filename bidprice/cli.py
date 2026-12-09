"""Command line:

  bidprice harvest "laptop" --days 90             # step 2: read GeM results into the store
  bidprice import saved_pages/                   # step 2 (manual): result pages saved from a browser
  bidprice stats
  bidprice left --vendor "Om Infotech"            # step 1: money left on the table
  bidprice curve --title "Laptop - Notebook" --qty 20 --cost 58000 [--mse] [--bidders 5]   # step 3
  bidprice backtest                               # is the curve calibrated?
  bidprice demo                                   # load SYNTHETIC data into demo.db and run all three
"""
from __future__ import annotations

import argparse
import json
import sys

from .backtest import backtest
from .comparables import Tender
from .money_left import money_left
from .normalize import clean_dataset
from .odds import price_curve
from .store import Store


def _print(obj):
    json.dump(obj, sys.stdout, indent=2, ensure_ascii=False, default=str)
    print()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bidprice")
    ap.add_argument("--db", default="bidprice.db")
    sub = ap.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("harvest"); h.add_argument("query"); h.add_argument("--days", type=int, default=90)
    h.add_argument("--max", type=int, default=200); h.add_argument("--gap", type=float, default=2.0)
    im = sub.add_parser("import", help="read GeM result pages you saved from your browser"); im.add_argument("folder")
    te = sub.add_parser("import-tenderease", help="load a CSV export of TenderEase's tender_results"); te.add_argument("csv")
    sub.add_parser("market", help="how much winners leave between L1 and L2, across all results")
    sub.add_parser("quality", help="is the dataset good enough to price from / train on?")
    sub.add_parser("stats")
    l = sub.add_parser("left"); l.add_argument("--vendor", required=True)
    c = sub.add_parser("curve"); c.add_argument("--title", required=True); c.add_argument("--qty", type=float, required=True)
    c.add_argument("--cost", type=float, required=True, help="your landed unit cost, same basis as GeM total price")
    c.add_argument("--mse", action="store_true"); c.add_argument("--bidders", type=int); c.add_argument("--state")
    c.add_argument("--org"); c.add_argument("--full", action="store_true", help="include the whole curve")
    sub.add_parser("backtest")
    sub.add_parser("demo")
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        from .synthetic import generate
        st = Store("demo.db")
        for r in generate():
            st.save(r)
        data, _ = clean_dataset(st.all())
        print("== SYNTHETIC DATA: numbers are illustrative only ==")
        _print({"step1_money_left": money_left(st.all(), "Om Infotech Pvt Ltd")["summary"]})
        res = price_curve(Tender(title="Laptop - Notebook", quantity=20), data, unit_cost=58000, vendor_is_mse=True)
        res.pop("curve", None)
        _print({"step3_price_curve": res})
        _print({"backtest": backtest(data, max_cases=150)})
        return

    st = Store(a.db)
    if a.cmd == "harvest":
        from .harvester import GemHttp, harvest
        try:
            _print(harvest(st, a.query, days=a.days, max_results=a.max, http=GemHttp(gap_s=a.gap)))
        except OSError as e:
            sys.exit(f"GeM closed the connection ({type(e).__name__}). GeM refuses automated reads from this network. "
                     f"Use 'bidprice import <folder>' with result pages saved from your browser instead.")
    elif a.cmd == "import":
        from .importer import import_folder
        _print(import_folder(st, a.folder))
    elif a.cmd == "import-tenderease":
        from .tenderease_import import import_csv
        _print(import_csv(st, a.csv))
    elif a.cmd == "market":
        from .money_left import market_left
        _print(market_left(st.all()))
    elif a.cmd == "quality":
        from .report import quality_report
        _print(quality_report(st.all()))
    elif a.cmd == "stats":
        _print(st.stats())
    elif a.cmd == "left":
        _print(money_left(st.all(), a.vendor))
    elif a.cmd == "curve":
        data, report = clean_dataset(st.all())
        res = price_curve(Tender(title=a.title, quantity=a.qty, expected_bidders=a.bidders, state=a.state, organisation=a.org),
                          data, unit_cost=a.cost, vendor_is_mse=a.mse)
        if not a.full:
            res.pop("curve", None)
        res["data_report"] = report
        _print(res)
    elif a.cmd == "backtest":
        data, _ = clean_dataset(st.all())
        _print(backtest(data))


if __name__ == "__main__":
    main()
