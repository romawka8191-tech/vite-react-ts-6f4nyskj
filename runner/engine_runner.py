#!/usr/bin/env python3
"""Paper-only QBA Python Runner. No order placement or live execution."""
from __future__ import annotations
import csv, datetime as dt, json, math, os, platform, random, re, subprocess, sys, time, unicodedata
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from agent_team import build_agent_team
from agent_bus import build_agent_bus
from specialist_adapters import run_specialist_adapters, summarize_multisport_benchmark
from research_registry import build_research_registry
MANIFEST = json.loads((ROOT / "manifest.json").read_text())
TIPS_URL = "https://raw.githubusercontent.com/tipsaudit/track-record-public/main/datasets/tipsaudit-predictions-all.csv"
FOOT_URL = "https://footinsights.com/data/predictions.csv"
UA = "Quantum-Betting-Analytics-Python-Runner/0.1.0"
COSTS = {"stake": 1.0, "commission_pct": 2.0, "slippage_bps": 50}
OUT = Path(os.environ.get("QBA_RUNNER_OUTPUT", ROOT / "latest.json"))

def fetch_csv(url: str) -> tuple[list[dict], str]:
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=40) as response:
        raw = response.read().decode("utf-8-sig")
    rows = list(csv.DictReader(raw.splitlines()))
    return rows, raw

def fetch_json(url: str):
    req=Request(url,headers={"User-Agent":UA})
    with urlopen(req,timeout=40) as response:
        return json.loads(response.read().decode("utf-8"))

def parse_time(value: str):
    try:
        v = value.strip().replace("Z", "+00:00")
        x = dt.datetime.fromisoformat(v)
        if x.tzinfo is None:
            x = x.replace(tzinfo=dt.timezone.utc)
        return x.astimezone(dt.timezone.utc)
    except Exception:
        return None

def parse_time_with_timezone(value: str):
    try:
        x=dt.datetime.fromisoformat(str(value).strip().replace("Z","+00:00"))
        if x.tzinfo is None or x.utcoffset() is None:
            return None
        return x.astimezone(dt.timezone.utc)
    except Exception:
        return None


def tipsaudit_quote_timestamp(row):
    """Exact Pinnacle quote time, correcting legacy server-time logs before 2026-07-28."""
    raw_fill=row.get("pin_filled_at_utc")
    if raw_fill:
        return parse_time_with_timezone(raw_fill)
    logged=parse_time_with_timezone(row.get("logged_at_utc") or "")
    legacy_cutoff=dt.datetime(2026,7,28,tzinfo=dt.timezone.utc)
    if logged and logged < legacy_cutoff:
        logged -= dt.timedelta(hours=3)
    return logged


def number(value):
    try:
        x = float(str(value).strip())
        return x if math.isfinite(x) else None
    except Exception:
        return None

def norm_team(value):
    value = unicodedata.normalize("NFKD", str(value or "").lower())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"\b(fc|afc|cf|sc|club|football club)\b", " ", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())

def pick(value):
    value = str(value or "").strip().lower()
    return {"1":"home","home":"home","x":"draw","draw":"draw","2":"away","away":"away"}.get(value)

def valid_foot(rows):
    out, audit = [], {"rows":len(rows),"not_1x2":0,"missing_or_invalid":0,"published_not_before_kickoff":0,"correct_flag_mismatch":0}
    for r in rows:
        if str(r.get("market","")).lower() != "1x2":
            audit["not_1x2"] += 1
            continue
        ko, pub = parse_time(r.get("kickoff_utc","")), parse_time(r.get("published_at",""))
        probs = [number(r.get(k)) for k in ("p_home","p_draw","p_away")]
        predicted, actual = pick(r.get("predicted")), pick(r.get("actual"))
        correct = str(r.get("correct","")).strip().lower()
        if not ko or not pub or not r.get("home_team") or not r.get("away_team") or not predicted or not actual or any(p is None or p < 0 or p > 1 for p in probs) or abs(sum(probs)-1) > .02:
            audit["missing_or_invalid"] += 1
            continue
        if pub >= ko:
            audit["published_not_before_kickoff"] += 1
            continue
        if correct in ("true","1","yes") and predicted != actual or correct in ("false","0","no") and predicted == actual:
            audit["correct_flag_mismatch"] += 1
            continue
        out.append({"kickoff":ko,"home":norm_team(r["home_team"]),"away":norm_team(r["away_team"]),
                    "home_raw":r["home_team"],"away_raw":r["away_team"],"league":r.get("league",""),
                    "pick":predicted,"actual":actual,"p":dict(zip(("home","draw","away"),probs)),
                    "published_at":pub.isoformat(),"version":r.get("model_version","")})
    return out, audit

def evaluate_tipsaudit_first_appearance(row, first_public_at, csv_hashes_by_id):
    """Return a strict decision for the first Git appearance of one exact (id, hash)."""
    reasons=[]
    rid=str(row.get("id","")).strip()
    record_hash=str(row.get("hash","")).strip().lower()
    kickoff=parse_time(row.get("kickoff_utc",""))
    if not re.fullmatch(r"[0-9a-f]{16}",record_hash):
        reasons.append("invalid_hash_format")
    if not rid or rid not in csv_hashes_by_id:
        reasons.append("csv_id_missing")
    elif record_hash not in csv_hashes_by_id[rid]:
        reasons.append("csv_hash_mismatch")
    if "pin_filled_at_utc" not in row:
        reasons.append("missing_fill_timestamp_field")
        quote_time=None
    elif row.get("pin_filled_at_utc"):
        quote_time=parse_time_with_timezone(row.get("pin_filled_at_utc"))
        if quote_time is None:
            reasons.append("invalid_quote_timestamp")
    else:
        logged=parse_time_with_timezone(row.get("logged_at_utc") or "")
        fill_field_cutoff=dt.datetime(2026,9,30,tzinfo=dt.timezone.utc)
        if not logged or logged < fill_field_cutoff:
            reasons.append("unknown_fill_timestamp")
            quote_time=None
        else:
            quote_time=logged
    if not kickoff:
        reasons.append("invalid_kickoff")
    elif quote_time and quote_time >= kickoff:
        reasons.append("quote_not_pre_kickoff")
    flag=row.get("logged_before_kickoff")
    if flag not in (1,True,"1","true"):
        reasons.append("missing_logged_before_kickoff")
    if first_public_at is None:
        reasons.append("missing_first_public_commit")
    elif kickoff and first_public_at >= kickoff:
        reasons.append("public_appearance_not_before_kickoff")
    if first_public_at and quote_time and first_public_at < quote_time:
        reasons.append("public_commit_before_quote_time")
    accepted=not reasons
    return {"accepted":accepted,"reasons":reasons,"quote_timestamp":quote_time,
            "kickoff":kickoff,"first_public_commit_at":first_public_at}


def is_earlier_mainline_appearance(previous, commit_sha, mainline_order):
    """Choose by first-parent ancestry order, never by potentially skewed commit dates."""
    order=mainline_order.get(commit_sha)
    return order is not None and (previous is None or order < previous["first_public_commit_order"])


