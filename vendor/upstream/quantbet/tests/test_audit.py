import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantbet import api_client, backtest, build_dataset, ledger, season_runner, settlement, train
from quantbet.baselines import PoissonBaseline
from quantbet.model import Mappings
from quantbet.paper_model import Runtime
from quantbet.strategy import VALUE

ROOT = Path(__file__).resolve().parents[1]


def test_saved_weights_do_not_price_kocaelispor():
    model = Runtime(ROOT / "models/frozen-v2-runtime.json.gz")
    feat = dict(seq=[[0, 0, 0, 0]] * 5, raw=[12, 11, 1, 0.8])
    assert model.predict("Trabzonspor", "Kocaelispor", feat, "203") is None
    assert model.predict("Arsenal", "Chelsea", feat) is not None
    assert not Mappings.load(ROOT / "models/mappings.json").supported("Leeds")


def test_tied_dates_do_not_cross_any_training_boundary():
    assert hasattr(train, "time_splits")
    data = train.load_training_frame()
    groups = train.time_splits(data)
    assert len(groups) == 4
    for a, b in zip(groups, groups[1:], strict=False):
        assert a.date.max() + timedelta(hours=60) < b.date.min()
    assert not (set(groups[0].home_team) - set(train.build_vocabs(groups[0])[0]))


def test_form_excludes_other_leagues_and_recent_matches(tmp_path):
    sample = pd.read_csv(train.TRAINING_CSV).iloc[:4].copy()
    sample["date"] = pd.to_datetime(
        ["2024-01-01", "2024-01-04", "2024-01-06", "2024-01-07"], utc=True
    )
    sample["home_team"] = "X"
    sample["away_team"] = ["A", "B", "C", "A"]
    sample["league_id"] = [39, 2, 39, 39]
    sample["home_goals"] = [1, 4, 5, 2]
    sample["away_goals"] = 0
    sample["result"] = 0
    sample["home_form"] = 12
    sample.to_csv(tmp_path / "data.csv", index=False)
    df = train.load_training_frame(tmp_path / "data.csv")
    assert df.iloc[-1].home_form == 3
    assert df.iloc[-1].seq_data[-1][:2] == [1, 0]


def test_odds_rows_are_time_ordered_and_scaler_is_training_only():
    rows = backtest._load_rows(Mappings.load(ROOT / "models/mappings.json"))
    days = [r["meta"][-11:-1] for r in rows]
    assert days == sorted(days)
    a, b, c = backtest.split_by_day(rows)
    assert [len(a), len(b), len(c)] == [88, 26, 28]
    assert max(r["day"] for r in a) < min(r["day"] for r in b)
    np.testing.assert_allclose(np.mean([r["cont"][:4] for r in a], axis=0), 0, atol=1e-6)


def test_same_day_stakes_cannot_use_first_win():
    rows = [dict(day="2024-01-01", odds=[3, 3, 3], label=0)] * 2
    sim = backtest.simulate_bankroll(np.array([[0.8, 0.1, 0.1]] * 2), rows, VALUE)
    assert sim["final_bankroll"] == 1098.75
    assert sim["roi"] == 2
    assert sim["bankroll_return"] == 0.09875


def test_poisson_shrinks_one_match_attack():
    model = PoissonBaseline(["X", "A", "B"])
    data = pd.DataFrame(
        dict(
            date=pd.date_range("2024-01-01", periods=31),
            home_team=["A", "B"] * 15 + ["X"],
            away_team=["B", "A"] * 15 + ["B"],
            home_goals=[1] * 30 + [0],
            away_goals=[1] * 31,
        )
    )
    model.fit(data)
    assert model.predict("X", "A")[0] > 0.05


@pytest.mark.parametrize(
    "status,fulltime,expected",
    [
        ("AET", dict(home=1, away=1), "Draw"),
        ("PEN", {}, "Pending"),
        ("PSTP", {}, "Pending"),
        ("ABD", {}, "Pending"),
    ],
)
def test_regulation_only(monkeypatch, status, fulltime, expected):
    f = dict(
        teams=dict(home=dict(id=1), away=dict(id=2)),
        fixture=dict(date="2026-12-01T10:00:00Z", status=dict(short=status)),
        score=dict(fulltime=fulltime),
        goals=dict(home=2, away=1),
    )
    monkeypatch.setattr(settlement, "_stats_get", lambda *_: {"response": [f]})
    assert settlement.fetch_match_result(1, 2, "2026-12-01", "") == expected


@pytest.mark.parametrize("stake", [-1, 0, float("nan"), float("inf")])
def test_invalid_stake_does_not_reach_disk(tmp_path, stake):
    bet = dict(
        h_name="A", a_name="B", h_id=1, a_id=2, l_id=39, bet="Home", odds=2.0, prob=0.7, ev=0.4
    )
    with pytest.raises(ValueError):
        ledger.append_bet(bet, stake, path=tmp_path / "log")
    assert not (tmp_path / "log").exists()


