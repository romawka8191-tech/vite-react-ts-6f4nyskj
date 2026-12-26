from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app import cli
from app.schemas.odds import ImportSummary


class _SessionContext:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *args: object) -> None:
        return None


def test_collect_closing_odds_cli_uses_atomic_provider_import(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: dict[str, object] = {}

    class _Client:
        def __init__(self, key: str, *, base_url: str) -> None:
            assert key == "configured-key"
            assert base_url == "https://provider.test/v3"

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def collect_closing_lines(self, **kwargs: object) -> list[object]:
            calls["collection"] = kwargs
            return [object()]

    def fake_import(session: object, **kwargs: object) -> ImportSummary:
        calls["session"] = session
        calls["import"] = kwargs
        return ImportSummary(
            job_id=77,
            status="completed",
            rows_received=6,
            rows_imported=6,
            snapshots_created=2,
        )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "oddsquant",
            "collect-closing-odds",
            "--from-at",
            "2026-08-01T00:00:00+00:00",
            "--to-at",
            "2026-08-24T00:00:00+00:00",
        ],
    )
    monkeypatch.setattr(cli, "SessionLocal", _SessionContext)
    monkeypatch.setattr(cli, "OddsApiIoClient", _Client)
    monkeypatch.setattr(cli, "serialize_odds_rows_csv", lambda rows: b"validated-csv")
    monkeypatch.setattr(cli, "import_odds_csv", fake_import)
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: SimpleNamespace(
            odds_api_io_key="configured-key",
            odds_api_io_base_url="https://provider.test/v3",
        ),
    )

    assert cli.main() == 0

    collection = calls["collection"]
    assert isinstance(collection, dict)
    assert collection["start"] == datetime(2026, 8, 1, tzinfo=UTC)
    assert collection["end"] == datetime(2026, 8, 24, tzinfo=UTC)
    assert isinstance(collection["retrieved_at"], datetime)
    imported = calls["import"]
    assert isinstance(imported, dict)
    assert imported["content"] == b"validated-csv"
    assert imported["provider_slug"] == "odds-api-io"
    assert imported["provider_name"] == "Odds-API.io"
    assert imported["now"] == collection["retrieved_at"]
    assert imported["filename"] == ("odds-api-io-closing-20260801T000000-20260824T000000.csv")
    assert json.loads(capsys.readouterr().out) == {
        "job_id": 77,
        "status": "completed",
        "rows_received": 6,
        "rows_imported": 6,
        "snapshots_created": 2,
    }