def load_tipsaudit_verified_snapshot_times(csv_rows):
    """Recover the earliest Git commit containing each exact (fixture id, record hash)."""
    target=Path("/tmp/qba-tipsaudit-track-record-public")
    if not target.exists():
        subprocess.run(["git","clone","https://github.com/tipsaudit/track-record-public.git",str(target)],
                       check=True,timeout=240,capture_output=True,text=True)
    else:
        subprocess.run(["git","-C",str(target),"fetch","origin","main"],check=True,timeout=120,
                       capture_output=True,text=True)
        subprocess.run(["git","-C",str(target),"reset","--hard","origin/main"],check=True,timeout=60,
                       capture_output=True,text=True)

    csv_hashes_by_id={}
    for csv_row in csv_rows:
        rid=str(csv_row.get("id","")).strip()
        h=str(csv_row.get("record_hash","")).strip().lower()
        if rid and h:
            csv_hashes_by_id.setdefault(rid,set()).add(h)

    first_records={}
    occurrence_counts={}
    # Main-branch first-parent order is authoritative for "first appeared in Git".
    # Committer dates are retained as evidence but are not used to order commits.
    mainline=subprocess.check_output(
        ["git","-C",str(target),"rev-list","--first-parent","--reverse","HEAD"],
        text=True,timeout=60).splitlines()
    mainline_order={sha:index for index,sha in enumerate(mainline)}
    audit={"snapshotFiles":0,"snapshotCommitsInspected":0,"snapshotFilesWithMultipleGitVersions":0,"snapshotRows":0,
           "rowsWithoutIdOrHash":0,"uniqueHashRecords":0,"uniqueFixtureIds":0,
           "duplicateSnapshotRows":0,"csvRows":len(csv_rows),
           "csvUniqueFixtureIds":len(csv_hashes_by_id)}
    paths=sorted((target/"data").glob("track-*.json"))
    print(json.dumps({"progress":"tipsaudit_history_started","snapshotFiles":len(paths),"mainlineCommits":len(mainline)}),flush=True)
    for file_index,path in enumerate(paths,1):
        relative=str(path.relative_to(target))
        if file_index == 1 or file_index % 10 == 0:
            print(json.dumps({"progress":"tipsaudit_file_history","file":file_index,"totalFiles":len(paths),"path":relative}),flush=True)
        try:
            history=subprocess.check_output(
                ["git","-C",str(target),"log","--first-parent","--format=%H%x09%cI","--reverse","--",relative],
                text=True,timeout=40).splitlines()
        except Exception:
            history=[]
        if not history:
            continue
        audit["snapshotFiles"]+=1
        if len(history)>1:
            audit["snapshotFilesWithMultipleGitVersions"]+=1
        for commit_index,line in enumerate(history,1):
            if commit_index == 1 or commit_index % 50 == 0:
                print(json.dumps({"progress":"tipsaudit_commit_history","file":file_index,"totalFiles":len(paths),"commit":commit_index,"fileCommits":len(history)}),flush=True)
            try:
                commit_sha,commit_date=line.split("\t",1)
                committed=parse_time(commit_date)
                raw=subprocess.check_output(
                    ["git","-C",str(target),"show",f"{commit_sha}:{relative}"],
                    text=True,timeout=40)
                snapshot=json.loads(raw)
                rows=snapshot.get("predictions",[])
                audit["snapshotCommitsInspected"]+=1
                audit["snapshotRows"]+=len(rows)
                for row in rows:
                    rid=str(row.get("id","")).strip()
                    record_hash=str(row.get("hash","")).strip().lower()
                    if not rid or not record_hash:
                        audit["rowsWithoutIdOrHash"]+=1
                        continue
                    key=(rid,record_hash)
                    occurrence_counts[key]=occurrence_counts.get(key,0)+1
                    previous=first_records.get(key)
                    commit_order=mainline_order.get(commit_sha)
                    if commit_order is None:
                        continue
                    if is_earlier_mainline_appearance(previous,commit_sha,mainline_order):
                        first_records[key]={"row":row,"first_public_commit_at":committed,
                                            "first_public_commit_sha":commit_sha,
                                            "first_public_commit_order":commit_order,
                                            "snapshot_path":relative}
            except Exception:
                continue

    verified={}
    ledger=[]
    reason_counts={}
    accepted_unique_fixtures=set()
    matching_csv_records=0
    csv_id_missing_records=0
    csv_hash_mismatch_records=0
    for key,record in first_records.items():
        row=record["row"]
        if key[0] in csv_hashes_by_id and key[1] in csv_hashes_by_id[key[0]]:
            matching_csv_records+=1
        elif key[0] not in csv_hashes_by_id:
            csv_id_missing_records+=1
        else:
            csv_hash_mismatch_records+=1
        decision=evaluate_tipsaudit_first_appearance(row,record["first_public_commit_at"],csv_hashes_by_id)
        for reason in decision["reasons"]:
            reason_counts[reason]=reason_counts.get(reason,0)+1
        csv_hash_match=(key[0] in csv_hashes_by_id and key[1] in csv_hashes_by_id[key[0]])
        if decision["accepted"]:
            verified[key]={"record_hash":key[1],"quote_timestamp":decision["quote_timestamp"],
                           "available_at":decision["first_public_commit_at"],
                           "first_public_commit_sha":record["first_public_commit_sha"],
                           "snapshot_path":record["snapshot_path"]}
            accepted_unique_fixtures.add(key[0])
        ledger.append({
            "fixture_id":key[0],"record_hash":key[1],
            "first_public_commit_at":record["first_public_commit_at"].isoformat() if record["first_public_commit_at"] else "",
            "first_public_commit_sha":record["first_public_commit_sha"],
            "first_public_commit_order":record["first_public_commit_order"],
            "snapshot_path":record["snapshot_path"],
            "kickoff_utc":decision["kickoff"].isoformat() if decision["kickoff"] else "",
            "quote_timestamp":decision["quote_timestamp"].isoformat() if decision["quote_timestamp"] else "",
            "logged_before_kickoff":str(row.get("logged_before_kickoff","")),
            "hash_format_valid":str(bool(re.fullmatch(r"[0-9a-f]{16}",key[1]))).lower(),
            "csv_hash_match":str(csv_hash_match).lower(),
            "accepted":str(decision["accepted"]).lower(),
            "rejection_reasons":";".join(decision["reasons"]),
            "home":row.get("home",""),"away":row.get("away",""),"league":row.get("league","")
        })

    rejected_unique_fixtures={k[0] for k in first_records}-accepted_unique_fixtures
    csv_exact_matches=sum(1 for r in csv_rows
        if (str(r.get("id","")).strip(),str(r.get("record_hash","")).strip().lower()) in first_records)
    csv_verified_matches=sum(1 for r in csv_rows
        if (str(r.get("id","")).strip(),str(r.get("record_hash","")).strip().lower()) in verified)
    audit.update({
        "uniqueHashRecords":len(first_records),
        "uniqueFixtureIds":len({k[0] for k in first_records}),
        "duplicateSnapshotRows":sum(max(0,n-1) for n in occurrence_counts.values()),
        "repeatedRowsAcrossSnapshots":sum(max(0,n-1) for n in occurrence_counts.values()),
        "firstAppearanceRecordsMatchingCsv":matching_csv_records,
        "firstAppearanceRecordsMissingCsvId":csv_id_missing_records,
        "firstAppearanceRecordsWithCsvHashMismatch":csv_hash_mismatch_records,
        "csvRowsWithExactFirstAppearanceHash":csv_exact_matches,
        "csvRowsWithVerifiedPreKickoffFirstAppearance":csv_verified_matches,
        "csvRowsWithoutExactSnapshotHash":len(csv_rows)-csv_exact_matches,
        "csvRowsWithoutVerifiedPreKickoffAppearance":len(csv_rows)-csv_verified_matches,
        "verifiedUniqueHashRecords":len(verified),
        "verifiedUniqueFixtureIds":len(accepted_unique_fixtures),
        "rejectedUniqueFixtureIds":len(rejected_unique_fixtures),
        "rejectionReasonCounts":reason_counts,
        "rejectionReasonCountsAreNonExclusive":True,
        "firstAppearanceLedgerRows":len(ledger),
        "firstAppearanceLedgerFile":"tipsaudit_first_appearance.csv",
        "commitOrderBasis":"Earliest commit in the repository main branch first-parent history containing the exact id+hash. Committer timestamps are recorded but are not used to decide which commit came first.",
        "timestampBasis":"Git committer timestamp of the first-parent commit containing the exact hash. Git history does not expose the hosting service's push/visibility timestamp; this is not independent proof of server-side publication time.",
        "hashValidation":"16-character lowercase hexadecimal format plus exact match to the main CSV record_hash; malformed or mismatched hashes are rejected.",
        "verificationRule":"Inspect all Git versions oldest-first and select the earliest commit whose tree contains this exact id+hash; evaluate metadata from that first-public row only. Later edits/snapshots cannot backdate first publication."
    })
    return verified,audit,ledger


