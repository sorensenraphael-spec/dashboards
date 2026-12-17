"""CME Lean Hogs, CFTC disaggregated COT by position date (2026-12-17).

Both series cover all maturities. Spreading is the CFTC matched count,
taken once. Use each report's own open interest for normalization.
"""
from __future__ import annotations

import datetime as dt
import logging

import requests

LOG = logging.getLogger(__name__)
CODE = "054642"
DATASETS = {"futures": "72hh-3qpy", "combined": "kh3c-gbw2"}
FIELDS = {"date": "report_date_as_yyyy_mm_dd", "oi": "open_interest_all",
          "long": "m_money_positions_long_all", "short": "m_money_positions_short_all",
          "spread": "m_money_positions_spread"}


def _history(dataset: str, today: dt.date) -> list[dict]:
    # Pull the whole series to include historical corrections. Never resample
    # to Tuesdays or deduplicate by week (twice weekly from December 2026).
    response = requests.get(
        f"https://publicreporting.cftc.gov/resource/{dataset}.json",
        params={"cftc_contract_market_code": CODE, "$select": ",".join(FIELDS.values()),
                "$order": FIELDS["date"], "$limit": 5000}, timeout=(5, 12))
    response.raise_for_status()
    rows = []
    for obj in response.json():
        date = dt.date.fromisoformat(obj[FIELDS["date"]][:10])
        row = {k: int(obj[field]) for k, field in FIELDS.items() if k != "date"}
        if date > today or (rows and date.isoformat() <= rows[-1]["date"]):
            raise ValueError("out of order, duplicate or future COT observation")
        if (min(row.values()) < 0 or not row["oi"] or
                max(row["long"], row["short"]) + row["spread"] > row["oi"]):
            raise ValueError(f"invalid position count on {date}")
        rows.append({"date": date.isoformat(), **row})
    if not rows or rows[0]["date"] != "2006-06-13" or len(rows) >= 5000:
        raise ValueError("incomplete or truncated CFTC history")
    return rows


def build_positioning(today: dt.date, previous: dict | None = None) -> dict:
    """A delay or outage in one report must not erase the other or stop HE."""
    reports = {}
    for name, dataset in DATASETS.items():
        old = (previous or {}).get(name, {})
        cached = old.get("rows", []) if old.get("dataset") == dataset else []
        try:
            rows = _history(dataset, today)
            if cached and (rows[-1]["date"] < cached[-1]["date"] or len(rows) < len(cached)):
                raise ValueError("CFTC history regressed")
            status = "ok"
        except Exception as exc:
            LOG.warning("HE COT %s refresh failed (%s), %d cached rows", name, exc, len(cached))
            rows, status = cached, ("cached" if cached else "unavailable")
        reports[name] = {"dataset": dataset, "status": status, "rows": rows}
    return reports
