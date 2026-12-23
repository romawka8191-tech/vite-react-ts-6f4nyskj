from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from quantbet.train import train

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "rebuild-output"
OUT.mkdir(exist_ok=True)
WEIGHTS = OUT / "weights.pth"
MAPPINGS = OUT / "mappings.json"

EXPECTED_DATA_SHA256 = "946a85765810f8cb4ac0dbe312ff56ab793df9b0a9e3ac05aa5d161ed0bc3a5b11"
EXPECTED_WEIGHTS_SHA256 = "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2"
EXPECTED_MAPPINGS_SHA256 = "21586c513b1916b90718364fde86d8e88ba4f1c9f0dfb86c253302207c62650b"
UPSTREAM_COMMIT = "a0c232493f9946d1795cca8af1bf8eff89180172"

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

csv_path = ROOT / "data" / "soccer_data_full.csv"
data_sha = sha(csv_path)
df = pd.read_csv(csv_path)
print("Upstream commit:", UPSTREAM_COMMIT)
print("Python:", platform.python_version())
print("PyTorch:", torch.__version__)
print("NumPy:", np.__version__)
print("Pandas:", pd.__version__)
print("Training CSV rows:", len(df))
print("Training CSV SHA-256:", data_sha)

if len(df) != 4519:
    raise SystemExit(f"STOP: expected 4519 CSV rows, found {len(df)}")
if data_sha != EXPECTED_DATA_SHA256:
    raise SystemExit("STOP: training CSV hash differs from the independently audited input; no model trained")

torch.set_num_threads(2)
report = train(
    csv_path=csv_path,
    model_path=WEIGHTS,
    mappings_path=MAPPINGS,
    variant="full",
)
weights_sha = sha(WEIGHTS)
mappings_sha = sha(MAPPINGS)
result = {
    "status": "trained_candidate_only",
    "upstream_commit": UPSTREAM_COMMIT,
    "python": platform.python_version(),
    "torch": torch.__version__,
    "numpy": np.__version__,
    "pandas": pd.__version__,
    "training_rows": len(df),
    "training_csv_sha256": data_sha,
    "weights_sha256": weights_sha,
    "mappings_sha256": mappings_sha,
    "expected_weights_sha256": EXPECTED_WEIGHTS_SHA256,
    "expected_mappings_sha256": EXPECTED_MAPPINGS_SHA256,
    "weights_match": weights_sha == EXPECTED_WEIGHTS_SHA256,
    "mappings_match": mappings_sha == EXPECTED_MAPPINGS_SHA256,
    "training_report": report,
    "production_changed": False,
    "frozen_identity_changed": False,
}
(OUT / "rebuild-report.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print(json.dumps({
    "weights_sha256": weights_sha,
    "mappings_sha256": mappings_sha,
    "weights_match": result["weights_match"],
    "mappings_match": result["mappings_match"],
}, indent=2))
