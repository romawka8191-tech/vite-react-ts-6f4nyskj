"""Prospective multi-league paper research. All fixture and price reads are local and read-only."""

import argparse
import json
import logging
import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .competition_scores import SPORTS
from .epl import canon, digest, features, load_snapshot, utc
from .learning import current, review_evidence
from .multileague import (
    POLICY,
    STARTING_UNITS,
    available_units,
    key,
    load_histories,
    read_scoreboards,
    size_pick,
    team_names,
)
from .paper_model import CONTRACT, Runtime, poisson, pooled_clubs
from .result_matching import MATCH_SCHEMA, reconcile
from .strategy import VALUE
from .support import FROZEN, SUPPORT

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT / "models/epl-shadow-20261109"
FIELDS = {
    "event_id",
    "league",
    "season",
    "home",
    "away",
    "kickoff_at",
    "stage",
    "observation_id",
    "available_at",
    "received_at",
    "source_at",
    "raw_sha256",
    "price_h",
    "price_d",
    "price_a",
    "book",
    "market",
    "mode",
}
SCHEMA = (
    """
create table if not exists releases(sha256 text primary key, detail text not null);
create table if not exists balance_history(id integer primary key,seen_at text, event_id text,policy text,available_before real,stake real, available_after real, unique(event_id,policy));
create table if not exists scoring_health(event_id text primary key,league text,failures integer,last_issue text,seen_at text);
create table if not exists coverage(event_id text primary key, first_seen_at text, last_seen_at text, state text);
create table if not exists fixture_leagues(event_id text primary key, league text not null);
create table if not exists decisions(event_id text,policy text,decided_at text,detail text not null,
 primary key(event_id,policy));
create table if not exists evaluations(event_id text, policy text,kind text,evidence_hash text,payload text,
 primary key(event_id,policy,kind,evidence_hash));
"""
    + MATCH_SCHEMA
)


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def source_rows(db, sql):
    with sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=5) as c:
        c.execute("pragma query_only=on")
        c.row_factory = sqlite3.Row
        cur = c.execute(Path(sql).read_text())
        missing = FIELDS - {x[0] for x in cur.description}
        if missing:
            raise ValueError(f"QuantData projection missing fields: {sorted(missing)}")
        return [dict(r) for r in cur]


def eligible(r, stage, kickoff, now):
    try:
        return _eligible(r, stage, kickoff, now)
    except (TypeError, AttributeError, KeyError, ValueError, OverflowError):
        return False


def _eligible(r, stage, kickoff, now):
    if not (
        r["mode"] == "recorded"
        and r["stage"] == stage
        and r["book"] == "pinnacle"
        and r["market"] == "1x2_regulation"
    ):
        return False
    if not r["observation_id"] or not re.fullmatch(r"[a-fA-F0-9]{64}", str(r["raw_sha256"])):
        return False
    if any(
        v is None or not math.isfinite(float(v)) or float(v) <= 1
        for v in (r["price_h"], r["price_d"], r["price_a"])
    ):
        return False
    if not all(r[k] for k in ("received_at", "available_at", "source_at")):
        return False
    src, rec, av = map(utc, [r["source_at"], r["received_at"], r["available_at"]])
    if not src <= rec <= av <= now or av >= kickoff:
        return False
    if stage not in ("early", "t5"):
        return False
    if stage == "early":
        return (
            timedelta(hours=24) <= kickoff - av <= timedelta(hours=48)
            and now - av <= timedelta(minutes=10)
            and now - src <= timedelta(minutes=15)
        )
    cutoff = kickoff - timedelta(minutes=5)
    return (
        av <= cutoff
        and cutoff - rec <= timedelta(seconds=90)
        and cutoff - src <= timedelta(seconds=180)
    )


def score_prices(r):
    return [float(r[k]) for k in ("price_h", "price_d", "price_a")]


