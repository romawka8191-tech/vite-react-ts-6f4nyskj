"""Reconcile regulation scores against frozen paper decisions independently of price clocks."""

import json
from collections import defaultdict
from datetime import timedelta

from .epl import canon, digest, utc
from .multileague import key

MATCH_POLICY = "regulation-fixture-v2"
DRIFT = timedelta(minutes=5)
NEARBY = timedelta(days=1)
MATCH_SCHEMA = """
create table if not exists settlement_history(
 id integer primary key,event_id text,policy text,changed_at text,reason text,detail text);

create table if not exists settlement_checks(
    event_id text, policy text, reason text not null, review integer not null, detail text not null,
    primary key(event_id,policy));
create table if not exists settlement_proofs(
    event_id text, policy text, result_hash text, detail text not null,
    primary key(event_id,policy,result_hash));
"""


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def club(league, name, names):
    return canon(name) if league == "EPL" else names.get(key(name), name)


def score_index(boards, epl, names, now):
    index = defaultdict(list)

    def add(league, source, sha, known, items):
        if not known:
            return
        captured = utc(known)
        if captured > now:
            return
        for event_id, (k, h, a, hg, ag) in items:
            if any(type(n) is not int or n < 0 for n in (hg, ag)):
                raise ValueError("Invalid regulation goals")
            kickoff = utc(k)
            if kickoff >= captured:
                continue
            ref = dict(
                source=source,
                source_event_id=event_id,
                snapshot_sha256=sha,
                snapshot_at=known,
                kickoff=k,
                home=h,
                away=a,
                hg=hg,
                ag=ag,
                snapshot_hash_basis="canonical JSON"
                if source == "Football-Data E0"
                else "file bytes",
            )
            index[league, club(league, h, names), club(league, a, names)].append((kickoff, ref))

    for league, (data, sha) in boards.items():
        add(league, "ESPN " + data["sport"], sha, data["known_at"], data["events"].items())
    known, sha, games = epl
    add(
        "EPL",
        "Football-Data E0",
        sha,
        known,
        ((None, (k.isoformat(), h, a, hg, ag)) for k, h, a, hg, ag in games),
    )
    return index


def match(event, pair, season, original, roster, by_pair, scores, now):
    if not roster:
        return "FIXTURE_MISSING", True, {}
    if len(roster) != 1:
        return "AMBIGUOUS_FIXTURE", True, {}
    current_pair, current_season, current = next(iter(roster))
    context = {"listed_kickoff": current.isoformat()}
    if (current_pair, current_season) != (pair, season):
        return "FIXTURE_IDENTITY_CHANGED", True, context
    if abs(current - original) > DRIFT:
        return "KICKOFF_CHANGED", True, context
    if any(other != event and abs(k - original) <= NEARBY for other, k in by_pair[pair]):
        return "AMBIGUOUS_FIXTURE", True, context
    if now <= max(original, current):
        return "AWAITING_KICKOFF", False, context
    hits = [(k, ref) for k, ref in scores.get(pair, ()) if abs(k - original) <= NEARBY]
    if not hits:
        return "WAITING_FOR_SCORE", False, context
    context["sources"] = [ref for _, ref in hits]
    if len({ref["source"] for _, ref in hits}) != len(hits):
        return "AMBIGUOUS_SCORE", True, context
    clocks = [original, current, *(k for k, _ in hits)]
    if max(clocks) - min(clocks) > DRIFT:
        return "SCORE_KICKOFF_DIFFERS", True, context
    if len({(ref["hg"], ref["ag"]) for _, ref in hits}) != 1:
        return "SOURCES_DISAGREE", True, context
    return "MATCHED", False, context


