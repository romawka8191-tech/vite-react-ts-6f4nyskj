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

DEFAULT_BASE_URL = "https://quantum-betting-analytics.vercel.app/api/agents"
KINDS = ("forecasts", "odds", "settlements")


def github_actions_oidc_token(timeout: int) -> str | None:
    """Request a short-lived GitHub Actions OIDC token for the QBA export audience."""
    endpoint = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    request_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not endpoint or not request_token:
        return None

    separator = "&" if "?" in endpoint else "?"
    url = endpoint + separator + urlencode({"audience": "qba-forecast-export"})
    request = Request(
        url,
        headers={
            "Authorization": f"Bearer {request_token}",
            "Accept": "application/json",
            "User-Agent": "QBA-Prospective-Evaluator/1.0",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    token = payload.get("value")
    if not isinstance(token, str) or not token:
        raise RuntimeError("GitHub Actions OIDC endpoint returned no token")
    return token


def authorization_tokens(timeout: int) -> list[str]:
    """Prefer a scoped, short-lived GitHub OIDC token; retain the legacy secret as fallback."""
    candidates: list[str] = []
    supplied_oidc = os.environ.get("QBA_GITHUB_OIDC_TOKEN")
    if supplied_oidc:
        candidates.append(supplied_oidc)
    elif os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL") and os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        try:
            token = github_actions_oidc_token(timeout)
            if token:
                candidates.append(token)
        except Exception:
            # The protected legacy token remains a fallback during OIDC rollout.
            pass

    legacy_token = os.environ.get("QBA_FORECAST_EXPORT_TOKEN")
    if legacy_token and legacy_token not in candidates:
        candidates.append(legacy_token)
    if not candidates:
        raise RuntimeError(
            "No export credential is available: GitHub Actions OIDC is unavailable and "
            "QBA_FORECAST_EXPORT_TOKEN is not configured."
        )
    return candidates


def fetch_page(base_url: str, kind: str, cursor: str | None, limit: int, timeout: int) -> dict:
    query = {"ledgerKind": kind, "limit": limit}
    if cursor:
        query["cursor"] = cursor
    url = base_url + "?" + urlencode(query)
    tokens = authorization_tokens(timeout)
    payload = None
    last_unauthorized = None

    for index, token in enumerate(tokens):
        request = Request(
            url,
            headers={
                "User-Agent": "QBA-Prospective-Evaluator/1.0",
                "Cache-Control": "no-cache",
                "Authorization": f"Bearer {token}",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as error:
            if error.code == 401 and index + 1 < len(tokens):
                last_unauthorized = error
                continue
            raise

    if payload is None:
        raise last_unauthorized or RuntimeError("No authorized export credential was accepted")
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
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--timeout", type=int, default=40)
    parser.add_argument("--retries", type=int, default=8)
    parser.add_argument("--retry-delay", type=float, default=10.0)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    ledgers = {}
    export_counts = {}
    for kind in KINDS:
        records = fetch_all(args.base_url, kind, max(1, min(1000, args.limit)), args.timeout, args.retries, args.retry_delay)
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