def release_metadata():
    files = [
        *sorted((ROOT / "quantbet").glob("*.py")),
        *sorted((ROOT / "deploy/azure").glob("quantbet-*")),
        ROOT / "deploy/azure/source.sql",
        ROOT / "deploy/azure/read-projection.sql",
        SUPPORT,
    ]
    return dict(
        policy=POLICY,
        contract=CONTRACT,
        thresholds=asdict(VALUE),
        runtime=FROZEN,
        files={str(f.relative_to(ROOT)): digest(f.read_bytes()) for f in files},
    )


def load_shadow(bundle):
    try:
        return _bundle(Path(bundle))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        EOFError,
        IndexError,
        ArithmeticError,
    ):
        logging.exception("EPL shadow bundle unavailable")
        return None, None, None


def _bundle(bundle):
    challenger = Runtime(bundle / "runtime.json.gz")
    manifest_raw = (bundle / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    params_raw = (bundle / "poisson.json").read_bytes()
    if (
        digest(params_raw) != manifest["files"]["poisson.json"]
        or challenger.origin["weights_sha256"] != manifest["files"]["weights.pth"]
        or challenger.origin["mappings_sha256"] != manifest["files"]["mappings.json"]
    ):
        raise ValueError("challenger does not match bundle")
    params = json.loads(params_raw)
    if not isinstance(params, dict) or not all(
        isinstance(params.get(k), dict) for k in ("attack", "defence")
    ):
        raise ValueError("Missing Poisson ratings")
    expected = manifest["files"].get("runtime.json.gz")
    if (
        not expected
        and digest(manifest_raw)
        == "49309b97768c4113b2d5d3e81617ceed52aa300360dbeae9354a835b9f3f63b5"
    ):
        expected = "6cbad3e2b9752b51253852721127646f3aa253f6325a7374f3194c51fea7c7d8"
    if challenger.version != expected:
        raise ValueError("Runtime bytes differ from the bundle")
    utc(manifest["created_at"])
    return challenger, manifest_raw, params


def tick(source, sql, ledger, history, bundle=DEFAULT_BUNDLE, clock=None):
    clock = clock or (lambda: datetime.now(UTC))
    if Path(ledger).resolve() == Path(source).resolve():
        raise ValueError("QuantData and QuantBet must use separate databases")
    rows = source_rows(source, sql)
    bundle = Path(bundle)
    frozen = Runtime(ROOT / "models/frozen-v2-runtime.json.gz")
    if frozen.version != FROZEN:
        raise ValueError("Frozen runtime hash mismatch")
    release = release_metadata()
    challenger, manifest_raw, params = load_shadow(bundle)
    manifest = json.loads(manifest_raw) if manifest_raw else {}
    try:
        snap, results = load_snapshot(history)
        utc(snap["known_at"])
        if any(
            not isinstance(h, str)
            or not isinstance(a, str)
            or type(hg) is not int
            or type(ag) is not int
            or min(hg, ag) < 0
            for _, h, a, hg, ag in results
        ):
            raise ValueError("Invalid EPL scores")
        history_sha = digest(encoded(snap).encode())
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        logging.exception("EPL history unavailable")
        snap, results, history_sha = {"known_at": None}, [], None
    names = team_names(frozen.m["teams"])
    boards = read_scoreboards(Path(history).parent)
    histories = load_histories(Path(history).parent, names, boards)
    histories["EPL"] = (snap["known_at"], history_sha, results)
    groups = defaultdict(list)
    valid = []
    for r in rows:
        try:
            utc(r["kickoff_at"])
            if not all(
                isinstance(r[k], str) and r[k].strip()
                for k in ("home", "away", "season", "event_id")
            ):
                raise ValueError("Missing identity")
        except (ValueError, TypeError, AttributeError):
            logging.warning("Malformed row for %s", r.get("event_id"))
            continue
        valid.append(r)
        if (r["league"] == "EPL" or r["league"] in SPORTS) and r["event_id"]:
            groups[str(r["event_id"])].append(r)
    count = 0
    with sqlite3.connect(ledger, timeout=10) as con:
        con.executescript(SCHEMA)
        con.execute("begin immediate")
        con.execute(
            "insert or ignore into releases values(?,?)",
            (digest(encoded(release).encode()), encoded(release)),
        )
        reconcile(con, valid, boards, histories["EPL"], names, clock())
        review_evidence(con, frozen.version, clock())
        active, trial = current(con, frozen.version)

        def incident(event, competition, issue, now):
            n = con.execute(
                """insert into scoring_health values(?,?,1,?,?)
                       on conflict(event_id) do update set failures=failures+1,last_issue=excluded.last_issue,
                       seen_at=excluded.seen_at returning failures""",
                (event, competition, issue, now.isoformat()),
            ).fetchone()[0]
            if n == 3 or n % 30 == 0:
                logging.error(
                    "Repeated scoring failure for %s/%s (%s) after %d attempts",
                    competition,
                    event,
                    issue,
                    n,
                )

        for eid in sorted(groups, key=lambda eid: (groups[eid][0]["kickoff_at"], eid)):
            group = groups[eid]
            fixtures = [r for r in group if r["stage"] == "fixture"]
            if not fixtures:
                continue
            keys = {(r["kickoff_at"], canon(r["home"]), canon(r["away"])) for r in fixtures}
            if len(keys) != 1 or len({(r["league"], r["season"]) for r in fixtures}) != 1:
                continue  # the result matcher flags existing decisions for review
            ki, h, a = next(iter(keys))
            league = fixtures[0]["league"]
            k = utc(ki)
            matching = [
                r
                for r in group
                if r["league"] == league
                and r["season"] == fixtures[0]["season"]
                and utc(r["kickoff_at"]) == k
                and canon(r["home"]) == h
                and canon(r["away"]) == a
            ]
            if league != "EPL":
                h, a = names.get(key(h), h), names.get(key(a), a)
            known, score_hash, games = histories.get(league, (None, None, []))
            now = clock()
            state = (
                "awaiting_early_window"
                if k - now > timedelta(hours=48)
                else "waiting_for_eligible_early"
                if k - now >= timedelta(hours=24)
                else "early_window_closed"
            )
            con.execute(
                "insert into coverage(event_id,first_seen_at,last_seen_at,state) values(?,?,?,?) on conflict(event_id) do update set "
                "last_seen_at=excluded.last_seen_at,state=excluded.state",
                (eid, now.isoformat(), now.isoformat(), state),
            )
            con.execute("insert or ignore into fixture_leagues values(?,?)", (eid, league))
            prior = con.execute(
                "select detail from decisions where event_id=? order by decided_at limit 1",
                (eid,),
            ).fetchone()
            if not prior and timedelta(hours=24) <= k - now <= timedelta(hours=48):
                early = [r for r in matching if eligible(r, "early", k, now)]
                if not early:
                    if any(r["stage"] == "early" for r in matching):
                        con.execute(
                            "update coverage set state='early_quote_rejected' where event_id=?",
                            (eid,),
                        )
                        incident(eid, league, "early_quote_rejected", now)
                    continue
                row = max(
                    early,
                    key=lambda r: (utc(r["available_at"]), str(r["observation_id"])),
                )
                if not known or not timedelta(0) <= now - utc(known) <= timedelta(days=3):
                    con.execute(
                        "update coverage set state='waiting_for_current_results' where event_id=?",
                        (eid,),
                    )
                    incident(eid, league, "waiting_for_current_results", now)
                    continue
                shadow_ready = (
                    league == "EPL"
                    and challenger is not None
                    and utc(manifest["created_at"]) <= now
                )
                feat = features(games, h, a, now)
                if league != "EPL":
                    feat["feature_version"] = "competition-last5-regulation-neutral-importance-v1"
                enough = bool(feat["home_history"] and feat["away_history"])
                league_id = "39" if league == "EPL" else SPORTS[league][0]
                base_probs = frozen.predict(h, a, feat, league_id) if enough else None
                p = active.apply(base_probs)
                pc = pp = None
                if shadow_ready:
                    try:
                        pc = challenger.predict(h, a, feat) if enough else None
                        pp = poisson(params, h, a)
                    except (
                        KeyError,
                        ValueError,
                        TypeError,
                        OverflowError,
                        IndexError,
                        ArithmeticError,
                    ):
                        logging.exception("Shadow unavailable for %s", eid)
                        shadow_ready = False
                        pc = pp = None
                team_support = {t: frozen.support.get(t) for t in (h, a)}
                prices = score_prices(row)
                inv = [1 / v for v in prices]
                candidates = [
                    i for i in range(3) if p is not None and VALUE.accepts(p[i], prices[i])
                ]
                pick = max(candidates, key=lambda i: p[i] * prices[i]) if candidates else None
                reason = (
                    "no_form_history"
                    if not enough
                    else "unsupported_team"
                    if p is None and all(team_support.values())
                    else "unknown_team"
                    if p is None
                    else "paper"
                    if pick is not None
                    else "threshold_pass"
                )
                balance = available_units(con)
                units, fraction = (
                    size_pick(balance, p[pick], prices[pick]) if pick is not None else (0, 0)
                )
                if pick is not None and units == 0:
                    pick, reason = None, "insufficient_bankroll"
                at = clock()
                if not eligible(row, "early", k, at) or not timedelta(
                    hours=24
                ) <= k - at <= timedelta(hours=48):
                    continue
                record = {
                    "decision_at": at.isoformat(),
                    "fixture_id": eid,
                    "scheduled_kickoff": ki,
                    "home": h,
                    "away": a,
                    "policy": POLICY,
                    "decision": reason,
                    "selection": pick,
                    "paper_units": units,
                    "league": league,
                    "season": row["season"],
                    "league_model_id": league_id,
                    "staking": {
                        "starting_units": STARTING_UNITS,
                        "available_before": balance,
                        "fraction": fraction,
                        "kelly_multiplier": VALUE.kelly_multiplier,
                        "max_fraction": VALUE.max_stake_pct,
                    },
                    "early": row,
                    "model_probs": p,
                    "team_support": team_support,
                    "release_sha256": digest(encoded(release).encode()),
                    "selector": dict(
                        profile=asdict(VALUE),
                        rank="maximum_ev_home_draw_away",
                        outcomes=[
                            dict(
                                ev=p[i] * prices[i] - 1, rejected=VALUE.rejections(p[i], prices[i])
                            )
                            for i in range(3)
                        ]
                        if p
                        else [],
                    ),
                    "poisson_version": params.get("fit", "legacy-pooled-v2")
                    if shadow_ready
                    else None,
                    "poisson_pooled": pooled_clubs(params) if shadow_ready else [],
                    "shadow_status": "available"
                    if shadow_ready
                    else "unavailable"
                    if league == "EPL"
                    else "out_of_scope",
                    "learning": {
                        "base_probs": base_probs,
                        "active": active.version,
                        "trial": trial.version if trial else None,
                        "trial_probs": trial.apply(base_probs) if trial else None,
                    },
                    "shadow_probs": pc,
                    "poisson_probs": pp,
                    "market_probs": [v / sum(inv) for v in inv],
                    "frozen_id": frozen.version,
                    "challenger_id": challenger.version if shadow_ready else None,
                    "challenger_manifest_sha256": digest(manifest_raw) if shadow_ready else None,
                    "history_hash": score_hash,
                    "results_known_at": known,
                    "features": feat,
                }
                added = con.execute(
                    "insert or ignore into decisions values(?,?,?,?)",
                    (eid, POLICY, at.isoformat(), encoded(record)),
                ).rowcount
                if added:
                    con.execute(
                        """insert into balance_history(seen_at,event_id,policy,available_before,stake,available_after)
                                 values(?,?,?,?,?,?)""",
                        (at.isoformat(), eid, POLICY, balance, units, round(balance - units, 8)),
                    )
                con.execute("delete from scoring_health where event_id=?", (eid,))
                count += added
                prior = con.execute(
                    "select detail from decisions where event_id=? order by decided_at limit 1",
                    (eid,),
                ).fetchone()
            if not prior:
                continue
            con.execute(
                "update coverage set state=? where event_id=?",
                ("decision_recorded", eid),
            )
            rec = json.loads(prior[0])
            if (rec["early"]["league"], rec["early"]["season"]) != (league, fixtures[0]["season"]):
                continue
            if utc(rec["scheduled_kickoff"]) != k or [rec["home"], rec["away"]] != [
                h,
                a,
            ]:
                continue  # schedule/identity discrepancy requires manual review

            def evidence(kind, detail, event=eid, policy=rec["policy"]):
                obj = encoded(detail)
                con.execute(
                    "insert or ignore into evaluations values(?,?,?,?,?)",
                    (event, policy, kind, digest(obj.encode()), obj),
                )

            close = [r for r in matching if eligible(r, "t5", k, now)]
            if close and now >= k - timedelta(minutes=5):
                q = max(
                    close,
                    key=lambda r: (utc(r["available_at"]), str(r["observation_id"])),
                )
                i = rec["selection"]
                op = score_prices(q)
                ratio = None if i is None else score_prices(rec["early"])[i] / op[i] - 1
                evidence("pinnacle_t5", {"observation": q, "paper_price_clv": ratio})
        alerts = con.execute(
            "select count(*) from scoring_health where failures>=3 and seen_at>=?",
            ((clock() - timedelta(minutes=10)).isoformat(),),
        ).fetchone()[0]
    return {"source_events": len(groups), "new_decisions": count, "alerts": alerts}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("tick")
    for arg in ("source", "sql", "ledger", "history"):
        q.add_argument("--" + arg, required=True)
    q.add_argument("--bundle", default=DEFAULT_BUNDLE)
    q = sub.add_parser("inspect")
    q.add_argument("source")
    q = sub.add_parser("snapshot")
    q.add_argument("output")
    q.add_argument("inputs", nargs="+")
    q = sub.add_parser("train")
    for arg in ("history", "output", "stop-from", "cal-from", "test-from"):
        q.add_argument("--" + arg, required=True)
    args = p.parse_args()
    if args.cmd == "tick":
        print(encoded(tick(args.source, args.sql, args.ledger, args.history, args.bundle)))
    elif args.cmd == "inspect":
        with sqlite3.connect(Path(args.source).resolve().as_uri() + "?mode=ro", uri=True) as c:
            for (name,) in c.execute(
                "select name from sqlite_master where type in ('table','view') order by name"
            ):
                print(
                    name,
                    [r[1] for r in c.execute("select * from pragma_table_info(?)", (name,))],
                )
    elif args.cmd == "snapshot":
        from .epl import snapshot

        print("Completed results:", len(snapshot(args.inputs, args.output)["rows"]))
    else:
        from .paper_model import export_runtime
        from .season_fit import fit

        fit(
            args.history,
            args.output,
            args.stop_from,
            args.cal_from,
            args.test_from,
        )
        out = Path(args.output)
        export_runtime(out / "weights.pth", out / "mappings.json", out / "runtime.json.gz")
        path = out / "manifest.json"
        meta = json.loads(path.read_bytes())
        meta["files"]["runtime.json.gz"] = digest((out / "runtime.json.gz").read_bytes())
        path.write_text(json.dumps(meta, sort_keys=True, indent=2))
        print(encoded(meta))


if __name__ == "__main__":
    main()