def valid_tips(rows, verified_snapshot_times):
    """Accept only exact id+hash records verified in their first public Git snapshot."""
    grouped = {}
    audit = {"rows": len(rows), "missing_or_unverified_exact_hash": 0,
             "missing_quote_timestamp": 0, "quote_not_pre_kickoff": 0,
             "missing_or_invalid_market_fields": 0, "reversed_teams": 0, "eligible_quotes": 0}
    for r in rows:
        rid = str(r.get("id", "")).strip()
        record_hash = str(r.get("record_hash", "")).strip().lower()
        verified = verified_snapshot_times.get((rid, record_hash))
        if not verified:
            audit["missing_or_unverified_exact_hash"] += 1
            continue
        ko = parse_time(r.get("kickoff_utc", ""))
        if not ko or pick(r.get("result")) is None:
            audit["missing_or_invalid_market_fields"] += 1
            continue
        if str(r.get("teams_reversed_after_logging", "")).strip().lower() in ("1", "true", "yes"):
            audit["reversed_teams"] += 1
            continue
        # The CSV's current timestamp columns are never accepted as a substitute
        # for evidence recovered from the exact first-appearance snapshot.
        quote_time = verified.get("quote_timestamp")
        if not isinstance(quote_time, dt.datetime) or quote_time.tzinfo is None or quote_time.utcoffset() is None:
            audit["missing_quote_timestamp"] += 1
            continue
        quote_time = quote_time.astimezone(dt.timezone.utc)
        if quote_time >= ko:
            audit["quote_not_pre_kickoff"] += 1
            continue
        home, away = norm_team(r.get("home")), norm_team(r.get("away"))
        if not home or not away:
            audit["missing_or_invalid_market_fields"] += 1
            continue
        probs = [number(r.get(k)) for k in ("fair_prob_home", "fair_prob_draw", "fair_prob_away")]
        odds = [number(r.get(k)) for k in ("pin_open_home", "pin_open_draw", "pin_open_away")]
        if any(x is None or x <= 0 for x in probs) or any(x is None or x <= 1 for x in odds):
            audit["missing_or_invalid_market_fields"] += 1
            continue
        total = sum(probs)
        if total <= 0:
            audit["missing_or_invalid_market_fields"] += 1
            continue
        key = (home, away)
        grouped.setdefault(key, []).append({"kickoff": ko, "quote_timestamp": quote_time,
            "actual": pick(r.get("result")),
            "p": dict(zip(("home", "draw", "away"), [x / total for x in probs])),
            "odds": dict(zip(("home", "draw", "away"), odds)),
            "fixture_id": rid, "record_hash": record_hash})
        audit["eligible_quotes"] += 1
    return grouped, audit

def dedupe_foot_fixtures(foot):
    """Keep one pre-kickoff prediction per fixture, preferring the latest publication."""
    selected = {}
    for row in foot:
        key = (row["home"], row["away"], str(row.get("league", "")).strip().lower(),
               row["kickoff"].date().isoformat())
        previous = selected.get(key)
        published = parse_time(row.get("published_at", ""))
        previous_published = parse_time(previous.get("published_at", "")) if previous else None
        if previous is None or (published and (previous_published is None or published > previous_published)):
            selected[key] = row
    unique = sorted(selected.values(), key=lambda x: x["kickoff"])
    return unique, len(foot) - len(unique)


def join_same_fixtures(foot, tips):
    joined=[]
    for f in foot:
        candidates=tips.get((f["home"],f["away"]),[])
        matches=[t for t in candidates if abs((t["kickoff"]-f["kickoff"]).total_seconds())<=6*3600]
        if not matches:
            continue
        t=min(matches,key=lambda x:abs((x["kickoff"]-f["kickoff"]).total_seconds()))
        if f["actual"] != t["actual"]:
            continue
        joined.append({**f,"market_p":t["p"],"odds":t["odds"],"quote_timestamp":t["quote_timestamp"].isoformat(),"tips_kickoff":t["kickoff"].isoformat()})
    return sorted(joined,key=lambda x:x["kickoff"])

def brier(rows, field):
    if not rows:return None
    total=0
    for r in rows:
        p=r[field]
        total += sum((p[k]-(1.0 if k==r["actual"] else 0.0))**2 for k in ("home","draw","away"))
    return total/len(rows)

def logloss(rows, field):
    if not rows:return None
    return sum(-math.log(max(1e-12,min(1-1e-12,r[field][r["actual"]]))) for r in rows)/len(rows)

def forecast_metrics(rows, field, pick_field):
    if not rows:return {"n":0,"hit_rate":None,"brier":None,"log_loss":None}
    return {"n":len(rows),"hit_rate":sum(r[pick_field]==r["actual"] for r in rows)/len(rows),
            "brier":brier(rows,field),"log_loss":logloss(rows,field)}

def strategy_pick(row, name, threshold=0.0):
    outcomes=("home","draw","away")
    if name=="market_favorite":
        return max(outcomes,key=lambda k:row["market_p"][k])
    if name=="footinsights_favorite":
        return max(outcomes,key=lambda k:row["p"][k])
    if name=="underdog_value":
        eligible=[k for k in outcomes if row["p"][k] <= .35 and row["p"][k]*row["odds"][k]-1 >= .03]
    else:
        eligible=[k for k in outcomes if row["p"][k]*row["odds"][k]-1 >= threshold]
    if name=="model_value" or name.startswith("value_edge") or name=="underdog_value":
        return max(eligible,key=lambda k:row["p"][k]*row["odds"][k]-1) if eligible else None
    return None

def run_bets(rows, name, threshold=0.0):
    bankroll=100.0; peak=bankroll; max_dd=0.0; profit=0.0; wins=0; losses=0; bets=0
    commission=COSTS["commission_pct"]/100
    slippage=COSTS["slippage_bps"]/10000
    for row in rows:
        chosen=strategy_pick(row,name,threshold)
        if not chosen:continue
        bets+=1
        odds=row["odds"][chosen]*(1-slippage)
        if chosen==row["actual"]:
            wins+=1
            delta=COSTS["stake"]*(odds-1)*(1-commission)
        else:
            losses+=1
            delta=-COSTS["stake"]
        profit+=delta; bankroll+=delta; peak=max(peak,bankroll)
        max_dd=max(max_dd,peak-bankroll)
    return {"bets":bets,"wins":wins,"losses":losses,"hit_rate":wins/bets if bets else None,
            "profit_units":round(profit,6),"roi":profit/(bets*COSTS["stake"]) if bets else None,
            "max_drawdown_units":round(max_dd,6),"ending_bankroll":round(bankroll,6)}

