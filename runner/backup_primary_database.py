#!/usr/bin/env python3
"""Create a verifiable paper-only backup of QBA PostgreSQL state and immutable ledgers."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from export_prospective_forecasts import authorization_tokens, fetch_all, DEFAULT_BASE_URL

def fetch_state(base_url: str, timeout: int = 40) -> dict:
    url = base_url + "?" + urlencode({"backupState": "1"})
    last = None
    for token in authorization_tokens(timeout):
        request = Request(url, headers={
            "Authorization": "Bearer " + token,
            "Cache-Control": "no-cache",
            "User-Agent": "QBA-Primary-Backup/1.0",
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("ok") is not True or payload.get("storageBackend") != "supabase-postgres":
                raise RuntimeError("Unexpected primary-state export response")
            return payload["state"]
        except HTTPError as error:
            last = error
            if error.code == 401:
                continue
            raise
    raise RuntimeError("No authorized GitHub OIDC credential accepted for state backup") from last

def fetch_cache_page(base_url: str, offset: int, limit: int = 2, timeout: int = 40) -> dict:
    query = urlencode({"backupCache": "1", "offset": offset, "limit": limit})
    url = base_url + "?" + query
    last = None
    for token in authorization_tokens(timeout):
        request = Request(url, headers={
            "Authorization": "Bearer " + token,
            "Cache-Control": "no-cache",
            "User-Agent": "QBA-Primary-Backup/1.0",
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("ok") is not True or payload.get("storageBackend") != "supabase-postgres":
                raise RuntimeError("Unexpected research-cache export response")
            if not isinstance(payload.get("items"), list):
                raise RuntimeError("Research-cache export returned no items list")
            return payload
        except HTTPError as error:
            last = error
            if error.code == 401:
                continue
            raise
    raise RuntimeError("No authorized GitHub OIDC credential accepted for research-cache backup") from last


def fetch_all_research_cache(base_url: str, timeout: int = 40) -> list[dict]:
    items = []
    offset = 0
    seen_offsets = set()
    while True:
        if offset in seen_offsets:
            raise RuntimeError("Repeated research-cache pagination offset")
        seen_offsets.add(offset)
        page = fetch_cache_page(base_url, offset=offset, limit=2, timeout=timeout)
        items.extend(page["items"])
        if not page.get("hasMore"):
            break
        next_offset = page.get("nextOffset")
        if not isinstance(next_offset, int) or next_offset <= offset:
            raise RuntimeError("Invalid research-cache pagination cursor")
        offset = next_offset
    return items

def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def main() -> None:
    base = os.environ.get("QBA_FORECAST_EXPORT_URL") or DEFAULT_BASE_URL
    out = Path(os.environ.get("QBA_BACKUP_DIR", "/tmp/qba-primary-backup"))
    out.mkdir(parents=True, exist_ok=True)
    state = fetch_state(base)
    research_cache = fetch_all_research_cache(base)
    (out / "agent-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with (out / "research-cache.jsonl").open("w", encoding="utf-8") as handle:
        for row in research_cache:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    counts = {"researchCache": len(research_cache)}
    for kind in ("forecasts", "odds", "settlements"):
        rows = fetch_all(base, kind, limit=1000, timeout=40, retries=8, retry_delay=5)
        path = out / (kind + ".jsonl")
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
        counts[kind] = len(rows)
    files = {}
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "manifest.json":
            files[path.name] = {"sha256": sha(path), "bytes": path.stat().st_size}
    manifest = {
        "schemaVersion": 1,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "source": "QBA primary PostgreSQL via authenticated API",
        "mode": "paper_research_only",
        "executionEnabled": False,
        "realMoneyExecution": False,
        "stateKeys": sorted(state.keys()) if isinstance(state, dict) else [],
        "ledgerRecords": counts,
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"backup": "complete", "ledgerRecords": counts, "files": files, "paperOnly": True}, ensure_ascii=False))

if __name__ == "__main__":
    main()
