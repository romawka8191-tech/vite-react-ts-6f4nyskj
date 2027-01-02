"""Generate or check the checksum inventory from a complete local checkout."""

import argparse
import json

from .epl import digest
from .season_runner import DEFAULT_BUNDLE, ROOT, _bundle, release_metadata
from .support import FROZEN, MAPPING, WEIGHTS, frozen_support

MANIFEST = ROOT / "deploy/azure/release.json"


def inventory():
    frozen_support()
    primary = ROOT / "models/frozen-v2-runtime.json.gz"
    if digest(primary.read_bytes()) != FROZEN:
        raise ValueError("Primary runtime changed")
    _bundle(DEFAULT_BUNDLE)
    for file, expected in (("mappings.json", MAPPING), ("soccer_model_full.pth", WEIGHTS)):
        if digest((ROOT / "models" / file).read_bytes()) != expected:
            raise ValueError(f"Source model mismatch in {file}")
    meta = release_metadata()
    files = [
        primary,
        ROOT / "models/mappings.json",
        ROOT / "models/soccer_model_full.pth",
        ROOT / "deploy/azure/install.sh",
        DEFAULT_BUNDLE / "manifest.json",
        DEFAULT_BUNDLE / "poisson.json",
        DEFAULT_BUNDLE / "runtime.json.gz",
    ]
    meta["artifacts"] = {
        str(f.relative_to(ROOT)): digest(f.read_bytes()) for f in files if f.is_file()
    }
    return meta


def check():
    if json.loads(MANIFEST.read_bytes()) != inventory():
        raise ValueError("Release inventory differs from reviewed sources")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--write", action="store_true", help="refresh after reviewing intentional changes"
    )
    if p.parse_args().write:
        MANIFEST.write_text(json.dumps(inventory(), sort_keys=True, indent=2) + "\n")
    check()
    print("QuantBet release verified")


if __name__ == "__main__":
    main()
