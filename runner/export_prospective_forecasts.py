#!/usr/bin/env python3
"""Fetch the three append-only forecast ledgers and score only settled forward forecasts."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from evaluate_prospective_forecasts import evaluate_forecast_ledgers

DEFAULT_BASE_URL = "https://quantum-betting-analytics.vercel.app/api/forecast-export"
KINDS = ("forecasts", "odds", "settlements")


def fetch_page(base_url: str, kind: str, cursor: str | None, limit: int, timeout: int) -> dict:
    query = {"kind": kind, "limit": limit}
    if cursor:
        query["cursor"] = cursor
    url = base_url + "?" + urlencode(query)
    token = os.environ.get("QBA_FORECAST_EXPORT_TOKEN")
    if not token:
        raise RuntimeError("QBA_FORECAST_EXPORT_TOKEN is required; use the same protected secret as Vercel CRON_SECRET.")
    request = Request(url, headers={"User-Agent": "QBA-Prospective-Evaluator/1.0", "Cache-Control": "no-cache", "Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("ok") is not True or payload.get("schemaVersion") != 1 or payload.get("kind") != kind:
        raise ValueError(f"Unexpected export response for {kind}: {payload}")
    if not isinstance(payload.get("records"), list):
        raise ValueError(f"Export response for {kind} did not contain records")
    return payload


def fetch_all(base_url: str, kind: str, limit: int = 20, timeout: int = 40, retries: int = 8, retry_delay: float = 10.0) -> list[dict]:
    records: list[dict] = []
    cursor = None
    seen_cursors = set()
    while True:
        last_error = None
        for attempt in range(retries + 1):
            try:
                page = fetch_page(base_url, kind, cursor, limit, timeout)
                last_error = None
                break
            except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as error:
                last_error = error
                if attempt >= retries:
                    raise RuntimeError(f"Could not export {kind} after {retries + 1} attempts: {error}") from error
                time.sleep(retry_delay)
        if last_error:
            raise RuntimeError(f"Could not export {kind}: {last_error}")
        records.extend(page["records"])
        if not page.get("hasMore"):
            break
        next_cursor = page.get("cursor")
        if not next_cursor or next_cursor in seen_cursors:
            raise RuntimeError(f"Invalid or repeating pagination cursor for {kind}")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return records


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.environ.get("QBA_FORECAST_EXPORT_URL", DEFAULT_BASE_URL))
    parser.add_argument("--out", default="runner/prospective_forecast_evaluation.json")
    parser.add_argument("--out-dir", default="/tmp/qba-prospective-ledgers")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--timeout", type=int, default=40)
    parser.add_argument("--retries", type=int, default=8)
    parser.add_argument("--retry-delay", type=float, default=10.0)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    ledgers = {}
    export_counts = {}
    for kind in KINDS:
        records = fetch_all(args.base_url, kind, max(1, min(50, args.limit)), args.timeout, args.retries, args.retry_delay)
        ledgers[kind] = records
        export_counts[kind] = len(records)
        write_jsonl(out_dir / f"{kind}.jsonl", records)

    report = evaluate_forecast_ledgers(
        ledgers["forecasts"], ledgers["odds"], ledgers["settlements"], bootstrap_iterations=2000
    )
    report["export"] = {
        "source": args.base_url,
        "records": export_counts,
        "immutableLedgers": True,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "forecasts": report["forecastRecords"],
        "settled": report["settledForecasts"],
        "pending": report["pendingForecasts"],
        "brier": report["brier"],
        "logLoss": report["logLoss"],
        "roi": report["roi"],
        "roiBets": report["roiBets"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