def bootstrap_ci(rows, name, threshold=0.0, samples=1000):
    if len(rows)<2:return None
    rng=random.Random(7319); vals=[]
    for _ in range(samples):
        sample=[rows[rng.randrange(len(rows))] for _ in rows]
        m=run_bets(sample,name,threshold)
        if m["roi"] is not None:vals.append(m["roi"])
    vals.sort()
    return {"low":vals[int(.025*(len(vals)-1))],"high":vals[int(.975*(len(vals)-1))]} if vals else None

def cluster_bootstrap_ci_strategy(rows, name, threshold=0.0, samples=2000):
    """Resample whole competition × UTC match-day clusters for a strategy ROI CI.

    The event bootstrap remains a diagnostic only. Missing competition or UTC
    kickoff metadata makes this interval unavailable rather than falling back
    to an unclustered interval.
    """
    if len(rows) < 2:
        return None
    grouped={}
    for row in rows:
        league=str(row.get("league") or "").strip()
        kickoff=row.get("kickoff")
        if isinstance(kickoff,str):
            kickoff=parse_time(kickoff)
        if not league or not isinstance(kickoff,dt.datetime) or kickoff.tzinfo is None:
            return None
        kickoff_utc=kickoff.astimezone(dt.timezone.utc)
        key=(league,kickoff_utc.date().isoformat())
        grouped.setdefault(key,[]).append(row)
    if len(grouped)<2:
        return None
    keys=sorted(grouped)
    rng=random.Random(25199)
    values=[]
    for _ in range(samples):
        picked=[keys[rng.randrange(len(keys))] for _ in keys]
        sample=[row for key in picked for row in grouped[key]]
        metrics=run_bets(sample,name,threshold)
        if metrics.get("roi") is not None:
            values.append(metrics["roi"])
    values.sort()
    if not values:
        return None
    return {
        "low":values[int(.025*(len(values)-1))],
        "high":values[int(.975*(len(values)-1))],
        "clusters":len(grouped),
        "samples":len(values),
        "method":"league + UTC kickoff date cluster bootstrap",
        "stakeUnit":COSTS["stake"],
    }

def source_checkout_probe():
    sources=[]
    base=Path(os.environ.get("QBA_UPSTREAM_DIR","/tmp/qba-upstreams"))
    base.mkdir(parents=True,exist_ok=True)
    for source_index,spec in enumerate(MANIFEST["sources"],1):
        print(json.dumps({"progress":"upstream_source_started","index":source_index,"total":len(MANIFEST["sources"]),"id":spec["id"],"probe":spec["probe"]}),flush=True)
        item={"id":spec["id"],"name":spec["name"],"repository":spec["repo"],"licenseDeclared":spec["license"],"role":spec["role"],"probe":spec["probe"],"pythonPath":spec.get("pythonPath",""),"status":"not_started","commit":None,"pythonFiles":0,"licenseFile":False,"compileOk":None,"testStatus":"not_run","notes":[]}
        docs_only=spec["probe"]=="docs_only"
        if docs_only:
            item["notes"].append(spec.get("restriction",""))
        target=base/spec["id"]
        try:
            if not target.exists():
                subprocess.run(["git","clone","--depth","1",f"https://github.com/{spec['repo']}.git",str(target)],check=True,timeout=120,capture_output=True,text=True)
            project_root=target/spec.get("projectDir","")
            revision=spec.get("commit")
            if revision:
                subprocess.run(["git","-C",str(target),"fetch","--depth","1","origin",revision],check=True,timeout=90,capture_output=True,text=True)
                subprocess.run(["git","-C",str(target),"checkout","--detach",revision],check=True,timeout=30,capture_output=True,text=True)
            commit=subprocess.check_output(["git","-C",str(target),"rev-parse","HEAD"],text=True).strip()
            item["commit"]=commit
            item["_sourcePath"]=str(target)
            license_paths=[target/x for x in ("LICENSE","LICENSE.md","LICENSE.txt","COPYING")]
            item["licenseFile"]=any(p.exists() for p in license_paths)
            pyfiles=[p for p in target.rglob("*.py") if ".git" not in p.parts and ".venv" not in p.parts and "venv" not in p.parts]
            item["pythonFiles"]=len(pyfiles)
            if pyfiles:
                import compileall
                item["compileOk"]=compileall.compile_dir(str(target),quiet=2)
            else:
                item["compileOk"]=True
            item["status"]=("docs_only_source_pinned" if docs_only else
                            "source_checkout_compiled" if item["compileOk"] else "source_compile_failed")
            if spec.get("restriction") and not docs_only:item["notes"].append(spec["restriction"])
            if not item["licenseFile"]:item["notes"].append("LICENSE file not found at repository root; manual license review required.")
            if spec["probe"]=="source_only":
                item["testStatus"]="source_only_no_dependencies"
                item["notes"].append("Source compiled; native model replay requires a separately provisioned dependency/data environment.")
            if spec["probe"] in ("install_test","source_test_only") and item["compileOk"]:
                import venv
                env_dir=base/(spec["id"]+"-venv")
                item["_venvPath"]=str(env_dir)
                venv.EnvBuilder(with_pip=True,clear=True).create(env_dir)
                py=env_dir/("Scripts/python.exe" if os.name=="nt" else "bin/python")
                try:
                    pre_args=spec.get("preInstall",[])
                    if pre_args:
                        pre=subprocess.run([str(py),"-m","pip","install","--disable-pip-version-check",*pre_args],capture_output=True,text=True,timeout=900)
                        if pre.returncode!=0:
                            item["dependenciesInstalled"]=False
                            item["testStatus"]="preinstall_failed"
                            item["notes"].append((pre.stdout+"\n"+pre.stderr)[-3000:])
                            sources.append(item)
                            continue
                    package_arg=str(project_root)+("[dev]" if spec.get("installExtra")=="dev" else "")
                    install_args=(["pytest",*spec.get("extraPip",[])] if spec["probe"]=="source_test_only" else
                                  ["-e",package_arg,"pytest","pytest-asyncio",*spec.get("extraPip",[])])
                    install=subprocess.run([str(py),"-m","pip","install","--disable-pip-version-check",*install_args],capture_output=True,text=True,timeout=900)
                    if install.returncode!=0:
                        item["dependenciesInstalled"]=False
                        item["testStatus"]="dependency_install_failed"
                        item["notes"].append((install.stderr or install.stdout)[-700:])
                    else:
                        item["dependenciesInstalled"]=True
                        tests=project_root/"tests"
                        if tests.exists():
                            targets=[str(project_root/x) for x in spec.get("testFiles",[])] or [str(tests)]
                            test_env=os.environ.copy()
                            if spec["probe"]=="source_test_only":
                                test_env["PYTHONPATH"]=str(target/spec.get("pythonPath",""))+os.pathsep+test_env.get("PYTHONPATH","")
                            run=subprocess.run([str(py),"-m","pytest","-q",*spec.get("pytestArgs",[]),*targets],capture_output=True,text=True,timeout=600,cwd=str(project_root),env=test_env)
                            item["testStatus"]="upstream_tests_passed" if run.returncode==0 else "upstream_tests_failed"
                            item["notes"].append((run.stdout+"\\n"+run.stderr)[-3000:])
                        else:
                            item["testStatus"]="no_upstream_tests_directory"
                except subprocess.TimeoutExpired:
                    item["testStatus"]="upstream_test_timeout"
                    item["notes"].append("Dependency install exceeded 15 minutes or upstream tests exceeded 10 minutes; this source is isolated as timed out and later sources continue.")
        except Exception as exc:
            item["status"]="source_checkout_or_compile_failed"
            item["notes"].append(str(exc)[:400])
        sources.append(item)
        print(json.dumps({"progress":"upstream_source_finished","index":source_index,"total":len(MANIFEST["sources"]),"id":spec["id"],"status":item.get("status"),"testStatus":item.get("testStatus")}),flush=True)
    return sources

