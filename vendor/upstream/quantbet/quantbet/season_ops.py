"""Host plumbing: no upcoming-fixture download. Only the results task accesses external score sources."""

import argparse
import csv
import json
import os
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

from .epl import snapshot
from .season_runner import FIELDS, source_rows


def project(db, sql, dest):
    # Root-owned output directory, separate from the app user's writable ledger.
    # Publish only allowlisted columns from a reviewed SELECT, not a raw database copy.
    dest = Path(dest)
    if Path(db).resolve() == dest.resolve():
        raise ValueError("Projection must be separate from QuantData")
    if (
        Path(sql).resolve() == Path("/etc/quantbet/source.sql")
        and Path(sql).read_bytes()
        != (Path(__file__).resolve().parents[1] / "deploy/azure/source.sql").read_bytes()
    ):
        raise ValueError("Installed projection differs from the reviewed query")
    rows = source_rows(db, sql)
    fields = sorted(FIELDS)
    tmp = tempfile.NamedTemporaryFile(dir=dest.parent, delete=False)
    tmp.close()
    try:
        with sqlite3.connect(tmp.name) as cx:
            cx.execute("create table evidence(" + ",".join(fields) + ")")
            cx.executemany(
                "insert into evidence values(" + ",".join(["?"] * len(fields)) + ")",
                [[r[f] for f in fields] for r in rows],
            )
        os.chmod(tmp.name, 0o640)
        os.replace(tmp.name, dest)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    print(f"Projected {len(rows)} cached QuantData records; zero provider calls.")


def refresh_epl(directory):
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for season in ("2324", "2425", "2526", "2627"):
        p = d / f"epl-{season}.csv"
        if season == "2627" or not p.exists():
            url = f"https://www.football-data.co.uk/mmz4281/{season}/E0.csv"
            with urlopen(url, timeout=30) as resp:
                data = resp.read(3_000_001)
            if len(data) > 3_000_000:
                raise ValueError("unexpected results file size")
            text = data.decode("utf-8-sig")
            parsed = list(csv.DictReader(text.splitlines()))
            if (
                not parsed
                or any(r["Div"] != "E0" for r in parsed)
                or not any(r["FTHG"].isdigit() for r in parsed)
            ):
                raise ValueError("malformed EPL results")
            if p.exists():
                old = list(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines()))
                if len(parsed) < len(old):
                    raise ValueError("refusing truncated results download")
            t = p.with_suffix(".new")
            t.write_bytes(data)
            t.replace(p)
        paths.append(p)
    latest = d / "latest.json"
    obj = snapshot(paths, latest)
    # Preserve the precise scores used by any decision when a result is corrected.
    archive = d / "snapshots"
    archive.mkdir(exist_ok=True)
    from .epl import digest

    sha = digest(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())
    shutil.copyfile(latest, archive / (sha + ".json"))
    print(f"{len(obj['rows'])} completed results at {datetime.now(UTC).isoformat()}")


def refresh(directory, ledger=None):
    from .competition_scores import refresh as refresh_competitions

    failures = []
    for job, args in ((refresh_epl, (directory,)), (refresh_competitions, (directory, ledger))):
        try:
            job(*args)
        except Exception as exc:
            failures.append(f"{job.__module__}.{job.__name__}: {exc}")
    if failures:
        raise RuntimeError(" | ".join(failures))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="cmd", required=True)
    q = subs.add_parser("project")
    for k in ("source", "sql", "dest"):
        q.add_argument("--" + k, required=True)
    q = subs.add_parser("refresh")
    q.add_argument("directory")
    q.add_argument("--ledger")
    args = p.parse_args()
    if args.cmd == "project":
        project(args.source, args.sql, args.dest)
    else:
        refresh(args.directory, args.ledger)
