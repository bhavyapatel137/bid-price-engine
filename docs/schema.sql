-- Postgres version of bidprice/store.py SCHEMA

CREATE TABLE IF NOT EXISTS results (
  ref             TEXT PRIMARY KEY,
  source          TEXT NOT NULL DEFAULT 'gem',
  title           TEXT,
  category        TEXT,
  quantity        NUMERIC(18,2),
  ministry        TEXT,
  department      TEXT,
  organisation    TEXT,
  state           TEXT,
  end_at          TIMESTAMPTZ,
  estimated_value NUMERIC(18,2),
  reverse_auction BOOLEAN NOT NULL DEFAULT FALSE,
  schedule_wise   BOOLEAN NOT NULL DEFAULT FALSE,
  n_priced        INTEGER,
  l1_price        NUMERIC(18,2),
  l1_name         TEXT,
  l2_price        NUMERIC(18,2),
  unit_l1         NUMERIC(18,2),
  bidders         JSONB NOT NULL DEFAULT '[]',
  result_url      TEXT,
  fetched_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_results_category ON results(category);
CREATE INDEX IF NOT EXISTS idx_results_end ON results(end_at);
CREATE TABLE IF NOT EXISTS harvest_log (
  query TEXT, page INTEGER, found INTEGER, saved INTEGER, at TIMESTAMPTZ DEFAULT NOW()
);
