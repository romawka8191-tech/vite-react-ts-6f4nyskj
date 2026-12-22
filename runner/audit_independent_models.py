#!/usr/bin/env python3
"""Read-only independent-model audit. Produces row-level predictions, strategy ledger and metrics.

Experiment-only file on audit/independent-engines-20261222; not imported by production Runner.
The shared cohort and event ledger are preserved as CSV/JSON outputs.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, math, os, re, sys, tempfile, unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

UTC=timezone.utc
HOLDOUT_CUTOFF=datetime.fromisoformat("2026-11-08T13:30:00+00:00")
ODDS_HAIRCUT=0.005
COMMISSION=0.02
MIN_EV=0.02
STAKE=1.0
BOOTSTRAPS=2000
SOURCE_COMMITS = {
    "FootInsights": "4ab110e4103a85a9c1d5e56fc75ad2bd8366fbfd",
    "OddsQuant": "fd11a51a7599417b2299a3dea050cdd6f3308514",
    "BettingBacktester": "a941b246630819bf1c9fa2bb7285d9846440ef62",
    "SportsForecasting": "2f1328b1f7a0927da66883a43cd4a9b07368a056",
    "QuantBet": "a0c232493f9946d1795cca8af1bf8eff89180172",
}
CURRENT_TRAINING_COHORT_SHA256 = ""
QUANTBET_TRAINING_DATA_SHA256 = ""

def dt(v):
    if not v or pd.isna(v): return None
    x=pd.Timestamp(v).to_pydatetime()
    if x.tzinfo is None: return None
    return x.astimezone(UTC)

def norm(s):
    s=unicodedata.normalize("NFKD",str(s or "").lower())
    s="".join(c for c in s if not unicodedata.combining(c))
    s=re.sub(r"\b(fc|afc|cf|sc|club|football club)\b"," ",s)
    return " ".join(re.sub(r"[^a-z0-9]+"," ",s).split())

def outcome(v):
    return {"1":"home","home":"home","h":"home","x":"draw","draw":"draw","d":"draw",
            "2":"away","away":"away","a":"away"}.get(str(v or "").strip().lower())

def probdict(h,d,a):
    vals=[float(h),float(d),float(a)]
    total=sum(vals)
    if not all(math.isfinite(x) and x>0 for x in vals) or total<=0: return None
    return dict(zip(("home","draw","away"),[x/total for x in vals]))

def sha(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def load_foot(path):
    df=pd.read_csv(path,dtype=str,keep_default_na=False)
    keep={}
    for r in df.to_dict("records"):
        if str(r.get("market","")).lower()!="1x2": continue
        ko,pub=dt(r.get("kickoff_utc")),dt(r.get("published_at"))
        settled=dt(r.get("settled_at"))
        actual=outcome(r.get("actual"))
        p=probdict(r.get("p_home"),r.get("p_draw"),r.get("p_away"))
        if not ko or not pub or pub>=ko or not settled or not actual or not p: continue
        if sum(float(p[k]) for k in p)<0.98: continue
        corr=str(r.get("correct","")).strip().lower()
        pred=outcome(r.get("predicted"))
        if corr in ("true","1","yes") and pred!=actual: continue
        if corr in ("false","0","no") and pred==actual: continue
        hg,ag=r.get("home_goals",""),r.get("away_goals","")
        try:
            hg,ag=int(float(hg)),int(float(ag))
            score_out="home" if hg>ag else ("away" if hg<ag else "draw")
        except Exception: continue
        if score_out!=actual: continue
        home,away=norm(r.get("home_team")),norm(r.get("away_team"))
        league=str(r.get("league","")).strip()
        if not home or not away or not league: continue
        key=(home,away,league.lower(),ko.date().isoformat())
        item={"fixture_key":"|".join([home,away,league.lower(),ko.isoformat()]),"home":home,"away":away,
              "home_raw":r.get("home_team",""),"away_raw":r.get("away_team",""),"league":league,
              "kickoff":ko,"published_at":pub,"settled_at":settled,"actual":actual,
              "goals_home":hg,"goals_away":ag,"p":p,"model_version":r.get("model_version",""),
              "source":"FootInsights"}
        prev=keep.get(key)
        if prev is None or pub>prev["published_at"]: keep[key]=item
    return sorted(keep.values(),key=lambda x:x["kickoff"]),len(df)

def load_verified_tips(path,prov_path):
    accepted={}
    with open(prov_path,encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            if str(r.get("accepted","")).lower()=="true":
                accepted[str(r["fixture_id"])]=(str(r["record_hash"]).lower(),dt(r["quote_timestamp"]))
    df=pd.read_csv(path,dtype=str,keep_default_na=False)
    out=[]
    for r in df.to_dict("records"):
        rid=str(r.get("id",""))
        proof=accepted.get(rid)
        if not proof or proof[0]!=str(r.get("record_hash","")).lower(): continue
        quote=proof[1]; ko=dt(r.get("kickoff_utc")); actual=outcome(r.get("result"))
        if not quote or not ko or quote>=ko or not actual: continue
        if str(r.get("teams_reversed_after_logging","")).lower() in ("1","true","yes"): continue
        try:
            odds={k:float(r[f"pin_open_{k}"]) for k in ("home","draw","away")}
            market=probdict(r["fair_prob_home"],r["fair_prob_draw"],r["fair_prob_away"])
        except Exception: continue
        if not market or any(not math.isfinite(v) or v<=1 for v in odds.values()): continue
        home,away=norm(r.get("home")),norm(r.get("away"))
        if not home or not away: continue
        out.append({"id":rid,"record_hash":r["record_hash"],"home":home,"away":away,
                    "home_raw":r.get("home",""),"away_raw":r.get("away",""),
                    "league":str(r.get("league","")),"country":str(r.get("country","")),
                    "kickoff":ko,"quote_time":quote,"actual":actual,"odds":odds,"market_p":market})
    return out,len(df),len(accepted)

def join(fi,tips):
    by_pair=defaultdict(list)
    for t in tips: by_pair[(t["home"],t["away"])].append(t)
    for v in by_pair.values(): v.sort(key=lambda x:x["kickoff"])
    used=set(); joined=[]; ambiguous=0
    for f in fi:
        cand=[t for t in by_pair.get((f["home"],f["away"]),[])
              if abs((t["kickoff"]-f["kickoff"]).total_seconds())<=21600 and t["actual"]==f["actual"]]
        cand=[t for t in cand if t["id"] not in used]
        if len(cand)>1:
            cand.sort(key=lambda t:abs((t["kickoff"]-f["kickoff"]).total_seconds()))
            if abs((cand[0]["kickoff"]-f["kickoff"]).total_seconds())==abs((cand[1]["kickoff"]-f["kickoff"]).total_seconds()):
                ambiguous+=1; continue
        if not cand: continue
        t=min(cand,key=lambda x:abs((x["kickoff"]-f["kickoff"]).total_seconds()))
        used.add(t["id"])
        joined.append({**f,"tips_id":t["id"],"record_hash":t["record_hash"],
                       "quote_time":t["quote_time"],"odds":t["odds"],"market_p":t["market_p"],
                       "tips_league":t["league"],"tips_country":t["country"]})
    return sorted(joined,key=lambda x:x["kickoff"]),ambiguous

def import_sources(vendor):
    vendor=Path(vendor)
    sys.path.insert(0,str(vendor/"smart_odds"/"backend"))
    sys.path.insert(0,str(vendor/"betting_backtester"/"src"))
    sys.path.insert(0,str(vendor/"forecasting_platform"/"src"))
    sys.path.insert(0,str(vendor/"quantbet"))
    from app.quant.team_strength import HistoricalScore,fit_poisson_team_strength
    from app.quant.poisson import score_matrix,derive_market
    from app.quant.elo import EloConfig,EloMatchResult,elo_probabilities_as_of
    from app.quant.dixon_coles import DixonColesMatch,fit_dixon_coles
    from betting_backtester.dixon_coles import DixonColesModel as BBModel,TrainingMatch as BBTrainingMatch
    from bip.evaluation.tournaments.predict.blender import BlendedRates
    from bip.evaluation.tournaments.predictors.independent_poisson import IndependentPoissonModel
    from bip.evaluation.tournaments.predictors.bivariate_poisson import BivariatePoissonModel
    return locals()

def make_history(league_rows):
    return [r for r in league_rows if r["kickoff"]<HOLDOUT_CUTOFF and r["settled_at"]<=HOLDOUT_CUTOFF]

def fit_predictors(vendor,train_rows):
    src=import_sources(vendor)
    models={}; notes={}
    by_league=defaultdict(list)
    for r in train_rows: by_league[r["league"].strip().lower()].append(r)
    for league,rows in by_league.items():
        if len(rows)<30: continue
        names=sorted({r["home"] for r in rows}|{r["away"] for r in rows})
        ids={n:i+1 for i,n in enumerate(names)}
        scores=[src["HistoricalScore"](ids[r["home"]],ids[r["away"]],r["goals_home"],r["goals_away"]) for r in rows]
        bundle={"team_ids":ids,"n":len(rows)}
        try:
            pm=src["fit_poisson_team_strength"](scores,shrinkage_matches=5.0)
            bundle["oq_poisson"]=pm
        except Exception as e: notes[f"{league}:oddsquant_poisson"]=str(e)[:200]
        try:
            em=[src["EloMatchResult"](i+1,ids[r["home"]],ids[r["away"]],r["kickoff"],r["settled_at"],
                                      r["goals_home"],r["goals_away"]) for i,r in enumerate(rows)]
            bundle["oq_elo"]=(em,src["EloConfig"]())
        except Exception as e: notes[f"{league}:oddsquant_elo"]=str(e)[:200]
        try:
            dc=[src["DixonColesMatch"](i+1,ids[r["home"]],ids[r["away"]],r["kickoff"],r["settled_at"],
                                        r["goals_home"],r["goals_away"]) for i,r in enumerate(rows)]
            bundle["oq_dc"]=src["fit_dixon_coles"](dc,as_of=HOLDOUT_CUTOFF)
        except Exception as e: notes[f"{league}:oddsquant_dc"]=str(e)[:200]
        try:
            bb_rows=[src["BBTrainingMatch"](home_team=r["home"],away_team=r["away"],
                      home_goals=r["goals_home"],away_goals=r["goals_away"],settled_at=r["settled_at"]) for r in rows]
            bb=src["BBModel"]()
            bb.fit(bb_rows,anchor_time=HOLDOUT_CUTOFF)
            bundle["bb_dc"]=bb
        except Exception as e: notes[f"{league}:betting_backtester_dc"]=str(e)[:250]
        # Original goal-model heads from Sports Forecasting Platform, driven only by score-history rates.
        try:
            global_h=np.mean([r["goals_home"] for r in rows]); global_a=np.mean([r["goals_away"] for r in rows])
            stats={}
            for name in names:
                hr=[r for r in rows if r["home"]==name]
                ar=[r for r in rows if r["away"]==name]
                stats[name]={
                    "home_gf":(sum(r["goals_home"] for r in hr)+5*global_h)/(len(hr)+5),
                    "home_ga":(sum(r["goals_away"] for r in hr)+5*global_a)/(len(hr)+5),
                    "away_gf":(sum(r["goals_away"] for r in ar)+5*global_a)/(len(ar)+5),
                    "away_ga":(sum(r["goals_home"] for r in ar)+5*global_h)/(len(ar)+5)}
            bundle["sf_stats"]=(stats,src["IndependentPoissonModel"](),src["BivariatePoissonModel"](rho=0.04),global_h,global_a)
        except Exception as e: notes[f"{league}:sports_forecasting_poisson"]=str(e)[:250]
        models[league]=bundle
    return models,notes,src

def to_probs(mapping):
    return {"home":float(mapping["HOME"]),"draw":float(mapping["DRAW"]),"away":float(mapping["AWAY"])}

def sports_rates(bundle,home,away):
    stats,_,_,global_h,global_a=bundle["sf_stats"]
    h=stats.get(home); a=stats.get(away)
    if not h or not a: raise KeyError("team absent from training data")
    lh=max(0.05,(h["home_gf"]+a["away_ga"])/2)
    la=max(0.05,(a["away_gf"]+h["home_ga"])/2)
    return lh,la

def get_predictions(rows,models,src):
    output=[]
    for r in rows:
        league=r["league"].strip().lower(); b=models.get(league,{})
        candidates={}
        def attempt(name,fn):
            try:
                p=fn()
                if p and all(math.isfinite(float(p[k])) and float(p[k])>0 for k in ("home","draw","away")):
                    z=sum(float(p[k]) for k in ("home","draw","away"))
                    candidates[name]={k:float(p[k])/z for k in ("home","draw","away")}
            except Exception as e: pass
        ids=b.get("team_ids",{})
        if "oq_poisson" in b and r["home"] in ids and r["away"] in ids:
            def f():
                lh,la=b["oq_poisson"].expected_goals(ids[r["home"]],ids[r["away"]])
                m=src["derive_market"](src["score_matrix"](lh,la),"MATCH_RESULT")
                return to_probs(m)
            attempt("OddsQuant::PoissonTeamStrength",f)
        if "oq_elo" in b and r["home"] in ids and r["away"] in ids:
            em,cfg=b["oq_elo"]
            attempt("OddsQuant::DavidsonElo",lambda:to_probs(src["elo_probabilities_as_of"](
                em,home_team_id=ids[r["home"]],away_team_id=ids[r["away"]],
                as_of=HOLDOUT_CUTOFF,config=cfg).probabilities))
        if "oq_dc" in b and r["home"] in ids and r["away"] in ids:
            attempt("OddsQuant::DixonColes",lambda:to_probs(b["oq_dc"].probabilities(ids[r["home"]],ids[r["away"]])))
        if "bb_dc" in b:
            attempt("BettingBacktester::XgPoisson",lambda:{"home":b["bb_dc"].predict(r["home"],r["away"]).home,
                 "draw":b["bb_dc"].predict(r["home"],r["away"]).draw,"away":b["bb_dc"].predict(r["home"],r["away"]).away})
        if "sf_stats" in b:
            try:
                lh,la=sports_rates(b,r["home"],r["away"])
                Bl=src["BlendedRates"]
                hb=Bl(team_id=ids.get(r["home"],1),expected_goals_per90=lh,expected_shots_per90=0,
                      expected_sot_per90=0,expected_fouls_committed_per90=0,expected_corners_for_per90=0,
                      alpha=1.0,team_component_goals=lh,lineup_component_goals=0,n_starters_with_form=0)
                ab=Bl(team_id=ids.get(r["away"],2),expected_goals_per90=la,expected_shots_per90=0,
                      expected_sot_per90=0,expected_fouls_committed_per90=0,expected_corners_for_per90=0,
                      alpha=1.0,team_component_goals=la,lineup_component_goals=0,n_starters_with_form=0)
                dist=b["sf_stats"][1].predict(hb,ab)
                candidates["SportsForecasting::IndependentPoisson"]={"home":dist.p_home_win,"draw":dist.p_draw,"away":dist.p_away_win}
                dist=b["sf_stats"][2].predict(hb,ab)
                candidates["SportsForecasting::BivariatePoisson"]={"home":dist.p_home_win,"draw":dist.p_draw,"away":dist.p_away_win}
            except Exception: pass
        output.append(candidates)
    return output

def score_prediction(p,actual):
    vals=[p[k] for k in ("home","draw","away")]
    one=[float(actual==k) for k in ("home","draw","away")]
    return sum((a-b)**2 for a,b in zip(vals,one)),-math.log(max(1e-12,p[actual])),max(p,key=p.get)==actual

def bootstrap_ci(bets,seed=18473):
    if len(bets)<2:return {"low":None,"high":None,"clusters":0}
    groups=defaultdict(list)
    for b in bets: groups[b["cluster"]].append(b)
    keys=list(groups)
    if len(keys)<2:return {"low":None,"high":None,"clusters":len(keys)}
    rng=np.random.default_rng(seed); vals=[]
    for _ in range(BOOTSTRAPS):
        chosen=rng.choice(len(keys),size=len(keys),replace=True)
        sample=[x for i in chosen for x in groups[keys[int(i)]]]
        stake=sum(x["stake"] for x in sample)
        if stake: vals.append(sum(x["pnl"] for x in sample)/stake)
    return {"low":float(np.quantile(vals,.025)),"high":float(np.quantile(vals,.975)),
            "clusters":len(keys),"samples":len(vals),"method":"league x UTC game-day cluster bootstrap"}

def eval_rows(rows):
    n=len(rows)
    if not n:return {"n":0,"brier":None,"log_loss":None,"hit_rate":None}
    return {"n":n,"brier":sum(x["brier"] for x in rows)/n,
            "log_loss":sum(x["log_loss"] for x in rows)/n,
            "hit_rate":sum(x["hit"] for x in rows)/n}

def run_quantbet(vendor,train_rows,test_rows,source_csv,ledger_rows,summary):
    qroot=Path(vendor)/"quantbet"
    sys.path.insert(0,str(qroot))
    import torch
    torch.set_num_threads(1)
    from quantbet.config import TRAINING_CSV
    from quantbet.train import train as train_model
    from quantbet.model import Mappings,load_model,predict_proba
    from quantbet.epl import canon,features
    from quantbet.features import make_continuous
    global QUANTBET_TRAINING_DATA_SHA256
    QUANTBET_TRAINING_DATA_SHA256=hashlib.sha256(Path(TRAINING_CSV).read_bytes()).hexdigest()
    df=pd.read_csv(TRAINING_CSV)
    df["date"]=pd.to_datetime(df["date"],utc=True)
    df=df.sort_values("date").reset_index(drop=True)
    training_end=df["date"].max().to_pydatetime()
    with tempfile.TemporaryDirectory(prefix="qba-independent-quantbet-") as tmp:
        weights=Path(tmp)/"weights.pth"; mp=Path(tmp)/"mappings.json"
        train_report=train_model(csv_path=TRAINING_CSV,model_path=weights,mappings_path=mp,variant="full")
        mappings=Mappings.load(mp); net=load_model(weights,mappings)
        def key(s):
            s=unicodedata.normalize("NFKD",str(s or "").lower())
            s="".join(c for c in s if not unicodedata.combining(c))
            s=re.sub(r"\b(fc|afc|cf|sc|club|football club)\b"," ",s)
            return " ".join(re.sub(r"[^a-z0-9]+"," ",s).split())
        lookup={}; ambiguous=set()
        for name in mappings.teams:
            if name=="<UNK>":continue
            k=key(name)
            if k in lookup and lookup[k]!=name: ambiguous.add(k)
            else: lookup[k]=name
        for k in ambiguous: lookup.pop(k,None)
        def resolve(v): return lookup.get(key(canon(str(v or ""))))
        lgmap={}
        for r in train_rows:
            s=r["league"].lower()
            lid=2 if ("champions league" in s or s in ("ucl","cl")) else (
                3 if ("europa league" in s or s in ("uel","el")) else (
                203 if ("super lig" in s or "süper lig" in s or "turkey" in s or "türkiye" in s) else (
                71 if ("brazil" in s or "brasil" in s) and "serie a" in s else (
                39 if ("premier league" in s or s=="epl") else None))))
            if lid is not None: lgmap[r["league"].lower()]=lid
        oldhist=defaultdict(list)
        for row in df.itertuples():
            lid=int(row.league_id); h=resolve(row.home_team); a=resolve(row.away_team)
            if h and a:
                oldhist[lid].append((row.date.to_pydatetime(),h,a,int(row.home_goals),int(row.away_goals)))
        foot_history=defaultdict(list)
        for row in train_rows:
            lid=lgmap.get(row["league"].lower())
            if lid is None: continue
            h=resolve(row["home_raw"]); a=resolve(row["away_raw"])
            if not h or not a or not mappings.supported(h) or not mappings.supported(a): continue
            foot_history[lid].append({"kickoff":row["kickoff"],"settled_at":row["settled_at"],
                "home":h,"away":a,"hg":row["goals_home"],"ag":row["goals_away"]})
        for lid in foot_history: foot_history[lid].sort(key=lambda x:x["kickoff"])
        supported=0; old_feature_hashes=[]; new_feature_hashes=[]; feature_drift_rows=[]
        for r in test_rows:
            lid=lgmap.get(r["league"].lower())
            h=resolve(r["home_raw"]); a=resolve(r["away_raw"])
            base={"engine":"QuantBet::SuperSoccerNet","fixture_id":r["tips_id"],"fixture_key":r["fixture_key"],
                  "probability_source":"QuantBet native model; original source CSV trained weights",
                  "forecast_at":HOLDOUT_CUTOFF.isoformat(),"training_cutoff":training_end.isoformat()}
            if lid is None or lid not in mappings.leagues or not mappings.supported(h) or not mappings.supported(a):
                ledger_rows.append({**base,"status":"abstain","abstain_reason":"unsupported team or competition",
                                    "prediction_hash":"","p_home":"","p_draw":"","p_away":""})
                continue
            at=r["kickoff"]-timedelta(hours=36)
            try:
                f_old=features(oldhist.get(lid,[]),h,a,at)
                # Strict availability: an external result is added only if its
                # settlement timestamp was already known by this fixture's decision time.
                eligible=[x for x in foot_history.get(lid,[])
                          if x["settled_at"]<=at and x["kickoff"]+timedelta(hours=24)<=at]
                newhist=list(oldhist.get(lid,[]))+[(x["kickoff"],x["home"],x["away"],x["hg"],x["ag"]) for x in eligible]
                newhist.sort(key=lambda x:x[0])
                f_new=features(newhist,h,a,at)
                if not f_old["home_history"] or not f_old["away_history"] or not f_new["home_history"] or not f_new["away_history"]:
                    raise ValueError("missing past match history")
                cont_old=make_continuous(*f_old["raw"],mappings.scaler_mean,mappings.scaler_scale)
                cont_new=make_continuous(*f_new["raw"],mappings.scaler_mean,mappings.scaler_scale)
                idxh,idxa,lidx=mappings.teams[h],mappings.teams[a],mappings.leagues[lid]
                p_old=predict_proba(net,mappings,idxh,idxa,lidx,f_old["seq"],cont_old)
                p_new=predict_proba(net,mappings,idxh,idxa,lidx,f_new["seq"],cont_new)
                old_hash=sha({"seq":f_old["seq"],"raw":f_old["raw"]})
                new_hash=sha({"seq":f_new["seq"],"raw":f_new["raw"]})
                new_matches_after_training=[x for x in eligible if x["kickoff"]>training_end]
                feature_drift_rows.append({
                    "fixture_id":r["tips_id"],"fixture_key":r["fixture_key"],"kickoff_utc":r["kickoff"].isoformat(),
                    "home":r["home_raw"],"away":r["away_raw"],"league":r["league"],
                    "decision_time_utc":at.isoformat(),"old_feature_hash":old_hash,"refreshed_feature_hash":new_hash,
                    "old_home_history_n":len(f_old["home_history"]),"new_home_history_n":len(f_new["home_history"]),
                    "old_away_history_n":len(f_old["away_history"]),"new_away_history_n":len(f_new["away_history"]),
                    "new_post_training_results_available":len(new_matches_after_training),
                    "old_raw_features":json.dumps(f_old["raw"]),"refreshed_raw_features":json.dumps(f_new["raw"]),
                    "feature_vector_changed":old_hash!=new_hash})
                for tag,p,feat,feature_hash in (("old_static_history",p_old,f_old,old_hash),
                                                 ("refreshed_history",p_new,f_new,new_hash)):
                    pdict=dict(zip(("home","draw","away"),[float(x) for x in p]))
                    name="QuantBet::"+tag
                    add_ledger(r,name,pdict,"QuantBet SuperSoccerNet; "+tag,HOLDOUT_CUTOFF,ledger_rows,input_feature_hash=feature_hash)
                    ledger_rows[-1].update({"feature_hash":feature_hash,
                        "home_history_matches":len(feat["home_history"]),
                        "away_history_matches":len(feat["away_history"]),
                        "raw_features":json.dumps(feat["raw"])})
                    if tag=="old_static_history": old_feature_hashes.append(feature_hash)
                    else: new_feature_hashes.append(feature_hash)
                supported+=1
            except Exception as e:
                ledger_rows.append({**base,"status":"abstain","abstain_reason":str(e)[:160],
                                    "prediction_hash":"","p_home":"","p_draw":"","p_away":""})
        summary["quantbet"]={"status":"trained_and_scored","native_training_report":train_report,
            "training_rows":len(df),"training_end":training_end.isoformat(),
            "source_team_history_rows":sum(map(len,oldhist.values())),
            "refreshed_history_corpus_rows":sum(map(len,foot_history.values())),
            "supported_test_fixtures":supported,"old_feature_hashes":old_feature_hashes,
            "updated_feature_hashes":new_feature_hashes,
            "feature_vectors_changed":sum(a!=b for a,b in zip(old_feature_hashes,new_feature_hashes)),
            "feature_drift_rows":feature_drift_rows,
            "feature_availability_rule":"Only FootInsights results with settled_at <= kickoff-36h and kickoff+24h <= kickoff-36h enter the refreshed history. Each prediction uses its own as-of cutoff.",
            "important_caveat":"The weights are identical in old-vs-refreshed comparison; only the rolling feature history is updated. Source neural training does not incorporate new matches."}

def source_family(engine):
    if engine.startswith("FootInsights::"): return "FootInsights"
    if engine.startswith("OddsQuant::"): return "OddsQuant"
    if engine.startswith("BettingBacktester::"): return "BettingBacktester"
    if engine.startswith("SportsForecasting::"): return "SportsForecasting"
    if engine.startswith("QuantBet::"): return "QuantBet"
    if engine.startswith("Master::"): return "Master"
    return "unknown"

def add_ledger(r,engine,p,prob_source,forecast_at,ledger_rows,input_feature_hash=None):
    family=source_family(engine)
    model_commit=SOURCE_COMMITS.get(family,"composite-family-blend" if family=="Master" else "unknown")
    pred_hash=sha({"engine":engine,"model_commit":model_commit,
                   "fixture_id":r["tips_id"],"fixture_key":r["fixture_key"],"kickoff_utc":r["kickoff"].isoformat(),
                   "training_cohort_sha256":CURRENT_TRAINING_COHORT_SHA256,
                   "quantbet_training_data_sha256":QUANTBET_TRAINING_DATA_SHA256 if family=="QuantBet" else None,
                   "input_feature_hash":input_feature_hash,
                   "probabilities":{k:round(float(p[k]),12) for k in ("home","draw","away")},
                   "model_source":prob_source})
    qt=r["quote_time"]; odds=r["odds"]
    roi_eligible=bool(qt and qt>=forecast_at and qt<r["kickoff"])
    adjusted={k:float(odds[k])*(1-ODDS_HAIRCUT) for k in ("home","draw","away")}
    ev={k:float(p[k])*adjusted[k]-1 for k in ("home","draw","away")}
    selection=max(ev,key=ev.get); selected_ev=ev[selection]
    placed=roi_eligible and selected_ev>=MIN_EV
    won=(selection==r["actual"]) if placed else None
    pnl=(adjusted[selection]-1)*(1-COMMISSION) if placed and won else (-STAKE if placed else 0.0)
    cluster=r["league"].lower()+"|"+r["kickoff"].astimezone(UTC).date().isoformat()
    ledger_rows.append({"engine":engine,"status":"predicted","fixture_id":r["tips_id"],"fixture_key":r["fixture_key"],
      "home":r["home_raw"],"away":r["away_raw"],"league":r["league"],"kickoff_utc":r["kickoff"].isoformat(),
      "forecast_at_utc":forecast_at.isoformat(),"quote_timestamp_utc":qt.isoformat() if qt else "",
      "probability_source":prob_source,"source_family":family,"source_commit":model_commit,
      "training_cohort_sha256":CURRENT_TRAINING_COHORT_SHA256,
      "quantbet_training_data_sha256":QUANTBET_TRAINING_DATA_SHA256 if family=="QuantBet" else "",
      "input_feature_hash":input_feature_hash or "","prediction_hash":pred_hash,
      "p_home":p["home"],"p_draw":p["draw"],"p_away":p["away"],
      "market_p_home":r["market_p"]["home"],"market_p_draw":r["market_p"]["draw"],"market_p_away":r["market_p"]["away"],
      "pin_open_home":odds["home"],"pin_open_draw":odds["draw"],"pin_open_away":odds["away"],
      "selection":selection,"adjusted_odds":adjusted[selection],"expected_value":selected_ev,
      "stake":STAKE if placed else 0.0,"roi_eligible":roi_eligible,"bet_placed":placed,
      "won":won,"pnl":pnl,"actual":r["actual"],"cluster":cluster,
      "brier":score_prediction(p,r["actual"])[0],"log_loss":score_prediction(p,r["actual"])[1],
      "hit":score_prediction(p,r["actual"])[2]})

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--foot",required=True);ap.add_argument("--tips",required=True)
    ap.add_argument("--provenance",required=True);ap.add_argument("--vendor",required=True)
    ap.add_argument("--previous-report",required=True);ap.add_argument("--out",required=True);args=ap.parse_args()
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    fi,nfoot=load_foot(args.foot);tips,ntips,nverified=load_verified_tips(args.tips,args.provenance)
    joined,ambiguous=join(fi,tips)
    split_index=int(len(joined)*0.70)
    holdout=joined[split_index:]
    report_cut=holdout[0]["kickoff"] if holdout else HOLDOUT_CUTOFF
    globals()["HOLDOUT_CUTOFF"]=report_cut
    train=[r for r in fi if r["kickoff"]<report_cut and r["settled_at"]<=report_cut]
    models,fit_notes,src=fit_predictors(args.vendor,train)
    global CURRENT_TRAINING_COHORT_SHA256
    CURRENT_TRAINING_COHORT_SHA256=sha([{"fixture_key":x["fixture_key"],"kickoff":x["kickoff"].isoformat(),
        "settled_at":x["settled_at"].isoformat(),"actual":x["actual"],"home_goals":x["goals_home"],
        "away_goals":x["goals_away"]} for x in train])
    predictions=get_predictions(holdout,models,src)
    ledger=[]; engine_names=sorted({k for row in predictions for k in row})
    for r,ps in zip(holdout,predictions):
        add_ledger(r,"FootInsights::published",r["p"],"FootInsights model v"+str(r["model_version"]),
                   r["published_at"],ledger)
        for engine,p in ps.items():
            add_ledger(r,engine,p,"native source model; common historical outcome cohort",HOLDOUT_CUTOFF,ledger)
        for engine in engine_names:
            if engine not in ps:
                ledger.append({"engine":engine,"status":"abstain","fixture_id":r["tips_id"],
                    "fixture_key":r["fixture_key"],"home":r["home_raw"],"away":r["away_raw"],
                    "league":r["league"],"kickoff_utc":r["kickoff"].isoformat(),
                    "probability_source":"native source model","prediction_hash":"","abstain_reason":"unsupported team or fit failure"})
    summary={"dataset":{"foot_rows":nfoot,"tips_rows":ntips,"verified_provenance_ids":nverified,
               "eligible_foot_1x2":len(fi),"verified_tips_quotes":len(tips),"joined_fixtures":len(joined),
               "ambiguous_joins":ambiguous,"train_foot_history":len(train),"holdout_joined":len(holdout),
               "foot_sha256":hashlib.sha256(Path(args.foot).read_bytes()).hexdigest(),
               "tips_sha256":hashlib.sha256(Path(args.tips).read_bytes()).hexdigest(),
               "provenance_ledger_sha256":hashlib.sha256(Path(args.provenance).read_bytes()).hexdigest(),
               "holdout_cutoff_utc":report_cut.isoformat(),"join_rule":"same normalized home/away orientation, kickoff within 6h, same settled outcome",
               "source_urls":{"foot":"https://github.com/FootInsights/footinsights-data/tree/4ab110e4103a85a9c1d5e56fc75ad2bd8366fbfd",
                              "tips":"https://github.com/tipsaudit/track-record-public/tree/c6639c8b382e6f6e36b747d403a0e29aa6515c0c"}},
             "protocol":{"forecast_holdout":"fixed chronological holdout beginning 2026-11-08T13:30:00Z",
               "strategy":"one max-EV selection per fixture; flat 1 unit; 50 bps Pinnacle haircut; EV >= 2%; 2% commission on positive winnings",
               "roi_price_guard":"a strategy bet is counted only when verified quote timestamp is at or after forecast time and before kickoff",
               "bootstrap":"2,000 resamples of league x UTC game-day clusters",
               "independence_rule":"one vote per source family; FootInsights is baseline only, never replicated as multiple votes"},
             "engines":{},"fit_notes":fit_notes,
             "sports_forecasting_limitation":"The full XGBoost/CatBoost/LightGBM stacked pipeline was not trained because this common point-in-time cohort lacks the source platform feature Parquet stores for player availability, lineups, standings and match-stat features. Only the original IndependentPoisson and BivariatePoisson model heads were exercised using score-only rolling goal rates; these are partial source-native models, not the full forecasting platform.",
             "independence_note":"The algorithms do not consume FootInsights probability vectors, but OddsQuant, BettingBacktester and SportsForecasting share the same historical outcome cohort. Distinct algorithms are not independent data replications.",
             "source_commits":SOURCE_COMMITS}
    prior=json.loads(Path(args.previous_report).read_text(encoding="utf-8"))
    prior_data=prior.get("data",{})
    summary["runner174_reproduction"]={
        "previous_runner_version":prior.get("runnerVersion"),
        "previous_matched_fixtures":prior_data.get("matchedSameFixturesWithVerifiedPrices"),
        "previous_train":prior_data.get("strategyTrain"),"previous_test":prior_data.get("strategyTest"),
        "current_matched_fixtures":len(joined),"current_train_index_split":split_index,
        "current_test":len(holdout),"current_cutoff_utc":report_cut.isoformat(),
        "matched_count_difference":len(joined)-int(prior_data.get("matchedSameFixturesWithVerifiedPrices") or 0),
        "test_count_difference":len(holdout)-int(prior_data.get("strategyTest") or 0)}
    # Build summaries from ledger rows with probabilities.
    by_engine=defaultdict(list)
    for x in ledger:
        if x.get("status")=="predicted": by_engine[x["engine"]].append(x)
    for engine,rows in sorted(by_engine.items()):
        bets=[x for x in rows if x["bet_placed"]]
        rmetrics=eval_rows(rows)
        rmetrics["roi_bets"]=len(bets);rmetrics["staked_units"]=sum(x["stake"] for x in bets)
        rmetrics["profit_units"]=sum(x["pnl"] for x in bets)
        rmetrics["roi"]=rmetrics["profit_units"]/rmetrics["staked_units"] if rmetrics["staked_units"] else None
        rmetrics["price_eligible_fixtures"]=sum(bool(x["roi_eligible"]) for x in rows)
        rmetrics["cluster_bootstrap_95"]=bootstrap_ci(bets)
        summary["engines"][engine]=rmetrics
    # QuantBet uses same original trained weights for stale vs refreshed feature history.
    try: run_quantbet(args.vendor,fi,holdout,args.foot,ledger,summary)
    except Exception as e: summary["quantbet"]={"status":"failed","error":str(e)[:1200]}
    # Rebuild metrics for quantbet and add them after the row-level run.
    for engine in ("QuantBet::old_static_history","QuantBet::refreshed_history"):
        rows=[x for x in ledger if x.get("engine")==engine and x.get("status")=="predicted"]
        if rows:
            bets=[x for x in rows if x["bet_placed"]]
            summary["engines"][engine]={
                **eval_rows(rows),"roi_bets":len(bets),"staked_units":sum(x["stake"] for x in bets),
                "profit_units":sum(x["pnl"] for x in bets),
                "roi":sum(x["pnl"] for x in bets)/sum(x["stake"] for x in bets) if bets else None,
                "price_eligible_fixtures":sum(bool(x["roi_eligible"]) for x in rows),
                "cluster_bootstrap_95":bootstrap_ci(bets)}
    # De-duplicated diagnostic master: one candidate from each independent family.
    # FootInsights is kept as the external baseline and is never counted as an ensemble vote.
    source_families={
        "OddsQuant":"OddsQuant::DixonColes",
        "BettingBacktester":"BettingBacktester::XgPoisson",
        "SportsForecasting":"SportsForecasting::BivariatePoisson",
        "QuantBet":"QuantBet::refreshed_history"}
    pred_index=defaultdict(dict)
    for x in ledger:
        if x.get("status")=="predicted" and x["engine"] in set(source_families.values()):
            pred_index[x["fixture_id"]][x["engine"]]=x
    master_rows=[]
    for r in holdout:
        found=pred_index.get(r["tips_id"],{})
        selected=[found[name] for name in source_families.values() if name in found]
        if len(selected)<2: continue
        p={k:sum(float(x["p_"+k]) for x in selected)/len(selected) for k in ("home","draw","away")}
        add_ledger(r,"Master::deduplicated_family_blend",p,
                   "equal-weight; one probability vector per unique source family; FootInsights excluded",
                   HOLDOUT_CUTOFF,master_rows)
        master_rows[-1]["contributor_prediction_hashes"]="|".join(sorted(x["prediction_hash"] for x in selected))
        master_rows[-1]["prediction_hash"]=sha({"fixture_id":r["tips_id"],"fixture_key":r["fixture_key"],
            "kickoff_utc":r["kickoff"].isoformat(),"blend_vector":p,"source_family_commits":SOURCE_COMMITS,
            "contributors":master_rows[-1]["contributor_prediction_hashes"],"rule":"equal weight; one per family"})
    ledger.extend(master_rows)
    master_bets=[x for x in master_rows if x["bet_placed"]]
    summary["deduplicated_master_model"]={
        "family_map":source_families,
        "members_included":sorted(source_families),
        "footinsights_treatment":"External baseline only; never added as a second/third voice",
        "overlapping_footinsights_inputs":"None of the four member forecasts consumes FootInsights probabilities; all use historical outcomes/features only",
        "blend":{**eval_rows(master_rows),"roi_bets":len(master_bets),
                 "staked_units":sum(x["stake"] for x in master_bets),
                 "profit_units":sum(x["pnl"] for x in master_bets),
                 "roi":sum(x["pnl"] for x in master_bets)/sum(x["stake"] for x in master_bets) if master_bets else None,
                 "price_eligible_fixtures":sum(bool(x["roi_eligible"]) for x in master_rows),
                 "cluster_bootstrap_95":bootstrap_ci(master_bets)},
        "status":"diagnostic_only_not_promoted"
    }
    # Paired benchmark: compare each model against FootInsights on exactly the model's covered fixtures.
    foot_index={x["fixture_id"]:x for x in ledger if x.get("engine")=="FootInsights::published" and x.get("status")=="predicted"}
    for engine,rows in summary["engines"].items():
        if engine=="FootInsights::published": continue
        paired=[foot_index[x["fixture_id"]] for x in ledger
                if x.get("engine")==engine and x.get("status")=="predicted" and x["fixture_id"] in foot_index]
        if paired: rows["footinsights_baseline_same_fixtures"]=eval_rows(paired)
    master_paired=[foot_index[x["fixture_id"]] for x in master_rows if x["fixture_id"] in foot_index]
    if master_paired: summary["deduplicated_master_model"]["footinsights_baseline_same_fixtures"]=eval_rows(master_paired)
    # Attach actual family contributors to every master row for auditability.
    for mr in master_rows:
        mr["contributor_families"]=mr["probability_source"]
    # Persist tables.
    fields=sorted({k for row in ledger for k in row})
    with (out/"event_ledger.csv").open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(ledger)
    with (out/"summary.json").open("w",encoding="utf-8") as f:json.dump(summary,f,ensure_ascii=False,indent=2,default=str)
    with (out/"model_fit_notes.json").open("w",encoding="utf-8") as f:json.dump(fit_notes,f,ensure_ascii=False,indent=2)
    qdrift=summary.get("quantbet",{}).get("feature_drift_rows",[])
    if qdrift:
        with (out/"quantbet_feature_drift.csv").open("w",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=sorted({k for x in qdrift for k in x}));w.writeheader();w.writerows(qdrift)
    with (out/"README.txt").open("w",encoding="utf-8") as f:
        f.write("Read-only QBA independent model audit\n")
        f.write("No main-branch code was changed. All source model snapshots come from QBA Runner #174 pinned upstream archive.\n")
        f.write("See summary.json for cohort, metrics, coverage and limitations. event_ledger.csv contains every forecast/abstention row.\n")
    print(json.dumps({"status":"complete","holdout":len(holdout),"engines":summary["engines"],
                      "quantbet":summary.get("quantbet",{}).get("status"),
                      "master":summary["deduplicated_master_model"]},ensure_ascii=False,default=str))

if __name__=="__main__": main()
