"""SQLite store for the price dataset. Schema mirrors what a Postgres table would hold
(see docs/schema.sql), so it can move to Postgres without changing callers."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .models import BidResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
  ref             TEXT PRIMARY KEY,
  source          TEXT NOT NULL DEFAULT 'gem',
  title           TEXT,
  category        TEXT,
  quantity        REAL,
  ministry        TEXT,
  department      TEXT,
  organisation    TEXT,
  state           TEXT,
  end_at          TEXT,
  estimated_value REAL,
  reverse_auction INTEGER NOT NULL DEFAULT 0,
  schedule_wise   INTEGER NOT NULL DEFAULT 0,
  n_priced        INTEGER,
  l1_price        REAL,
  l1_name         TEXT,
  l2_price        REAL,
  unit_l1         REAL,
  bidders         TEXT NOT NULL DEFAULT '[]',
  result_url      TEXT,
  fetched_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_results_category ON results(category);
CREATE INDEX IF NOT EXISTS idx_results_end ON results(end_at);
CREATE TABLE IF NOT EXISTS harvest_log (
  query TEXT, page INTEGER, found INTEGER, saved INTEGER, at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


class Store:
    def __init__(self, path: str | Path = "bidprice.db"):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def has(self, ref: str) -> bool:
        return self.db.execute("SELECT 1 FROM results WHERE ref = ? AND n_priced > 0", (ref,)).fetchone() is not None

    def save(self, r: BidResult) -> None:
        d = r.to_dict()
        self.db.execute(
            """INSERT INTO results (ref, source, title, category, quantity, ministry, department, organisation, state, end_at,
                                   estimated_value, reverse_auction, schedule_wise, n_priced, l1_price, l1_name, l2_price, unit_l1,
                                   bidders, result_url, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(ref) DO UPDATE SET
                 title=COALESCE(excluded.title, title), category=COALESCE(excluded.category, category),
                 quantity=COALESCE(excluded.quantity, quantity), ministry=excluded.ministry, department=excluded.department,
                 organisation=excluded.organisation, state=COALESCE(excluded.state, state), end_at=excluded.end_at,
                 estimated_value=COALESCE(excluded.estimated_value, estimated_value), reverse_auction=excluded.reverse_auction,
                 schedule_wise=excluded.schedule_wise, n_priced=excluded.n_priced, l1_price=excluded.l1_price,
                 l1_name=excluded.l1_name, l2_price=excluded.l2_price, unit_l1=excluded.unit_l1, bidders=excluded.bidders,
                 result_url=COALESCE(excluded.result_url, result_url), fetched_at=CURRENT_TIMESTAMP""",
            (r.ref, r.source, r.title, r.category, r.quantity, r.ministry, r.department, r.organisation, r.state, d["end_at"],
             r.estimated_value, int(r.reverse_auction), int(r.schedule_wise), r.n_priced,
             r.l1.price if r.l1 else None, r.l1.name if r.l1 else None, r.l2.price if r.l2 else None, r.unit_l1,
             json.dumps(d["bidders"]), r.result_url),
        )
        self.db.commit()

    def log(self, query: str, page: int, found: int, saved: int) -> None:
        self.db.execute("INSERT INTO harvest_log (query, page, found, saved) VALUES (?,?,?,?)", (query, page, found, saved))
        self.db.commit()

    def all(self, category: str | None = None) -> list[BidResult]:
        sql, args = "SELECT * FROM results", ()
        if category:
            sql, args = sql + " WHERE category = ?", (category,)
        out = []
        for row in self.db.execute(sql, args):
            d = dict(row)
            d["bidders"] = json.loads(d["bidders"] or "[]")
            d["reverse_auction"], d["schedule_wise"] = bool(d["reverse_auction"]), bool(d["schedule_wise"])
            out.append(BidResult.from_dict(d))
        return out

    def stats(self) -> dict:
        row = self.db.execute(
            "SELECT COUNT(*) n, SUM(n_priced > 0) priced, COUNT(DISTINCT category) cats, MIN(end_at) first, MAX(end_at) last FROM results"
        ).fetchone()
        return dict(row)
