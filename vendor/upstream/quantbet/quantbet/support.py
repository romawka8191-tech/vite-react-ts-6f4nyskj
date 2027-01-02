"""Training support belongs to a particular checkpoint, never just a team name."""

import csv
import hashlib
import json
from pathlib import Path

FROZEN = "ff5e87efc1bca9ef8ee2a38bccf1e097ea7012eae9cae0ed35cdc7bcefd319fd"
MAPPING = "3dae26990a2dd7f9d1e1949c4dc0a4af3f68a648ccb45453e6e5731d24fb7778"
WEIGHTS = "0b10b74ad3c4abdc03cbcc62a669030e7fe18f8c748c03912dfffd4a3e731f29"
SUPPORT = Path(__file__).resolve().parents[1] / "models/frozen-support.json"


def training_support(rows, teams):
    result = {t: {"count": 0, "last_kickoff": None} for t in teams}
    for row in rows:
        for column in ("home_team", "away_team"):
            item = result[row[column]]
            item["count"] += 1
            item["last_kickoff"] = str(row["date"])
    return result


def frozen_support():
    raw = SUPPORT.read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "8441ea8b4ad74fbe5b376f52e76ab467b3e39d0c754a76212548d2faeaf7173b"
    ):
        raise ValueError("Unexpected support table")
    info = json.loads(raw)
    if (info["runtime"], info["mappings"], info["weights"]) != (FROZEN, MAPPING, WEIGHTS):
        raise ValueError("Frozen support provenance mismatch")
    return info["teams"]


def reconstruct(root):
    """Reproduce the original 70% split only for the original weights."""
    source = root / "data/soccer_data_full.csv"
    with source.open(encoding="utf8") as file:
        rows = sorted(
            (
                r
                for r in csv.DictReader(file)
                if max(float(r[k]) for k in ("home_importance", "away_importance")) > 0.2
            ),
            key=lambda r: r["date"],
        )
    raw = (root / "models/mappings.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MAPPING or len(rows) != 4243:
        raise ValueError("Unexpected frozen training inputs")
    teams = training_support(rows[:2970], json.loads(raw)["teams"])
    return dict(
        runtime=FROZEN,
        mappings=MAPPING,
        weights=WEIGHTS,
        csv_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        teams=teams,
    )


if __name__ == "__main__":
    print(json.dumps(reconstruct(SUPPORT.parents[1]), sort_keys=True, indent=2))
