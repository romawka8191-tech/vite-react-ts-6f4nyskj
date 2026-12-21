#!/usr/bin/env python3
"""Package pinned, license-reviewed upstream sources for a reproducible QBA vendor snapshot."""
from __future__ import annotations
import json, shutil, sys, tempfile, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
MANIFEST=json.loads((ROOT/"manifest.json").read_text(encoding="utf-8"))
SOURCE_ROOT=Path(sys.argv[1] if len(sys.argv)>1 else "/tmp/qba-upstreams")
OUTPUT=Path(sys.argv[2] if len(sys.argv)>2 else "/tmp/qba-upstream-sources.zip")
SKIP={".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
      ".venv", "venv", "node_modules", "dist", "build", ".tox", ".idea"}
def ignore(directory, names):
    # Keep every tracked source/data/model artifact, including CSV/Parquet datasets,
    # SQLite ledgers, archives and PyTorch/ONNX checkpoints. Only transient build
    # products, caches and VCS metadata are excluded.
    return {n for n in names if n in SKIP or n.endswith((".pyc",".pyo"))}

with tempfile.TemporaryDirectory() as temp:
    staging=Path(temp)/"upstream"
    staging.mkdir()
    included=[]
    missing=[]
    for spec in MANIFEST["sources"]:
        src=SOURCE_ROOT/spec["id"]
        if not src.is_dir():
            missing.append({"id":spec["id"],"repo":spec["repo"],"reason":"Pinned source checkout was not available in this runner cycle."})
            continue
        dst=staging/spec["id"]
        dst.mkdir()
        if spec["probe"]=="docs_only":
            allowed={"README.md","LICENSE","LICENSE.md","LICENSE.txt","COPYING","docs","examples","schemas"}
            for name in allowed:
                p=src/name
                if p.is_dir(): shutil.copytree(p,dst/name,ignore=ignore)
                elif p.is_file(): shutil.copy2(p,dst/name)
            (dst/"QBA_SOURCE_NOTICE.txt").write_text(
                "Documentation/examples snapshot only. Do not copy or execute third-party actor code or data.\n"
                f"Upstream: https://github.com/{spec['repo']}\nPinned commit: {spec.get('commit','not recorded')}\n"
                f"Declared license scope: {spec['license']}\n",encoding="utf-8")
        else:
            shutil.copytree(src,dst,dirs_exist_ok=True,ignore=ignore)
            (dst/"QBA_SOURCE_NOTICE.txt").write_text(
                f"Upstream: https://github.com/{spec['repo']}\nPinned commit: {spec.get('commit','not recorded')}\n"
                f"Declared license: {spec['license']}\nOriginal license file retained where present.\n"
                + ("The separately maintained RacingBoard sub-app is excluded from this snapshot.\n" if spec["id"]=="sportsdata_agents" else ""),encoding="utf-8")
        included.append({"id":spec["id"],"repo":spec["repo"],"commit":spec.get("commit"),
                         "scope":"docs_examples_only" if spec["probe"]=="docs_only" else "full_source"})
    (staging/"README.md").write_text(
        "# QBA upstream source snapshots\n\n"
        "Pinned source snapshots used for research and adapter validation. Each folder retains its upstream license file where present and includes a QBA provenance notice.\n\n"
        "- Most folders contain the pinned MIT-licensed source tree.\n"
        "- multi_sport_odds is limited to documentation/examples because the actor and underlying data have separate licensing terms.\n"
        "- Third-party data files, model binaries, caches, virtual environments, and Git metadata are excluded.\n"
        "- OddsPortal scraping is not enabled.\n"
        "- Two unlicensed candidate repositories are intentionally excluded; see docs/UPSTREAM_LICENSE_AUDIT.md.\n",
        encoding="utf-8")
    (staging/"SOURCES.json").write_text(json.dumps({"included":included,"missing":missing},indent=2)+"\n",encoding="utf-8")
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(OUTPUT,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in staging.rglob("*"):
            if p.is_file(): z.write(p,p.relative_to(Path(temp)))
print(json.dumps({"archive":str(OUTPUT),"sources":included,"missing":missing},ensure_ascii=False))
