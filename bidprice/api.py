"""HTTP API (FastAPI). Run: uvicorn bidprice.api:app --reload

Any app (TenderEase or another) can call this service; it never needs that app's code.

  POST /money-left   {"vendor": "...", "refs": [...]?}
  POST /price-curve  {"title": "...", "quantity": 20, "unit_cost": 58000, "vendor_is_mse": true, ...}
  GET  /stats
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .comparables import Tender
from .money_left import money_left
from .normalize import clean_dataset
from .odds import price_curve
from .store import Store

app = FastAPI(title="Bid Price Engine", version="0.1.0")
DB = os.environ.get("BIDPRICE_DB", "bidprice.db")


def store() -> Store:
    return Store(DB)


class LeftIn(BaseModel):
    vendor: str = Field(min_length=2)
    refs: Optional[list[str]] = None


class CurveIn(BaseModel):
    title: str = Field(min_length=2)
    quantity: float = Field(gt=0)
    unit_cost: float = Field(gt=0)
    vendor_is_mse: bool = False
    expected_bidders: Optional[int] = Field(default=None, ge=1, le=100)
    organisation: Optional[str] = None
    state: Optional[str] = None
    estimated_value: Optional[float] = None
    include_curve: bool = True


@app.get("/stats")
def stats():
    return store().stats()


@app.post("/money-left")
def post_money_left(body: LeftIn):
    rs = store().all()
    if body.refs:
        want = {r.strip().upper() for r in body.refs}
        rs = [r for r in rs if r.ref.upper() in want]
    return money_left(rs, body.vendor)


@app.post("/price-curve")
def post_price_curve(body: CurveIn):
    data, report = clean_dataset(store().all())
    t = Tender(title=body.title, quantity=body.quantity, organisation=body.organisation, state=body.state,
               estimated_value=body.estimated_value, expected_bidders=body.expected_bidders)
    res = price_curve(t, data, unit_cost=body.unit_cost, vendor_is_mse=body.vendor_is_mse)
    if not res["ok"]:
        raise HTTPException(status_code=422, detail=res)
    if not body.include_curve:
        res.pop("curve", None)
    res["data_report"] = report
    return res