def test_repeated_fixture_id_cannot_reserve_twice(tmp_path):
    bet = dict(
        fixture_id=100,
        h_name="A",
        a_name="B",
        h_id=1,
        a_id=2,
        l_id=39,
        bet="Home",
        date="2099-01-01T15:00:00Z",
        odds=2.0,
        prob=0.7,
        ev=0.4,
    )
    ledger.append_bet(bet, 1, path=tmp_path / "log")
    with pytest.raises(ValueError):
        ledger.append_bet(bet, 1, path=tmp_path / "log")


def test_club_prefix_is_not_identity():
    assert not api_client._names_match("Manchester City", "Manchester United")


def test_rate_limit_stops_history_download(monkeypatch):
    class Limited:
        status_code = 429

    monkeypatch.setattr(build_dataset.requests, "get", lambda *a, **kw: Limited())
    with pytest.raises(RuntimeError):
        build_dataset.get_historical_odds("key", "A", "B", "2025-11-01T14:00:00Z")


def test_empty_history_cannot_overwrite_dataset(tmp_path, monkeypatch):
    path = tmp_path / "prices.json"
    path.write_text("[42]")
    monkeypatch.setattr(build_dataset, "HISTORICAL_ODDS_JSON", path)
    monkeypatch.setattr(build_dataset, "get_finished_fixtures", lambda *_: [])
    with pytest.raises(ValueError):
        build_dataset.build()
    assert path.read_text() == "[42]"


def test_bad_price_or_clock_is_ineligible_not_a_failed_tick():
    now = datetime.now(UTC)
    row = dict(
        mode="recorded",
        stage="early",
        book="pinnacle",
        market="1x2_regulation",
        observation_id="o",
        raw_sha256="a" * 64,
        price_h=3,
        price_a=2,
        price_d=4,
        received_at="invalid",
        available_at=now.isoformat(),
        source_at=now.isoformat(),
    )
    assert not season_runner.eligible(row, "early", now + timedelta(hours=36), now)


def test_optional_shadow_failure_does_not_abort_primary(tmp_path):
    assert hasattr(season_runner, "load_shadow")
    assert season_runner.load_shadow(tmp_path) == (None, None, None)


def test_gate_explains_threshold_and_ceiling():
    assert hasattr(VALUE, "rejections")
    assert VALUE.rejections(0.24574877, 6.10) == ["probability"]
    assert VALUE.rejections(0.252, 9.76) == ["odds"]
    assert VALUE.rejections(0.25, 5) == []


def test_adversarial_calibration_cannot_explode():
    import torch

    z = torch.tensor([[4.0, 0.0, 0.0], [0.0, 4.0, 0.0], [0.0, 0.0, 4.0]])
    t = train.fit_temperature(z, torch.tensor([1, 2, 0]))
    assert 1 < t <= 4.0


def test_past_fixture_never_priced(monkeypatch):
    from types import SimpleNamespace

    from quantbet import slip

    fixture = dict(
        fixture=dict(id=23, status=dict(short="NS"), date="2020-01-01T15:00:00Z"),
        teams=dict(home=dict(name="A", id=1), away=dict(name="B", id=2)),
    )
    monkeypatch.setattr(
        slip, "get_team_recent_stats", lambda *_: pytest.fail("past fixture requested form")
    )
    assert slip._price_fixture(None, SimpleNamespace(teams={"A": 0, "B": 1}), fixture, 39) == []


def test_conflicting_score_cache_quarantines_omissions():
    from quantbet import competition_scores as scores

    assert hasattr(scores, "merge_completed")
    game = ["2026-10-01T15:00:00Z", "A", "B", 2, 1]
    current, missing = scores.merge_completed({"x": game}, {}, {"2026-10-01"})
    assert current == {} and missing == {"x": game}


def test_old_poisson_outliers_are_not_served():
    from quantbet.paper_model import poisson

    raw = json.loads((ROOT / "models/epl-shadow-20261109/poisson.json").read_bytes())
    assert poisson(raw, "Manchester City", "Hull")[0] > 0.05
    assert poisson(raw, "Bournemouth", "Coventry")[2] > 0.05


def test_primary_service_manifest_verifies_model_hash():
    assert (ROOT / "deploy/azure/source.sql").exists()
    assert hasattr(season_runner, "release_metadata")
    assert season_runner.release_metadata()["policy"].endswith("v3")


def test_dnb_is_separate_from_1x2_calibration():
    from quantbet.report import calibration_buckets

    assert calibration_buckets([dict(status="won", bet_placed="Home (DNB)", model_prob=0.5)]) == []


def test_support_reconstruction_and_pinned_release():
    from quantbet import release
    from quantbet.support import SUPPORT, reconstruct

    assert reconstruct(ROOT) == json.loads(SUPPORT.read_bytes())
    release.check()