def run_native_upstream_adapters(report, joined, split, forecast_rows=None, forecast_split=None):
    input_path=Path("/tmp/qba-runner-adapter-input.json")
    forecast_rows = forecast_rows if forecast_rows is not None else joined
    forecast_split = forecast_split if forecast_split is not None else split
    payload={"rows":[{**r,"kickoff":r["kickoff"].isoformat()} for r in joined],"split":split,
             "forecastRows":[{**r,"kickoff":r["kickoff"].isoformat()} for r in forecast_rows],
             "forecastSplit":forecast_split}
    input_path.write_text(json.dumps(payload,ensure_ascii=False))
    results={}
    for source in report["sources"]:
        source_id=source["id"]
        if source_id not in ("smart_odds","backtestbuddy","betting_backtester","quantbet","forecasting_platform"):
            continue
        if not source.get("dependenciesInstalled"):
            source["integrationStatus"]="blocked_dependencies_not_installed"
            continue
        if not source.get("_sourcePath"):
            source["integrationStatus"]="blocked_source_not_available"
            continue
        py=Path(source["_venvPath"])/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        run_env=os.environ.copy()
        if source.get("_sourcePath"):
            source_path=Path(source["_sourcePath"])/source.get("pythonPath","")
            run_env["PYTHONPATH"]=str(source_path)+os.pathsep+run_env.get("PYTHONPATH","")
        if source_id=="quantbet":
            engines=["quantbet_safe","quantbet_value","quantbet_neural"]
        elif source_id=="forecasting_platform":
            engines=["forecasting_calibration"]
        else:
            engines=[source_id]
        source_ok=True
        blocked_engines=[]
        for engine in engines:
            if engine != "quantbet_neural" and not joined:
                blocked_engines.append(engine)
                continue
            if engine == "quantbet_neural" and not forecast_rows:
                source["integrationStatus"]="blocked_no_forecast_fixtures"
                continue
            output=Path("/tmp")/("qba-"+engine+"-result.json")
            try:
                run=subprocess.run([str(py),str(ROOT/"upstream_adapter.py"),engine,str(input_path),str(output)],
                                   capture_output=True,text=True,timeout=600,env=run_env)
                if run.returncode==0 and output.exists():
                    results[engine]=json.loads(output.read_text())
                else:
                    source_ok=False
                    source["notes"].append((run.stdout+"\\n"+run.stderr)[-1500:])
            except subprocess.TimeoutExpired:
                source_ok=False
                source["notes"].append(engine+" adapter execution exceeded thirty minutes.")
        if not source_ok:
            source["integrationStatus"]="adapter_execution_failed"
        elif blocked_engines:
            source["integrationStatus"]="partially_executed_forecast_only"
            source["blockedEngines"]=blocked_engines
            source["notes"].append("Strategy adapters blocked because verified timestamped prices were unavailable; forecast-only adapters may still run.")
        else:
            source["integrationStatus"]="native_library_executed_on_qba_fixtures"
    return results

def promotion_gate(train, test, cluster_ci, independent_datasets=1):
    """Tiered research status; use cluster uncertainty for promotion decisions.

    One unit is 1% of the 100-unit reference bank. The ordinary event bootstrap
    may still be displayed for diagnostics, but it never unlocks a promotion.
    """
    bets=int(test.get("bets",test.get("n",0)) or 0)
    train_roi=train.get("roi")
    roi=test.get("roi")
    raw_drawdown=test.get("max_drawdown_units",test.get("maxDrawdownUnits"))
    drawdown=float(raw_drawdown) if raw_drawdown is not None else None
    drawdown_pct=drawdown
    lower=(cluster_ci or {}).get("low")
    reasons=[]
    advisory=[]

    if bets < 30:
        status="insufficient_sample"
        reasons.append("fewer than 30 untouched test bets; keep collecting evidence")
    else:
        status="exploratory"

    if bets >= 100:
        stage2_checks=[
            (train_roi is not None and train_roi > 0, "training ROI is not positive"),
            (roi is not None and roi > 0, "untouched test ROI is not positive"),
            (drawdown_pct is not None and drawdown_pct <= 50, "maximum drawdown is missing or exceeds 50% of reference bankroll"),
        ]
        failed=[message for passed,message in stage2_checks if not passed]
        if not failed:
            status="promising_paper_candidate"
        else:
            advisory.extend(failed)

    if bets >= 500:
        final_checks=[
            (train_roi is not None and train_roi > 0, "training ROI is not positive"),
            (roi is not None and roi > 0, "untouched test ROI is not positive"),
            (lower is not None and lower > 0, "league-day cluster-bootstrap 95% lower bound is not above zero"),
            (drawdown_pct is not None and drawdown_pct <= 25, "maximum drawdown is missing or exceeds 25% of reference bankroll"),
        ]
        failed=[message for passed,message in final_checks if not passed]
        if not failed:
            status="candidate_for_manual_paper_review"
        else:
            advisory.extend(failed)

    if independent_datasets < 2:
        advisory.append("replication on a second independent dataset or forward paper period is still recommended")

    return {
        "eligible":status=="candidate_for_manual_paper_review",
        "status":status,
        "sampleBets":bets,
        "trainRoi":train_roi,
        "testRoi":roi,
        "drawdownPctOfReferenceBank":round(drawdown_pct,4) if drawdown_pct is not None else None,
        "clusterBootstrap95":cluster_ci,
        "uncertaintyMethod":"league + UTC kickoff date cluster bootstrap" if cluster_ci else None,
        "reasons":reasons,
        "advisory":advisory,
        "policy":"Tiered QBA research status. Stage 2 requires positive train and untouched-test ROI; Stage 3 additionally requires the league-day cluster-bootstrap lower bound above zero. Manual paper review only; real-money execution and automatic Shield unlock remain disabled."
    }

