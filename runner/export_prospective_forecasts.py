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
    request = Request(url, headers={"User-Agent": "QBA-Prospective-Evaluator/1.0", "Cache-Control": "no-cache"})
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
