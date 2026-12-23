#!/usr/bin/env python3
"""Verify the exact QuantBet frozen PIT model bundle pinned by forecast-journal.js.

This is a read-only integrity check. It downloads the artifacts from immutable Git
commits, verifies their SHA-256 digests, and checks cross-file provenance metadata.
It does not train, alter, or deploy a model and cannot enable real-money execution.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MODEL_SOURCE_COMMIT = "308794c89ec12ce8893c11264321b219f722f5bd"
TRAINING_DATA_SOURCE_COMMIT = "e88528ccb39e273983158df9d2e8eeae228b6c61"

EXPECTED = {
    "weights": "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2",
    "mappings": "21586c513b1916b90718364fde86d8e88ba4f1c9f0dfb86c253302207c62650b",
    "runtime": "66670cc960762490171a2332cdd743bc941c739a5f286ed65e961144f76c3fcb",
    "support": "812733b49214b0a71ba43518db3a310e80c2f3d2aa7b4026a52829df2d1a2d0a",
    "training_data": "946a85765810f8cb4ac0dbe312ff56ab793df9b0a9e3acaa5d161ed0bc3a5b11",
}

MODEL_BASE = (
    "https://raw.githubusercontent.com/romawka8191-tech/"
    "vite-react-ts-6f4nyskj/"
    + MODEL_SOURCE_COMMIT
    + "/vendor/upstream/quantbet/models/"
)
DATA_URL = (
    "https://raw.githubusercontent.com/romawka8191-tech/"
    "vite-react-ts-6f4nyskj/"
    + TRAINING_DATA_SOURCE_COMMIT
    + "/vendor/upstream/quantbet/data/soccer_data_full.csv"
)

URLS = {
    "weights": MODEL_BASE + "weights.pth",
    "mappings": MODEL_BASE + "mappings.json",
    "runtime": MODEL_BASE + "frozen-v2-runtime.json.gz",
    "support": MODEL_BASE + "frozen-support.json",
    "training_data": DATA_URL,
}


class VerificationError(RuntimeError):
    pass


def fetch_bytes(url: str, timeout: int = 90) -> bytes:
    request = Request(
        url,
        headers={"User-Agent": "QBA-Frozen-PIT-Integrity-Check/1.0"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise VerificationError(f"HTTP {response.status} for {url}")
            return response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise VerificationError(f"Could not fetch pinned artifact {url}: {exc}") from exc


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify() -> dict:
    artifacts: dict[str, bytes] = {}
    report = {
        "status": "failed",
        "modelSourceCommit": MODEL_SOURCE_COMMIT,
        "trainingDataSourceCommit": TRAINING_DATA_SOURCE_COMMIT,
        "artifacts": {},
        "checks": {},
        "executionEnabled": False,
        "realMoneyExecution": False,
    }

    for name, url in URLS.items():
        data = fetch_bytes(url)
        actual = sha256(data)
        expected = EXPECTED[name]
        report["artifacts"][name] = {
            "sha256": actual,
            "expectedSha256": expected,
            "bytes": len(data),
            "verified": actual == expected,
        }
        if actual != expected:
            raise VerificationError(
                f"{name} SHA-256 mismatch: expected {expected}, got {actual}"
            )
        artifacts[name] = data

    mappings = json.loads(artifacts["mappings"].decode("utf-8"))
    runtime = json.loads(gzip.decompress(artifacts["runtime"]).decode("utf-8"))
    support = json.loads(artifacts["support"].decode("utf-8"))

    checks = {
        "runtimeSchema": runtime.get("schema") == 1,
        "runtimeWeightsIdentity": runtime.get("weights_sha256") == EXPECTED["weights"],
        "runtimeMappingsIdentity": runtime.get("mappings_sha256") == EXPECTED["mappings"],
        "supportRuntimeIdentity": support.get("runtime") == EXPECTED["runtime"],
        "supportWeightsIdentity": support.get("weights") == EXPECTED["weights"],
        "supportMappingsIdentity": support.get("mappings") == EXPECTED["mappings"],
        "supportTrainingDataIdentity": support.get("csv_sha256") == EXPECTED["training_data"],
        "mappingsHaveTeams": isinstance(mappings.get("teams"), dict) and len(mappings["teams"]) > 0,
        "mappingsHaveLeagues": isinstance(mappings.get("leagues"), dict) and len(mappings["leagues"]) > 0,
        "runtimeHasWeights": isinstance(runtime.get("weights"), dict) and len(runtime["weights"]) > 0,
        "supportHasTeams": isinstance(support.get("teams"), dict) and len(support["teams"]) > 0,
    }
    report["checks"] = checks
    report["teamCount"] = len(mappings.get("teams", {}))
    report["leagueCount"] = len(mappings.get("leagues", {}))
    report["runtimeTensorCount"] = len(runtime.get("weights", {}))
    report["supportTeamCount"] = len(support.get("teams", {}))

    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise VerificationError("Cross-artifact provenance checks failed: " + ", ".join(failed))

    report["status"] = "verified"
    return report


def main() -> int:
    try:
        report = verify()
    except Exception as exc:
        print(json.dumps({
            "status": "failed",
            "error": str(exc),
            "executionEnabled": False,
            "realMoneyExecution": False,
        }, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