def build_quantum_master_model(forecast_rows, split, engine_results):
    """Diagnostic forecast comparison only; never infer strategy ROI without verified prices."""
    neural = engine_results.get("quantbet_neural", {})
    prediction_sets = neural.get("predictions", {})
    def evaluate(rows, predictions, phase):
        by_key = {x.get("fixtureKey"): x.get("probabilities") for x in predictions if x.get("fixtureKey")}
        blended, baseline = [], []
        for row in rows:
            key = row["home"] + "|" + row["away"] + "|" + row["kickoff"].isoformat()
            q = by_key.get(key)
            if not isinstance(q, dict) or any(not isinstance(q.get(k), (int, float)) for k in ("home", "draw", "away")):
                continue
            probs = {k: (float(row["p"][k]) + float(q[k])) / 2.0 for k in ("home", "draw", "away")}
            total = sum(probs.values())
            if not math.isfinite(total) or total <= 0:
                continue
            probs = {k: v / total for k, v in probs.items()}
            item = {**row, "p_blend": probs, "blend_pick": max(probs, key=probs.get)}
            baseline_item = {**row, "p_foot": row["p"], "foot_pick": row["pick"]}
            blended.append(item); baseline.append(baseline_item)
        return {"phase":phase,"matchedForecasts":len(blended),
                "blend":forecast_metrics(blended,"p_blend","blend_pick") if blended else forecast_metrics([],"p","pick"),
                "footInsightsBaseline":forecast_metrics(baseline,"p_foot","foot_pick") if baseline else forecast_metrics([],"p","pick")}
    train = evaluate(forecast_rows[:split], prediction_sets.get("train", []), "chronological_train_overlap")
    test = evaluate(forecast_rows[split:], prediction_sets.get("test", []), "untouched_chronological_test")
    blend_metrics=test["blend"]; base_metrics=test["footInsightsBaseline"]
    delta={}
    for metric in ("brier","log_loss"):
        if blend_metrics.get(metric) is not None and base_metrics.get(metric) is not None:
            delta[metric]=round(blend_metrics[metric]-base_metrics[metric],6)
    return {
        "name":"Quantum Master Model",
        "status":"evaluated_forecast_only" if test["matchedForecasts"] else "waiting_for_independent_forecast_overlap",
        "method":"diagnostic 50/50 blend of FootInsights and native QuantBet probabilities; no strategy selection or staking",
        "metaLearner":"disabled; blend is a diagnostic only and cannot be promoted unless it beats both inputs on untouched out-of-sample forecasts",
        "independentForecastSources":["FootInsights","QuantBet SuperSoccerNet"],
        "train":train,"test":test,"testForecastDeltaVsFootInsights":delta,
        "strategyStatus":"blocked_no_verified_timestamped_prices",
        "promotionGate":{"eligible":False,"status":"blocked",
            "reasons":["forecast-only comparison cannot establish betting profitability",
                       "verified timezone-aware pre-kickoff bookmaker prices are unavailable",
                       "ensemble must beat its constituent baseline on untouched data before further consideration"]},
        "limitations":["Forecast skill and strategy ROI are separate experiments.",
                       "No quote timestamp means no strategy ROI, CLV, or executable-price claim.",
                       "A 50/50 blend is diagnostic only; it is not automatically preferred.",
                       "OddsQuant and backtest libraries remain research/strategy agents, not independent probability forecasts."],
        "executionEnabled":False,"realMoneyExecution":False
    }