@pytest.mark.parametrize("home,away", [("Arsenal", "Chelsea"), ("Manchester City", "Liverpool")])
def test_runtime_matches_training_host(home, away):
    from quantbet.model import load_model, predict_proba

    m = Mappings.load(ROOT / "models/mappings.json")
    model = load_model(ROOT / "models/soccer_model_full.pth", m)
    feat = dict(
        seq=[[0, 0, 0, 0], [1, 0, 2, 3], [4, 1, 1, 1], [0, 0, 1, 2], [1, 1, 2, 2]],
        raw=[8, 12, 5, -5],
    )
    cont = np.r_[(np.array([8, 12, 4, -4]) - m.scaler_mean) / m.scaler_scale, 0.5, 0.5]
    p = predict_proba(model, m, m.teams[home], m.teams[away], m.leagues[39], feat["seq"], cont)
    q = Runtime(ROOT / "models/frozen-v2-runtime.json.gz").predict(home, away, feat)
    np.testing.assert_allclose(q, p, atol=2e-6)


def test_replay_detects_bad_stake_and_pick():
    from quantbet.replay import verify_action

    d = {
        "decision": "paper",
        "selection": 1,
        "paper_units": 1.29,
        "staking": {"available_before": 51.9712},
        "early": dict(price_h=1.2, price_d=5.27, price_a=10.02),
        "policy": "quantdata-early-quarter-kelly-v2",
        "model_probs": [0.4973, 0.271, 0.2317],
    }
    verify_action(d)
    for change in [{"paper_units": 1.3}, {"selection": 2}]:
        with pytest.raises(ValueError):
            verify_action({**d, **change})


def test_long_price_analysis_is_fixture_weighted_and_forward_only():
    from quantbet.multileague import POLICY
    from quantbet.replay import long_price

    row = dict(
        policy=POLICY,
        early=dict(price_h=2, price_d=4, price_a=5),
        model_probs=[0.5, 0.3, 0.2],
        market_probs=[0.6, 0.2, 0.2],
        decision_at="2027-01-11T01:00:00Z",
        fixture_id="x",
    )
    sample = [(row, 1), ({**row, "policy": "old", "fixture_id": "y"}, 0)]
    assert long_price(sample, set()) == dict(fixtures=1, weeks=1, status="collecting")
    assert long_price(sample, {"x"})["fixtures"] == 0


def test_exporter_emits_input_contract(tmp_path):
    from quantbet.paper_model import export_runtime

    file = tmp_path / "runtime.json.gz"
    export_runtime(ROOT / "models/soccer_model_full.pth", ROOT / "models/mappings.json", file)
    rt = Runtime(file)
    assert rt.contract["sequence"] == [5, 4]
    assert rt.predict("Arsenal", "Leeds", dict(seq=[[0] * 4] * 5, raw=[11, 12, 1, 2])) is None


def test_stale_quote_cannot_be_logged_after_interactive_delay(tmp_path):
    bet = dict(
        fixture_id=291,
        h_name="A",
        a_name="B",
        h_id=1,
        a_id=2,
        l_id=39,
        bet="Home",
        date="2099-01-01T15:00:00Z",
        odds=2.0,
        prob=0.7,
        ev=0.4,
        quote=dict(
            event_id="x",
            source_at="2000-03-01T00:00:00Z",
            observed_at="2000-03-01T00:01:00Z",
            odds=[2, 3, 4],
        ),
    )
    with pytest.raises(ValueError):
        ledger.append_bet(bet, 1, path=tmp_path / "log")


def test_ambiguous_odds_are_excluded():
    now = datetime.now(UTC)
    k = now + timedelta(hours=3)
    event = dict(
        id="id1",
        home_team="A",
        away_team="B",
        commence_time=k.isoformat(),
        bookmakers=[
            dict(
                key="bk",
                markets=[
                    dict(
                        key="h2h",
                        last_update=now.isoformat(),
                        outcomes=[dict(name=n, price=3.0) for n in ("A", "Draw", "B")],
                    )
                ],
            )
        ],
    )
    assert api_client.exact_quote([event], "A", "B", k, now)["event_id"] == "id1"
    assert api_client.exact_quote([event, dict(event, id="id2")], "A", "B", k, now) is None


def test_ledger_serializes_concurrent_appends(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "log"

    def append(i):
        ledger.append_bet(
            dict(
                fixture_id=i,
                h_name="A",
                a_name="B",
                h_id=1,
                a_id=2,
                l_id=39,
                date="2099-01-01T15:00:00Z",
                bet="Home",
                odds=2.0,
                prob=0.7,
                ev=0.4,
            ),
            1,
            path=path,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(append, range(24)))
    assert len(ledger.load_ledger(path)) == 24