def reconcile(con, rows, boards, epl, names, now):
    scores = score_index(boards, epl, names, now)
    by_id, by_pair = defaultdict(set), defaultdict(set)
    for r in rows:
        if r["stage"] == "fixture":
            lg = r["league"]
            pair = lg, club(lg, r["home"], names), club(lg, r["away"], names)
            k = utc(r["kickoff_at"])
            by_id[r["event_id"]].add((pair, r["season"], k))
            by_pair[pair].add((r["event_id"], k))

    decisions = []
    for event, policy, raw in con.execute("select event_id,policy,detail from decisions"):
        d = json.loads(raw)
        pair = d["early"]["league"], d["home"], d["away"]
        original = utc(d["scheduled_kickoff"])
        by_pair[pair].add((event, original))
        decisions.append((event, policy, pair, original, d))

    verified_listings = defaultdict(set)
    for event, policy, proof in con.execute("select event_id,policy,detail from settlement_proofs"):
        verified_listings[event, policy].add(utc(json.loads(proof)["listed_kickoff"]))

    for event, policy, pair, original, d in decisions:
        early = d["early"]
        if (
            event != d["fixture_id"]
            or event != early["event_id"]
            or policy != d["policy"]
            or pair[0] != d.get("league", pair[0])
            or early["season"] != d.get("season", early["season"])
            or utc(early["kickoff_at"]) != original
            or (club(pair[0], early["home"], names), club(pair[0], early["away"], names))
            != pair[1:]
        ):
            reason, review, context = "FIXTURE_IDENTITY_CHANGED", True, {}
        else:
            roster = by_id.get(event)
            basis = "current_listing"
            if not roster:
                # A completed event can age out of discovery. Only previously verified
                # fixtures can reuse their archived listing to check for score corrections.
                roster = {(pair, early["season"], k) for k in verified_listings[event, policy]}
                basis = "previously_verified_listing"
            reason, review, context = match(
                event, pair, early["season"], original, roster, by_pair, scores, now
            )
            if context:
                context["listing_basis"] = basis
        if reason == "MATCHED":
            first = context["sources"][0]
            hg, ag = first["hg"], first["ag"]
            outcome = 0 if hg > ag else 2 if ag > hg else 1
            pick, units = d["selection"], d["paper_units"]
            pnl = 0
            if pick is not None:
                price = float(early[("price_h", "price_d", "price_a")[pick]])
                pnl = units * (price - 1) if pick == outcome else -units
            raw = encoded(dict(hg=hg, ag=ag, outcome=outcome, pnl_units=pnl))
            sha = digest(raw.encode())
            con.execute(
                "insert or ignore into evaluations values(?,?,?,?,?)",
                (event, policy, "regulation_result", sha, raw),
            )
            proof = dict(
                **context,
                matching_policy=MATCH_POLICY,
                fixture_id=event,
                decision_kickoff=d["scheduled_kickoff"],
                verified_at=now.isoformat(),
            )
            con.execute(
                "insert or ignore into settlement_proofs values(?,?,?,?)",
                (event, policy, sha, encoded(proof)),
            )
        n = con.execute(
            "select count(*) from evaluations where event_id=? and policy=? and kind='regulation_result'",
            (event, policy),
        ).fetchone()[0]
        if n > 1:
            reason, review = "CONFLICTING_EVIDENCE", True
        elif n and reason == "WAITING_FOR_SCORE":
            reason, review = "SCORE_WITHDRAWN", True
        # Reasons are current state. The original decisions, evaluations and first proofs are immutable.
        detail = encoded(
            {key: context[key] for key in ("listed_kickoff", "listing_basis") if key in context}
        )
        changed = con.execute(
            """insert into settlement_checks values(?,?,?,?,?)
            on conflict(event_id,policy) do update set reason=excluded.reason,review=excluded.review,
            detail=excluded.detail where (reason,review,detail)<>(excluded.reason,excluded.review,excluded.detail)""",
            (event, policy, reason, int(review), detail),
        )
        if changed.rowcount:
            con.execute(
                "INSERT INTO settlement_history(event_id,policy,changed_at,reason,detail) VALUES (?,?,?,?,?)",
                (event, policy, now.isoformat(), reason, encoded(context)),
            )