def main():
    report={"schemaVersion":"1.0","runnerVersion":MANIFEST["runnerVersion"],"runAt":dt.datetime.now(dt.timezone.utc).isoformat(),
            "pythonVersion":platform.python_version(),"mode":"paper_research_only","executionEnabled":False,"realMoneyExecution":False,
            "costs":COSTS,"sources":[],"data":{"status":"not_loaded"},"forecastComparison":{},"strategies":{},
            "warnings":["These are open-source research projects, not eight proven profitable systems.",
                        "Source compilation is not the same as a successful QBA integration or a profitable backtest.",
                        "No live orders, real-money execution, or automatic approval are enabled."]}
    print(json.dumps({"progress":"runner_started","runAt":report["runAt"],"manifestSources":len(MANIFEST.get("sources",[]))}),flush=True)
    report["researchRegistry"]=build_research_registry()
    report["sources"]=source_checkout_probe()
    print(json.dumps({"progress":"upstream_sources_complete","ready":sum(1 for x in report["sources"] if x.get("status") in {"source_checkout_compiled","docs_only_source_pinned"}),"total":len(report["sources"])}),flush=True)
    try:
        print(json.dumps({"progress":"dataset_fetch_started"}),flush=True)
        foot_raw,foot_csv=fetch_csv(FOOT_URL)
        print(json.dumps({"progress":"footinsights_downloaded","rows":len(foot_raw)}),flush=True)
        tips_raw,tips_csv=fetch_csv(TIPS_URL)
        print(json.dumps({"progress":"tipsaudit_downloaded","rows":len(tips_raw)}),flush=True)
        timestamp_fields=("odds_timestamp","quote_timestamp","snapshot_timestamp","price_timestamp","captured_at","recorded_at")
        tips_csv_timestamp_columns=sorted(set(tips_raw[0].keys()).intersection(timestamp_fields)) if tips_raw else []
        try:
            print(json.dumps({"progress":"tipsaudit_snapshot_audit_started"}),flush=True)
            tips_snapshot_times,tips_snapshot_audit,tips_first_appearance_ledger=load_tipsaudit_verified_snapshot_times(tips_raw)
            print(json.dumps({"progress":"tipsaudit_snapshot_audit_finished","audit":tips_snapshot_audit}),flush=True)
        except Exception as snapshot_exc:
            tips_snapshot_times={}
            tips_first_appearance_ledger=[]
            tips_snapshot_audit={"status":"unavailable","error":str(snapshot_exc)[:500]}
        snapshot_verified_rows=0
        for tip_row in tips_raw:
            verified=tips_snapshot_times.get((str(tip_row.get("id","")).strip(),
                                               str(tip_row.get("record_hash","")).strip().lower()))
            if verified:
                tip_row["quote_timestamp"]=verified["quote_timestamp"].isoformat()
                snapshot_verified_rows+=1
        foot,foot_audit=valid_foot(foot_raw)
        foot,duplicate_foot_rows=dedupe_foot_fixtures(foot)
        foot_audit["duplicateFixtureRowsDropped"]=duplicate_foot_rows
        foot_audit["uniqueFixturesAfterDeduplication"]=len(foot)
        tips,tips_audit=valid_tips(tips_raw,tips_snapshot_times)
        tips_audit["sourceCsvTimestampColumns"]=tips_csv_timestamp_columns
        tips_audit["sourceHasAnyRecognizedQuoteTimestampColumn"]=bool(tips_csv_timestamp_columns)
        tips_audit["snapshotVerifiedRowsInjected"]=snapshot_verified_rows
        joined=join_same_fixtures(foot,tips)
        forecast_cut=int(len(foot)*.7); forecast_train,forecast_test=foot[:forecast_cut],foot[forecast_cut:]
        cut=int(len(joined)*.7); train,test=joined[:cut],joined[cut:]
        ledger_path=OUT.parent/"tipsaudit_first_appearance.csv"
        ledger_fields=["fixture_id","record_hash","first_public_commit_at","first_public_commit_sha","snapshot_path",
                       "first_public_commit_order","kickoff_utc","quote_timestamp","logged_before_kickoff","hash_format_valid","csv_hash_match",
                       "accepted","rejection_reasons","home","away","league"]
        with ledger_path.open("w",encoding="utf-8",newline="") as ledger_file:
            writer=csv.DictWriter(ledger_file,fieldnames=ledger_fields)
            writer.writeheader()
            writer.writerows(tips_first_appearance_ledger)
        report["data"]={"status":"loaded","footInsightsRows":len(foot_raw),"tipsAuditRows":len(tips_raw),
            "footInsightsEligiblePreKickoff1x2":len(foot),"tipsAuditEventsWithOddsAndProbabilities":sum(len(v) for v in tips.values()),"tipsQuoteTimestampAudit":tips_audit,"tipsSnapshotVerification":tips_snapshot_audit,
            "matchedSameFixturesWithVerifiedPrices":len(joined),
            "tipsCsvRowsComparedToGitHistory":tips_snapshot_audit.get("csvRows",len(tips_raw)),"strategyTrain":len(train),"strategyTest":len(test),
            "forecastTrain":len(forecast_train),"forecastTest":len(forecast_test),
            "testCutoff":test[0]["kickoff"].isoformat() if test else None,
            "forecastTestCutoff":forecast_test[0]["kickoff"].isoformat() if forecast_test else None,
            "footInsightsAudit":foot_audit,
            "joinRule":"normalized home/away names, same orientation, kickoff within six hours; record hash must appear in an immutable TipsAudit snapshot committed before kickoff; only Pinnacle pin_open 1X2 prices covered by that hash are used; settled outcomes must agree",
            "sourceUrls":{"footInsights":FOOT_URL,"tipsAudit":TIPS_URL}}
        report["forecastComparison"]={"train":{"footInsights":forecast_metrics(forecast_train,"p","pick")},
            "test":{"footInsights":forecast_metrics(forecast_test,"p","pick")},
            "scope":"Forecast-only evaluation on all valid pre-kickoff FootInsights 1X2 predictions; no odds or profitability claims. Strategy ROI is evaluated separately only on verified timestamped prices."}
        specs=[("market_favorite",0),("footinsights_favorite",0),("value_edge_2pct",.02),("value_edge_5pct",.05),("value_edge_10pct",.10),("underdog_value",0)]
        for name,threshold in specs:
            train_metrics=run_bets(train,name,threshold)
            test_metrics=run_bets(test,name,threshold)
            event_ci=bootstrap_ci(test,name,threshold)
            cluster_ci=cluster_bootstrap_ci_strategy(test,name,threshold)
            report["strategies"][name]={"train":train_metrics,"test":test_metrics,
                "testBootstrap95":event_ci,"testClusterBootstrap95":cluster_ci,"threshold":threshold,
                "promotionGate":promotion_gate(train_metrics,test_metrics,cluster_ci),
                "method":"one fixed 1-unit selection per event at most; hash-verified Pinnacle pin_open price reduced by 50 bps; 2% commission on net winnings"}
        # Immutable pre-fix report was archived on main before this runner change.
        try:
            baseline=fetch_json("https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/main/docs/reports/runner-0.2.9-pre-first-hash-fix.json")
            old_data=baseline.get("data",{})
            report["beforeAfterComparison"]={
                "baselineReport":"docs/reports/runner-0.2.9-pre-first-hash-fix.json",
                "before":{
                    "runnerVersion":baseline.get("runnerVersion"),
                    "csvRows":old_data.get("tipsAuditRows"),
                    "snapshotRows":old_data.get("tipsSnapshotVerification",{}).get("snapshotRows"),
                    "verifiedHashRecords":old_data.get("tipsSnapshotVerification",{}).get("verifiedPreKickoffRows"),
                    "matchedFixtures":old_data.get("matchedSameFixturesWithVerifiedPrices"),
                    "strategyTrain":old_data.get("strategyTrain"),
                    "strategyTest":old_data.get("strategyTest"),
                    "testRoi":{k:v.get("test",{}).get("roi") for k,v in baseline.get("strategies",{}).items()}
                },
                "after":{
                    "runnerVersion":MANIFEST["runnerVersion"],
                    "csvRows":len(tips_raw),
                    "snapshotRows":tips_snapshot_audit.get("snapshotRows"),
                    "uniqueHashRecords":tips_snapshot_audit.get("uniqueHashRecords"),
                    "duplicateSnapshotRows":tips_snapshot_audit.get("duplicateSnapshotRows"),
                    "verifiedHashRecords":tips_snapshot_audit.get("verifiedUniqueHashRecords"),
                    "matchedFixtures":len(joined),
                    "strategyTrain":len(train),
                    "strategyTest":len(test),
                    "testRoi":{k:v.get("test",{}).get("roi") for k,v in report["strategies"].items()}
                }
            }
        except Exception as baseline_exc:
            report["beforeAfterComparison"]={"status":"baseline_unavailable","error":str(baseline_exc)[:300],
                "baselineReport":"docs/reports/runner-0.2.9-pre-first-hash-fix.json"}
        if not joined:report["data"]["status"]="no_exact_overlap"
        report["upstreamEngineResults"]=run_native_upstream_adapters(report,joined,cut,foot,forecast_cut)
        # Execute infrastructure/data specialists against pinned local artifacts.
        # They are not counted as independent betting strategies.
        report["specialistResults"]=run_specialist_adapters(report["sources"])
        report["quantumMasterModel"]=build_quantum_master_model(foot,forecast_cut,report["upstreamEngineResults"])
        for engine_result in report["upstreamEngineResults"].values():
            if engine_result.get("profiles"):
                for profile_result in engine_result["profiles"].values():
                    profile_result["promotionGate"]=promotion_gate(profile_result["train"],profile_result["test"],profile_result["test"].get("clusterBootstrap95"))
                engine_result["promotionGate"]=promotion_gate(engine_result["train"],engine_result["test"],engine_result["test"].get("clusterBootstrap95"))
            else:
                engine_result["promotionGate"]=promotion_gate(engine_result["train"],engine_result["test"],engine_result["test"].get("clusterBootstrap95"))
        report["shield"]={"status":"blocked","executionEnabled":False,"realMoneyExecution":False,
            "reason":"No engine currently passes the QBA sample, train/test, uncertainty, drawdown and independent-dataset research gate."}
        for source in report["sources"]:
            source.pop("_venvPath",None)
            source.pop("_sourcePath",None)
            source.pop("dependenciesInstalled",None)
    except Exception as exc:
        report["data"]={"status":"unavailable","error":str(exc)[:500]}
        report["warnings"].append("External dataset fetch or schema validation failed; no backtest metrics are claimed.")
    # Separate multi-sport market calibration dataset. This is deliberately not
    # counted as one of the eight upstream engines and cannot unlock Shield.
    try:
        from multisport_benchmark import run as run_multisport_benchmark
        report["multiSportMarketCalibration"]=run_multisport_benchmark()
    except Exception as exc:
        report["multiSportMarketCalibration"]={"status":"unavailable","error":str(exc)[:600],
            "executionEnabled":False,"realMoneyExecution":False}
        report["warnings"].append("Live2Sport multi-sport research dataset unavailable; no multi-sport calibration metrics are claimed.")
    report.setdefault("specialistResults",{})["multi_sport_odds"]=summarize_multisport_benchmark(
        next((source for source in report["sources"] if source.get("id")=="multi_sport_odds"), {}),
        report.get("multiSportMarketCalibration"),
    )
    report["engineAgentTeam"]=build_agent_team(
        report["sources"],
        report.get("upstreamEngineResults",{}),
        report["data"].get("status"),
        report.get("quantumMasterModel"),
        report.get("specialistResults",{}),
    )
    # Summarize completeness explicitly: partial source/engine coverage must never be
    # labelled as a fully completed pipeline stage.
    source_ready_statuses = {"source_checkout_compiled", "docs_only_source_pinned"}
    source_ready_count = sum(1 for item in report.get("sources", [])
                             if item.get("status") in source_ready_statuses)
    source_count = len(report.get("sources", []))
    expected_native_engines = {
        "smart_odds", "backtestbuddy", "betting_backtester",
        "forecasting_calibration", "quantbet_safe", "quantbet_value", "quantbet_neural",
    }
    native_results = report.get("upstreamEngineResults", {})
    native_engine_count = len(native_results)
    native_execution_complete = expected_native_engines.issubset(native_results)
    promotion_results = [native_results.get(engine, {}).get("promotionGate")
                         for engine in expected_native_engines if engine in native_results]
    promotion_gates_complete = (native_execution_complete and
                                all(isinstance(gate, dict) for gate in promotion_results))
    # Publish a typed, auditable result message from every engine to the coordinator.
    # Engines share the run snapshot but do not forward peer predictions to one another.
    report["agentBus"]=build_agent_bus(
        report["engineAgentTeam"],
        {
            "runId": report.get("runAt"),
            "datasetSnapshotSha256": report.get("data",{}).get("snapshotSha256"),
            "fixtureCount": report.get("data",{}).get("matchedFixtures",0),
            "forecastFixtureCount": len(foot),
        },
        engine_results=report.get("upstreamEngineResults",{}),
        specialist_results=report.get("specialistResults",{}),
        sources=report.get("sources",[]),
        master_model=report.get("quantumMasterModel"),
        strategies=report.get("strategies",{}),
        research_components={
            "multi_sport_market_calibration": report.get("multiSportMarketCalibration"),
            "prospective_forecast_ledger": report.get("prospectiveForecastEvaluation"),
        },
        pipeline_components={
            "research_registry": {
                "dependsOn": ["run:shared_dataset"],
                "status": "loaded" if report.get("researchRegistry") else "unavailable",
                "version": (report.get("researchRegistry") or {}).get("version"),
                "studyCount": (report.get("researchRegistry") or {}).get("studyCount", 0),
                "dataSourceCount": len((report.get("researchRegistry") or {}).get("dataSources", [])),
            },
            "source_checkout_and_license_probe": {
                "dependsOn": ["run:shared_dataset"],
                "status": ("completed" if source_count and source_ready_count == source_count
                           else "partial" if source_ready_count else "unavailable"),
                "sourceCount": source_count,
                "sourceReadyCount": source_ready_count,
            },
            "point_in_time_snapshot_verification": {
                "dependsOn": ["pipeline:source_checkout_and_license_probe"],
                "status": (
                    "verified" if (
                        (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRows", 0)
                        and (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRowsWithVerifiedPreKickoffAppearance", 0)
                        == (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRows", 0)
                    )
                    else "partial" if (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRowsWithVerifiedPreKickoffAppearance", 0)
                    else "unavailable"
                ),
                "partialResultUsable": bool((report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRowsWithVerifiedPreKickoffAppearance", 0)),
                "partialResultNote": (
                    f"Только {(report.get('data', {}).get('tipsSnapshotVerification') or {}).get('csvRowsWithVerifiedPreKickoffAppearance', 0)} из "
                    f"{(report.get('data', {}).get('tipsSnapshotVerification') or {}).get('csvRows', 0)} строк прошли point-in-time проверку; ниже по графу разрешено использовать только эту подтверждённую часть."
                    if (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRowsWithVerifiedPreKickoffAppearance", 0)
                    < (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRows", 0)
                    and (report.get("data", {}).get("tipsSnapshotVerification") or {}).get("csvRowsWithVerifiedPreKickoffAppearance", 0)
                    else None
                ),
                **(report.get("data", {}).get("tipsSnapshotVerification") or {}),
            },
            "quote_timestamp_validation": {
                "dependsOn": ["pipeline:point_in_time_snapshot_verification"],
                "status": (
                    "verified" if (
                        (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("rows", 0)
                        and (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("eligible_quotes", 0)
                        == (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("rows", 0)
                    )
                    else "partial" if (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("eligible_quotes", 0)
                    else "unavailable"
                ),
                "partialResultUsable": bool((report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("eligible_quotes", 0)),
                "partialResultNote": (
                    f"Подтверждено котировок: {(report.get('data', {}).get('tipsQuoteTimestampAudit') or {}).get('eligible_quotes', 0)} из "
                    f"{(report.get('data', {}).get('tipsQuoteTimestampAudit') or {}).get('rows', 0)}; стратегии используют только котировки с проверенным временем и точным hash."
                    if (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("eligible_quotes", 0)
                    < (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("rows", 0)
                    and (report.get("data", {}).get("tipsQuoteTimestampAudit") or {}).get("eligible_quotes", 0)
                    else None
                ),
                **(report.get("data", {}).get("tipsQuoteTimestampAudit") or {}),
            },
            "fixture_matching": {
                "dependsOn": ["pipeline:quote_timestamp_validation"],
                "status": "matched" if report.get("data", {}).get("matchedSameFixturesWithVerifiedPrices", 0) else "no_exact_overlap",
                "matchedFixtures": report.get("data", {}).get("matchedSameFixturesWithVerifiedPrices", 0),
            },
            "forecast_input_validation": {
                "dependsOn": ["run:shared_dataset"],
                "status": (
                    "evaluated" if report.get("data", {}).get("forecastTrain", 0) and report.get("data", {}).get("forecastTest", 0)
                    else "partial" if report.get("data", {}).get("forecastTrain", 0) or report.get("data", {}).get("forecastTest", 0)
                    else "unavailable"
                ),
                "partialResultUsable": bool(report.get("data", {}).get("forecastTrain", 0) or report.get("data", {}).get("forecastTest", 0)),
                "partialResultNote": (
                    "Прогнозная выборка существует только в одной из двух временных частей; ценовая валидация не подменяет эту проверку."
                    if not (report.get("data", {}).get("forecastTrain", 0) and report.get("data", {}).get("forecastTest", 0))
                    and (report.get("data", {}).get("forecastTrain", 0) or report.get("data", {}).get("forecastTest", 0))
                    else None
                ),
                "validForecastRows": report.get("data", {}).get("footInsightsEligiblePreKickoff1x2", 0),
                "trainRows": report.get("data", {}).get("forecastTrain", 0),
                "testRows": report.get("data", {}).get("forecastTest", 0),
            },
            "forecast_evaluation": {
                "dependsOn": ["pipeline:forecast_input_validation"],
                "status": "evaluated" if report.get("forecastComparison") else "unavailable",
                "result": report.get("forecastComparison", {}),
            },
            "strategy_backtests": {
                "dependsOn": ["pipeline:fixture_matching"],
                "status": "evaluated" if report.get("strategies") else "unavailable",
                "strategyCount": len(report.get("strategies", {})),
            },
            "native_engine_execution": {
                "dependsOn": ["pipeline:fixture_matching", "pipeline:source_checkout_and_license_probe"],
                "status": ("executed" if native_execution_complete
                           else "partial" if native_engine_count else "unavailable"),
                "engineCount": native_engine_count,
                "expectedEngineCount": len(expected_native_engines),
            },
            "promotion_gates": {
                "dependsOn": ["pipeline:native_engine_execution", "pipeline:strategy_backtests"],
                "status": ("evaluated" if promotion_gates_complete
                           else "partial" if promotion_results else "unavailable"),
                "engineCount": native_engine_count,
                "expectedEngineCount": len(expected_native_engines),
                "passed": sum(1 for gate in promotion_results if gate.get("eligible") is True),
            },
            "shield_safety_gate": {
                **report.get("shield", {"status": "blocked", "executionEnabled": False, "realMoneyExecution": False}),
                "dependsOn": ["pipeline:promotion_gates"],
            },
        },
    )
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"output":str(OUT),"data":report["data"],"sourceStatuses":[{"id":x["id"],"status":x["status"],"commit":x["commit"]} for x in report["sources"]],"strategies":report["strategies"]},ensure_ascii=False))
if __name__=="__main__":
    main()
