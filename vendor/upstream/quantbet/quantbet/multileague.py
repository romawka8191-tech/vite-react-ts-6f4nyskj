"""Team identities, score snapshots and stake sizing for the multi-league paper policy."""

import json
import math
import unicodedata

from .competition_scores import SCOREBOARDS, SPORTS
from .epl import canon, digest, utc
from .strategy import VALUE

POLICY = "quantdata-early-quarter-kelly-v3"
STARTING_UNITS = 100.0

# Explicit club identities from the collector, ESPN scoreboard, and model vocabulary.
# Spelling and accent variants are normalized. Unlisted clubs keep their own identity.
CLUBS = {
    "Rizespor": ["Çaykur Rizespor"],
    "Gaziantep FK": ["Gazişehir Gaziantep"],
    "Başakşehir": ["Istanbul Basaksehir"],
    "Beşiktaş": ["Besiktas JK"],
    "Gençlerbirliği S.K.": ["Genclerbirligi SK", "Genclerbirligi"],
    "Kasımpaşa": ["Kasimpasa SK"],
    "Konyaspor": ["Torku Konyaspor"],
    "Amed SK": ["Amed SFK"],
    "Atletico-MG": ["Atletico Mineiro"],
    "Atletico Paranaense": ["Athletico-PR"],
    "RB Bragantino": ["Bragantino-SP", "Red Bull Bragantino"],
    "AEK Athens FC": ["AEK Athens"],
    "Club Brugge KV": ["Club Brugge"],
    "Feyenoord": ["Feyenoord Rotterdam"],
    "Inter": ["Internazionale", "Inter Milan"],
    "Lask Linz": ["LASK"],
    "FC Porto": ["Porto"],
    "Lens": ["RC Lens"],
    "Slavia Praha": ["Slavia Prague"],
    "Sporting CP": ["Sporting Lisbon"],
    "Slovan Bratislava": ["ŠK Slovan Bratislava"],
    "FC Ararat-Armenia": ["Ararat-Armenia"],
    "Ferencvarosi TC": ["Ferencváros TC", "Ferencvaros"],
    "Hapoel Beer Sheva": ["Hapoel Be'er Sheva", "Hapoel Be'er"],
    "Jagiellonia": ["Jagiellonia Białystok"],
    "Celje": ["NK Celje"],
    "Olympiakos Piraeus": ["Olympiacos"],
    "Omonoia FC": ["Omonia Nicosia"],
    "Levski Sofia": ["PFC Levski Sofia"],
    "Rennes": ["Stade Rennais"],
    "Sturm Graz": ["SK Sturm Graz"],
    "Red Bull Salzburg": ["RB Salzburg", "Salzburg"],
    "Sparta Praha": ["Sparta Prague"],
    "1899 Hoffenheim": ["TSG Hoffenheim"],
    "Union St. Gilloise": ["Union Saint-Gilloise", "Union St.-Gilloise"],
    "Plzen": ["Viktoria Plzeň"],
}


def key(name):
    name = canon(name).casefold().replace("ı", "i").replace("ø", "o").replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", name) if c.isalnum())


def team_names(trained):
    names = {key(t): t for t in trained}
    for name, variants in CLUBS.items():
        for v in [name, *variants]:
            names[key(v)] = name
    return names


def read_scoreboards(root):
    boards = {}
    import logging

    for league, sport in SCOREBOARDS.items():
        path = root / (sport + ".json")
        if not path.exists():
            continue
        try:
            raw = path.read_bytes()
            data = json.loads(raw)
            if data["sport"] != sport:
                raise ValueError("Wrong results competition")
            utc(data["known_at"])
            for k, h, a, hg, ag in data["events"].values():
                utc(k)
                if not all(isinstance(v, str) and v.strip() for v in (h, a)) or any(
                    type(x) is not int or x < 0 for x in (hg, ag)
                ):
                    raise ValueError("Malformed score")
            boards[league] = (data, digest(raw))
        except (ValueError, AttributeError, KeyError, TypeError, OSError):
            logging.exception("Unavailable results for %s", league)
    return boards


def load_histories(root, names, boards=None):
    result = {}
    if boards is None:
        boards = read_scoreboards(root)
    for league in SPORTS:
        if league in boards:
            data, sha = boards[league]
            rows = sorted(
                (utc(k), names.get(key(h), h), names.get(key(a), a), hg, ag)
                for k, h, a, hg, ag in data["events"].values()
            )
            result[league] = (data["known_at"], sha, rows)
    return result


def verified_score(event, d, sha, payload, proof):
    """Validate immutable proof and score after the current-state and uniqueness checks."""
    try:
        result = json.loads(payload)
        record = json.loads(proof)
        hg, ag = result["hg"], result["ag"]
        if (
            digest(payload.encode()) != sha
            or record["fixture_id"] != event
            or d["fixture_id"] != event
            or not record["sources"]
            or any((s["hg"], s["ag"]) != (hg, ag) for s in record["sources"])
            or any(type(g) is not int or g < 0 for g in (hg, ag))
            or utc(record["verified_at"])
            < utc(record.get("listed_kickoff") or d["scheduled_kickoff"])
            or result["outcome"] != (0 if hg > ag else 2 if ag > hg else 1)
        ):
            return None
        if "paper_units" in d:
            pick = d["selection"]
            pnl = 0
            if pick is not None:
                price = float(d["early"][("price_h", "price_d", "price_a")[pick]])
                pnl = d["paper_units"] * (price - 1 if pick == result["outcome"] else -1)
            if not math.isclose(result["pnl_units"], pnl, abs_tol=1e-8):
                return None
        return result
    except (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError):
        return None


def available_units(con):
    balance = STARTING_UNITS
    for event, detail, sha, payload, proof in con.execute("""
        SELECT d.event_id,d.detail,e.evidence_hash,e.payload,p.detail
        FROM decisions d
        LEFT JOIN settlement_checks s ON d.event_id=s.event_id AND d.policy=s.policy AND s.review=0 AND s.reason='MATCHED'
        LEFT JOIN evaluations e ON s.event_id=e.event_id AND s.policy=e.policy AND e.kind='regulation_result'
          AND (SELECT count(*) FROM evaluations a WHERE a.event_id=d.event_id AND a.policy=d.policy AND a.kind='regulation_result')=1
        LEFT JOIN settlement_proofs p ON e.event_id=p.event_id AND e.policy=p.policy AND e.evidence_hash=p.result_hash
          AND (SELECT count(*) FROM settlement_proofs x WHERE x.event_id=d.event_id AND x.policy=d.policy)=1
        WHERE json_extract(d.detail,'$.decision')='paper'
    """):
        d = json.loads(detail)
        result = verified_score(event, d, sha, payload, proof) if proof else None
        balance += result["pnl_units"] if result else -d["paper_units"]
    return max(0, round(balance, 8))


def size_pick(balance, prob, odds):
    fraction = VALUE.stake_fraction(prob, odds)
    units = math.floor(balance * fraction * 100 + 1e-10) / 100
    return units, fraction
