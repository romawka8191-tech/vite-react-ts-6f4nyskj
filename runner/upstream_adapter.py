#!/usr/bin/env python3
"""Thin adapters that exercise licensed upstream backtest libraries on QBA fixtures."""
import json, math, sys, random
from pathlib import Path
from datetime import timedelta

# Keep this module importable by unit tests without invoking an adapter.
# The CLI still requires the same three positional arguments when executed.
engine = sys.argv[1] if len(sys.argv) > 1 else "smart_odds"
input_path = sys.argv[2] if len(sys.argv) > 2 else None
output_path = sys.argv[3] if len(sys.argv) > 3 else None
if input_path and Path(input_path).is_file():
    payload = json.loads(Path(input_path).read_text())
else:
    payload = {"rows": [], "split": 0}
rows = payload["rows"]
split = int(payload["split"])
train, test = rows[:split], rows[split:]
forecast_rows = payload.get("forecastRows", rows)
forecast_split = int(payload.get("forecastSplit", split))
forecast_train, forecast_test = forecast_rows[:forecast_split], forecast_rows[forecast_split:]
OUT = Path(output_path) if output_path else Path("/tmp/qba-adapter-not-run.json")

def ledger_context(row):
    kickoff=row.get("kickoff","")
    if hasattr(kickoff,"isoformat"): kickoff=kickoff.isoformat()
    kickoff=str(kickoff)
    try:
        from datetime import datetime, timezone
        dt=datetime.fromisoformat(kickoff.replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
        day=dt.astimezone(timezone.utc).date().isoformat()
    except Exception:
        day="unknown"
    competition=str(row.get("league") or "unknown").strip() or "unknown"
    return {"competition":competition,"gameDayUtc":day,
            "cluster":competition.lower()+"|"+day,"kickoff":kickoff}

def _ledger_summary(ledger):
    stake=sum(float(x.get("stake",0) or 0) for x in ledger)
    pnl=sum(float(x.get("net_pnl",x.get("profit",0)) or 0) for x in ledger)
    wins=sum(bool(x.get("won",x.get("win",False))) for x in ledger)
    return {"bets":len(ledger),"wins":wins,"hitRate":wins/len(ledger) if ledger else None,
            "stakedUnits":stake,"profitUnits":pnl,"roi":pnl/stake if stake else None}

def _ledger_breakdowns(ledger):
    def grouped(field):
        groups={}
        for item in ledger:
            key=str(item.get(field) or "unknown")
            groups.setdefault(key,[]).append(item)
        return {key:_ledger_summary(value) for key,value in sorted(groups.items())}
    def parse_utc(item):
        raw=str(item.get("kickoff") or "")
        try:
            from datetime import datetime, timezone
            dt=datetime.fromisoformat(raw.replace("Z","+00:00"))
            if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None
    def utc_sort_key(item):
        dt=parse_utc(item)
        return dt.timestamp() if dt is not None else float("inf")
    ordered=sorted(ledger,key=utc_sort_key)
    windows={}
    if ordered:
        for i in range(4):
            lo=i*len(ordered)//4
            hi=(i+1)*len(ordered)//4
            part=ordered[lo:hi]
            if part:
                start=parse_utc(part[0])
                end=parse_utc(part[-1])
                windows["Q"+str(i+1)]={"start":start.isoformat() if start else None,
                    "end":end.isoformat() if end else None,**_ledger_summary(part)}
    return {"byCompetition":grouped("competition"),"byGameDayUtc":grouped("gameDayUtc"),
            "chronologicalQuartiles":windows}

def metrics_from_ledger(ledger):
    summary=_ledger_summary(ledger)
    peak=100.0; bank=100.0; dd=0.0
    for x in ledger:
        bank += float(x.get("net_pnl",x.get("profit",0)) or 0)
        peak=max(peak,bank); dd=max(dd,peak-bank)
    ci=None
    if len(ledger)>=2:
        rng=random.Random(7319); samples=[]
        for _ in range(2000):
            sample=[ledger[rng.randrange(len(ledger))] for _ in ledger]
            sample_stake=sum(float(x.get("stake",0) or 0) for x in sample)
            sample_pnl=sum(float(x.get("net_pnl",x.get("profit",0)) or 0) for x in sample)
            if sample_stake:samples.append(sample_pnl/sample_stake)
        samples.sort()
        if samples:ci={"low":samples[int(.025*(len(samples)-1))],"high":samples[int(.975*(len(samples)-1))]}
    return {**summary,"bootstrap95":ci,"clusterBootstrap95":cluster_bootstrap_ci(ledger),
            "maxDrawdownUnits":dd,"endingBankroll":100+summary["profitUnits"],
            "breakdowns":_ledger_breakdowns(ledger)}

def run_backtestbuddy(part, name):
    import pandas as pd
    import backtestbuddy as btb
    if not part:return {"bets":0,"profitUnits":0,"roi":None,"hitRate":None}
    frame=pd.DataFrame([{
        "date":r["kickoff"],"odds_home":r["odds"]["home"],"odds_draw":r["odds"]["draw"],"odds_away":r["odds"]["away"],
        "winner":{"home":0,"draw":1,"away":2}[r["actual"]],
        "prob_home":r["p"]["home"],"prob_draw":r["p"]["draw"],"prob_away":r["p"]["away"],
        "prediction":max(range(3),key=lambda i:[r["p"]["home"],r["p"]["draw"],r["p"]["away"]][i])
    } for r in part])
    bt=btb.PredictionBacktest(data=frame,odds_columns=["odds_home","odds_draw","odds_away"],
        outcome_column="winner",date_column="date",prediction_column="prediction",
        model_prob_columns=["prob_home","prob_draw","prob_away"],strategy=btb.FixedStake(amount=1.0),
        initial_bankroll=100.0,odds_haircut=0.005)
    bt.run()
    detail=bt.get_detailed_results()
    ledger=[]
    for _,r in detail.iterrows():
        if float(r.get("bt_stake",0) or 0)<=0:continue
        gross=float(r.get("bt_profit",0) or 0)
        commission=max(0.0,gross)*0.02
        source=part[int(_) ] if isinstance(_,int) and 0<=int(_)<len(part) else {}
        ledger.append({"stake":float(r["bt_stake"]),"profit":gross-commission,"won":bool(r["bt_win"]),**ledger_context(source)})
    m=metrics_from_ledger(ledger)
    m["library"]="BacktestBuddy"
    m["libraryVersion"]=getattr(btb,"__version__","unknown")
    m["costsApplied"]="50 bps odds haircut inside library; 2% commission applied to positive net market winnings per single selection"
    return m

def run_betting_backtester(part, name):
    from betting_backtester.backtester import Backtester, BetOrder, Side
    from betting_backtester.models import Selection, SelectionOdds, OddsSnapshot, OddsAvailable, MatchResult, MatchSettled
    from betting_backtester.commission import NetWinningsCommission
    if not part:return {"bets":0,"profitUnits":0,"roi":None,"hitRate":None}
    by_id={}; events=[]
    class Source:
        def events(self):
            return iter(sorted(events,key=lambda e:(e.timestamp,0 if isinstance(e,MatchSettled) else 1,(e.result.match_id if isinstance(e,MatchSettled) else e.snapshot.match_id))))
    class ValueStrategy:
        def on_odds(self,snapshot,portfolio):
            p=by_id[snapshot.match_id]["p"]
            mapping=[(Selection.HOME,snapshot.home.back_price,p["home"]),
                     (Selection.DRAW,snapshot.draw.back_price,p["draw"]),
                     (Selection.AWAY,snapshot.away.back_price,p["away"])]
            best=max(mapping,key=lambda x:x[2]*x[1]-1)
            if best[2]*best[1]-1 < .02 or portfolio.available_bankroll < 1:
                return []
            return [BetOrder(match_id=snapshot.match_id,selection=best[0],side=Side.BACK,price=best[1],stake=1.0)]
        def on_settled(self,result,portfolio):
            return None
    for i,r in enumerate(part):
        mid=f"qba-{name}-{i}"
        by_id[mid]=r
        kickoff=__import__("datetime").datetime.fromisoformat(r["kickoff"].replace("Z","+00:00"))
        odds={k:float(r["odds"][k])*(1-.005) for k in ("home","draw","away")}
        quote_timestamp=__import__('datetime').datetime.fromisoformat(r['quote_timestamp'].replace('Z','+00:00'))
        if quote_timestamp.tzinfo is None or quote_timestamp >= kickoff:
            raise ValueError('BettingBacktester requires a verified timezone-aware pre-kickoff quote timestamp.')
        snap=OddsSnapshot(match_id=mid,timestamp=quote_timestamp,
            home=SelectionOdds(back_price=odds["home"],lay_price=odds["home"]),
            draw=SelectionOdds(back_price=odds["draw"],lay_price=odds["draw"]),
            away=SelectionOdds(back_price=odds["away"],lay_price=odds["away"]))
        events.append(OddsAvailable(snapshot=snap))
        outcome=r["actual"]
        hg,ag={"home":(1,0),"draw":(1,1),"away":(0,1)}[outcome]
        events.append(MatchSettled(result=MatchResult(match_id=mid,timestamp=kickoff+timedelta(hours=2),home_goals=hg,away_goals=ag)))
    raw=Backtester(event_source=Source(),strategy=ValueStrategy(),commission_model=NetWinningsCommission(rate=.02),
                   starting_bankroll=100.0,seed=0).run()
    ledger=[{"stake":x.stake,"net_pnl":x.net_pnl,"won":x.net_pnl>0,**ledger_context(by_id.get(x.match_id,{}))} for x in raw.ledger]
    m=metrics_from_ledger(ledger)
    m["rejectedOrders"]=len(raw.rejections)
    m["library"]="betting-backtester"
    m["libraryVersion"]="pinned-source"
    m["costsApplied"]="50 bps haircut in odds snapshot; 2% commission per market"
    return m

def run_oddsquant(part, name):
    from app.quant.odds import expected_value, probability_edge
    from app.signals.policy import MINIMUM_VALUE_EXPECTED_VALUE, MINIMUM_VALUE_EDGE
    ledger=[]
    for r in part:
        eligible=[]
        for outcome in ("home","draw","away"):
            adjusted_odds=float(r["odds"][outcome])*(1-.005)
            if adjusted_odds<=1.0:continue
            ev=expected_value(float(r["p"][outcome]),adjusted_odds)
            edge=probability_edge(float(r["p"][outcome]),float(r["market_p"][outcome]))
            if ev>=MINIMUM_VALUE_EXPECTED_VALUE and edge>=MINIMUM_VALUE_EDGE:
                eligible.append((ev,outcome,adjusted_odds))
        if not eligible:continue
        _,chosen,odds=max(eligible,key=lambda x:x[0])
        if chosen==r["actual"]:
            gross=odds-1.0
            pnl=gross-gross*.02
            won=True
        else:
            pnl=-1.0
            won=False
        ledger.append({"stake":1.0,"profit":pnl,"won":won,**ledger_context(r)})
    m=metrics_from_ledger(ledger)
    from importlib.metadata import version
    m["library"]="OddsQuant"
    m["libraryVersion"]=version("oddsquant")
    m["costsApplied"]="50 bps odds haircut; 2% commission on positive winnings; one selection per event"
    m["sourcePolicyThresholds"]={"minimumExpectedValue":MINIMUM_VALUE_EXPECTED_VALUE,"minimumProbabilityEdge":MINIMUM_VALUE_EDGE}
    m["policyLimitations"]="Core EV/edge thresholds only. Full signal classifier not used because per-team sample, model calibration, and live freshness inputs are not present in the joined historical CSV."
    return m

def run_quantbet(part, name, profile_name, probability_source="FootInsights pre-kickoff probability vector"):
    from quantbet.strategy import SAFE, VALUE, expected_value, dedupe_by_match
    profile={"safe":SAFE,"value":VALUE}[profile_name]
    ledger=[]; bankroll=100.0
    for i,r in enumerate(part):
        candidates=[]
        for outcome in ("home","draw","away"):
            odds=float(r["odds"][outcome])*(1-.005)
            if odds<=1.0:continue
            prob=float(r["p"][outcome])
            if not profile.accepts(prob,odds):continue
            candidates.append({"fixture_id":f"{name}-{i}","match":f'{r["home_raw"]} — {r["away_raw"]}',
                               "outcome":outcome,"ev":expected_value(prob,odds),"prob":prob,"odds":odds})
        unique=dedupe_by_match(candidates)
        if not unique:continue
        chosen=max(unique,key=lambda x:x["prob"] if profile.sort_key=="prob" else x["ev"])
        stake=bankroll*profile.stake_fraction(chosen["prob"],chosen["odds"])
        if stake<=0:continue
        if chosen["outcome"]==r["actual"]:
            gross=stake*(chosen["odds"]-1.0)
            pnl=gross-gross*.02
            won=True
        else:
            pnl=-stake
            won=False
        ledger.append({"stake":stake,"profit":pnl,"won":won,**ledger_context(r)})
        bankroll+=pnl
    m=metrics_from_ledger(ledger)
    m["library"]="QuantBet"
    m["libraryVersion"]="pinned-source"
    m["profile"]=profile_name
    m["staking"]="Native fractional Kelly; profile hard cap applied to current bankroll"
    m["costsApplied"]="50 bps odds haircut; 2% commission on positive winnings"
    m["probabilitySource"]=probability_source
    m["modelInputLimitation"]=("Native QuantBet SuperSoccerNet probabilities trained on the repository's historical dataset." if probability_source=="QuantBet native SuperSoccerNet" else "Uses FootInsights pre-kickoff probabilities as input; this SAFE/VALUE replay does not run QuantBet's neural model.")
    m["sourceCaveat"]="QuantBet's published negative paper-trading result is preserved; this adapter is not a claim that the source model is profitable."
    return m

def cluster_bootstrap_ci(ledger, samples=2000):
    """Resample whole league-day clusters, preserving within-day dependence."""
    groups={}
    for item in ledger:
        key=str(item.get("cluster") or "unknown")
        groups.setdefault(key,[]).append(item)
    if len(groups)<2:
        return {"low":None,"high":None,"clusters":len(groups),"method":"league-day cluster bootstrap unavailable: fewer than two clusters"}
    keys=list(groups); rng=random.Random(18473); values=[]
    for _ in range(samples):
        chosen=[keys[rng.randrange(len(keys))] for _ in keys]
        sample=[row for key in chosen for row in groups[key]]
        stake=sum(float(x.get("stake",0) or 0) for x in sample)
        pnl=sum(float(x.get("net_pnl",x.get("profit",0)) or 0) for x in sample)
        if stake: values.append(pnl/stake)
    values.sort()
    return {"low":values[int(.025*(len(values)-1))],"high":values[int(.975*(len(values)-1))],"clusters":len(groups),"samples":samples,"method":"league + UTC kickoff date cluster bootstrap"}

def profitability_research_gate(validation_metrics, test_metrics, independent_roi_datasets=1):
    """Apply the same chronological train/holdout discipline as the QBA coordinator.

    A positive untouched-test ROI cannot override a strategy that was unprofitable
    on the chronological validation window used to select its threshold.
    """
    validation_roi = (validation_metrics or {}).get("selectedMetrics", {}).get("roi")
    test_bets = int((test_metrics or {}).get("bets", 0) or 0)
    test_roi = (test_metrics or {}).get("roi")
    raw_drawdown = (test_metrics or {}).get("maxDrawdownUnits")
    drawdown = float(raw_drawdown) if raw_drawdown is not None else None
    cluster_ci = (test_metrics or {}).get("clusterBootstrap95") or {}
    reasons = []
    advisory = []
    status = "insufficient_sample" if test_bets < 30 else "exploratory"

    if test_bets < 30:
        reasons.append("fewer than 30 untouched test bets; retain as an experiment and collect more data")

    if test_bets >= 100:
        stage2_checks = [
            (validation_roi is not None and validation_roi > 0, "chronological validation ROI is not positive"),
            (test_roi is not None and test_roi > 0, "untouched chronological test ROI is not positive"),
            (drawdown is not None and drawdown <= 50, "maximum drawdown is missing or exceeds 50% of the 100-unit reference bankroll"),
        ]
        failed = [message for passed, message in stage2_checks if not passed]
        if not failed:
            status = "promising_paper_candidate"
        else:
            advisory.extend(failed)

    if test_bets >= 500:
        final_checks = [
            (validation_roi is not None and validation_roi > 0, "chronological validation ROI is not positive"),
            (test_roi is not None and test_roi > 0, "untouched chronological test ROI is not positive"),
            (cluster_ci.get("low") is not None and cluster_ci.get("low") > 0,
             "league-day cluster-bootstrap 95% lower bound is not above zero"),
            (drawdown is not None and drawdown <= 25, "maximum drawdown is missing or exceeds 25% of the 100-unit reference bankroll"),
        ]
        failed = [message for passed, message in final_checks if not passed]
        if not failed:
            status = "candidate_for_manual_paper_review"
        else:
            advisory.extend(failed)

    if independent_roi_datasets < 2:
        advisory.append("replication on a second independent timestamp-verified ROI dataset or forward paper period is recommended")

    return {
        "eligible": status == "candidate_for_manual_paper_review",
        "status": status,
        "reasons": reasons,
        "advisory": list(dict.fromkeys(advisory)),
        "sampleBets": test_bets,
        "validationRoi": validation_roi,
        "testRoi": test_roi,
        "drawdownPctOfReferenceBank": round(drawdown, 4) if drawdown is not None else None,
        "clusterBootstrap95": cluster_ci or None,
        "uncertaintyMethod": "league + UTC kickoff date cluster bootstrap" if cluster_ci else None,
        "independentRoiDatasets": independent_roi_datasets,
        "policy": "Stage 2 requires positive chronological validation and untouched-test ROI. Stage 3 additionally requires a positive league-day cluster-bootstrap lower bound. Paper research only; no automatic Shield unlock or real-money execution."
    }


def run_forecasting_calibration(train_rows, test_rows):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import log_loss
    from bip.train.calibration import calibrate, select_calibrator
    from bip.train.walkforward import WalkForwardSplitter
    from bip.train.backtest import simulate_pick, EDGE_THRESHOLD_PCT, SLIPPAGE_PCT

    index={"home":0,"draw":1,"away":2}
    keys=("home","draw","away")
    def matrix(rows):
        X=np.asarray([[float(r["p"][k]) for k in keys] for r in rows],dtype=float)
        y=np.asarray([index[r["actual"]] for r in rows],dtype=int)
        return X,y
    def full_probabilities(model,X):
        raw=model.predict_proba(X)
        out=np.zeros((len(X),3),dtype=float)
        for j,c in enumerate(model.classes_):
            out[:,int(c)]=raw[:,j]
        return out
    def score(rows,probabilities,phase,edge_threshold=0.0):
        ledger=[]
        for r,p in zip(rows,probabilities):
            odds=np.asarray([float(r["odds"][k])*(1-.005) for k in keys],dtype=float)
            expected_values=np.asarray(p,dtype=float)*odds-1.0
            chosen=int(np.argmax(expected_values))
            if float(expected_values[chosen]) < edge_threshold:continue
            won=chosen==index[r["actual"]]
            gross=(odds[chosen]-1.0) if won else -1.0
            pnl=gross-(max(0.0,gross)*.02)
            # Use the same normalized UTC league-day key as every other engine.
            # Do not rebuild the cluster from the raw kickoff string: local offsets
            # can put the same UTC match day into a different calendar date.
            ledger.append({"stake":1.0,"profit":pnl,"won":won,**ledger_context(r)})
        m=metrics_from_ledger(ledger)
        m["clusterBootstrap95"]=cluster_bootstrap_ci(ledger)
        m["edgeThreshold"]=edge_threshold
        if rows:
            labels=np.asarray([index[r["actual"]] for r in rows],dtype=int)
            onehot=np.eye(3)[labels]
            m["brierScore"]=float(np.mean(np.sum((probabilities-onehot)**2,axis=1)))
            m["logLoss"]=float(log_loss(labels,probabilities,labels=[0,1,2]))
        m["probabilityRows"]=len(rows)
        m["phase"]=phase
        return m

    X_train,y_train=matrix(train_rows)
    X_test,y_test=matrix(test_rows)
    dates=[__import__("datetime").datetime.fromisoformat(r["kickoff"].replace("Z","+00:00")) for r in train_rows]
    unique_dates=sorted(set(dates))
    date_to_group={value:i for i,value in enumerate(unique_dates)}
    group_ids=np.asarray([date_to_group[value] for value in dates],dtype=int)
    splitter=WalkForwardSplitter(n_splits=5)
    oof_rows=[];oof_probs=[];fold_count=0;fold_failures=[]
    # Split unique kickoff groups, then map back to every fixture. Simultaneous matches
    # must stay in the same fold; otherwise a row-wise split could separate equal timestamps.
    for fold,train_groups,valid_groups in splitter.split(np.zeros((len(unique_dates),1)),np.asarray(unique_dates,dtype=object)):
        train_idx=np.flatnonzero(np.isin(group_ids,train_groups))
        valid_idx=np.flatnonzero(np.isin(group_ids,valid_groups))
        fit_n=int(len(train_idx)*.7)
        fit_idx=train_idx[:fit_n];cal_idx=train_idx[fit_n:]
        if len(cal_idx)<25 or len(np.unique(y_train[fit_idx]))<3 or len(np.unique(y_train[cal_idx]))<3:
            fold_failures.append({"fold":int(fold),"reason":"insufficient three-class coverage in fit/calibration window"})
            continue
        try:
            base=LogisticRegression(max_iter=2000,random_state=42)
            base.fit(X_train[fit_idx],y_train[fit_idx])
            calibrated=calibrate(base,X_train[cal_idx],y_train[cal_idx])
            probs=full_probabilities(calibrated,X_train[valid_idx])
            oof_rows.extend([train_rows[int(i)] for i in valid_idx])
            oof_probs.extend(probs.tolist())
            fold_count+=1
        except Exception as exc:
            fold_failures.append({"fold":int(fold),"reason":str(exc)[:240]})
    if not oof_rows:
        raise RuntimeError("No valid leakage-safe walk-forward folds for the calibration adapter.")
    train_metrics=score(oof_rows,np.asarray(oof_probs,dtype=float),"walk_forward_out_of_fold")
    fit_n=int(len(train_rows)*.7)
    X_fit,y_fit=X_train[:fit_n],y_train[:fit_n]
    X_cal,y_cal=X_train[fit_n:],y_train[fit_n:]
    if len(np.unique(y_fit))<3 or len(np.unique(y_cal))<3:
        raise RuntimeError("Final fit/calibration window does not contain all three outcomes.")
    final_base=LogisticRegression(max_iter=2000,random_state=42)
    final_base.fit(X_fit,y_fit)
    final_calibrated=calibrate(final_base,X_cal,y_cal)
    test_probs=full_probabilities(final_calibrated,X_test)
    test_metrics=score(test_rows,test_probs,"chronological_holdout")

    # Separate outcome model trained only on chronological training fixtures.
    # It learns calibrated outcome probabilities from pre-kickoff model, market,
    # and price features; the strategy layer then evaluates net expected value.
    # The untouched chronological test set is never used for fitting or threshold tuning.
    def profit_features(rows):
        matrix=[]
        for r in rows:
            model_p=[float(r["p"][k]) for k in keys]
            market_p=[float(r["market_p"][k]) for k in keys]
            adjusted_odds=[float(r["odds"][k])*(1-.005) for k in keys]
            edge=[model_p[i]*adjusted_odds[i]-1.0 for i in range(3)]
            matrix.append(model_p+market_p+adjusted_odds+edge)
        return np.asarray(matrix,dtype=float)

    profit_model_result={"status":"not_trained","reason":None}
    if len(train_rows)>=150 and len(np.unique(y_train))==3 and len(test_rows)>0:
        try:
            from sklearn.pipeline import make_pipeline
            from sklearn.preprocessing import StandardScaler
            model_template=lambda:make_pipeline(
                StandardScaler(),
                LogisticRegression(C=0.1,max_iter=3000,random_state=42)
            )
            val_cut=int(len(train_rows)*.8)
            validation_metrics=None
            if val_cut>=100 and len(np.unique(y_train[:val_cut]))==3 and len(np.unique(y_train[val_cut:]))==3:
                validation_model=model_template()
                validation_model.fit(profit_features(train_rows[:val_cut]),y_train[:val_cut])
                raw_val=validation_model.predict_proba(profit_features(train_rows[val_cut:]))
                val_probs=np.zeros((len(train_rows)-val_cut,3),dtype=float)
                for j,klass in enumerate(validation_model.named_steps["logisticregression"].classes_):
                    val_probs[:,int(klass)]=raw_val[:,j]
                validation_rows=train_rows[val_cut:]
                threshold_candidates=[0.0,0.01,0.02,0.03,0.05]
                threshold_trials=[{"threshold":threshold,
                    "metrics":score(validation_rows,val_probs,"chronological_validation",threshold)}
                    for threshold in threshold_candidates]
                viable=[trial for trial in threshold_trials if int(trial["metrics"].get("bets",0) or 0)>=20]
                chosen_trial=max(viable,key=lambda trial:(trial["metrics"].get("roi") if trial["metrics"].get("roi") is not None else -float("inf"),
                                                          -trial["threshold"])) if viable else threshold_trials[0]
                selected_edge_threshold=chosen_trial["threshold"]
                validation_metrics={"selectedThreshold":selected_edge_threshold,
                    "selectionRule":"highest validation net ROI among thresholds with at least 20 bets; ties prefer the lower threshold",
                    "thresholdTrials":threshold_trials,"selectedMetrics":chosen_trial["metrics"]}
            else:
                selected_edge_threshold=0.0
                validation_metrics={"selectedThreshold":0.0,
                    "selectionRule":"no valid three-class validation window; use zero positive-EV floor for exploratory evaluation",
                    "thresholdTrials":[]}
            profit_model=model_template()
            profit_model.fit(profit_features(train_rows),y_train)
            raw_profit_probs=profit_model.predict_proba(profit_features(test_rows))
            profit_probs=np.zeros((len(test_rows),3),dtype=float)
            fitted_classes=profit_model.named_steps["logisticregression"].classes_
            for j,klass in enumerate(fitted_classes):
                profit_probs[:,int(klass)]=raw_profit_probs[:,j]
            profit_model_metrics=score(test_rows,profit_probs,"untouched_chronological_holdout",selected_edge_threshold)
            independent_roi_datasets=1
            profit_gate=profitability_research_gate(
                validation_metrics,
                profit_model_metrics,
                independent_roi_datasets=independent_roi_datasets,
            )
            research_status=profit_gate["status"]
            gate_reasons=profit_gate["reasons"]
            advisory=profit_gate["advisory"]
            profit_model_result={
                "status":"trained_and_tested",
                "researchStatus":research_status,
                "model":"StandardScaler + regularized multiclass LogisticRegression (C=0.1)",
                "trainingRows":len(train_rows),
                "testRows":len(test_rows),
                "featureSet":["FootInsights home/draw/away probabilities",
                              "TipsAudit fair market home/draw/away probabilities",
                              "verified Pinnacle home/draw/away odds after 50 bps haircut",
                              "three model-probability x adjusted-odds expected-value features"],
                "target":"settled 1X2 outcome; not direct future-profit labels",
                "selectionPolicy":"select the highest expected-value outcome when model probability x adjusted odds - 1 meets the edge threshold selected on chronological validation from 0%, 1%, 2%, 3%, 5%; minimum 20 validation bets per candidate; if validation is unavailable, use 0% for exploratory evaluation; one selection per event; 2% commission on positive winnings",
                "selectedEdgeThreshold":selected_edge_threshold,
                "validation":validation_metrics,
                "test":profit_model_metrics,
                "fitScope":"training partition only; no test fitting, no test threshold search",
                "independentRoiDatasets":independent_roi_datasets,
                "promotionGate":profit_gate
            }
        except Exception as exc:
            profit_model_result={"status":"training_failed","reason":str(exc)[:400]}
    else:
        profit_model_result={"status":"insufficient_training_coverage",
            "trainingRows":len(train_rows),"testRows":len(test_rows),
            "reason":"Need at least 150 training rows, all three outcomes in the training partition, and a non-empty chronological test partition."}

    return {
        "profitabilityModel":profit_model_result,
        "library":"sports-forecasting-platform",
        "libraryVersion":"pinned-source",
        "nativeModules":["bip.train.calibration.calibrate","bip.train.walkforward.WalkForwardSplitter","bip.train.backtest.simulate_pick"],
        "calibrationMethod":select_calibrator(len(y_cal)).value,
        "calibrationSamples":int(len(y_cal)),
        "walkForwardFoldsPassed":fold_count,
        "walkForwardFoldFailures":fold_failures,
        "baseModel":"CPU LogisticRegression meta-calibrator on three external pre-kickoff probability features",
        "modelInputLimitation":"The platform's full XGBoost/CatBoost/LightGBM feature pipeline is not trained. This adapter calibrates FootInsights' existing 1X2 probability vector; it is not an independent forecast.",
        "costsApplied":"QBA-normalized 50 bps odds haircut and 2% commission on positive winnings. The source's 1.5% SLIPPAGE_PCT default is reported but overridden for cross-engine comparability.",
        "sourceDefaultSlippagePct":SLIPPAGE_PCT,
        "selectionThreshold":EDGE_THRESHOLD_PCT,
        "train":train_metrics,
        "test":test_metrics
    }


def run_quantbet_neural(train_rows, test_rows):
    """Train QuantBet's native PyTorch model on its pinned pre-2026 dataset,
    then score only later QBA fixtures using leak-safe historical team form."""
    import tempfile
    from datetime import timedelta
    import pandas as pd
    import torch
    from quantbet.config import TRAINING_CSV
    from quantbet.epl import canon, features
    from quantbet.features import make_continuous
    from quantbet.model import Mappings, load_model, predict_proba
    from quantbet.train import train as train_model

    torch.set_num_threads(max(1, min(2, torch.get_num_threads())))
    source_df = pd.read_csv(TRAINING_CSV)
    source_df["date"] = pd.to_datetime(source_df["date"], utc=True)
    training_end = source_df["date"].max().to_pydatetime()

    def map_league(value):
        s = str(value or "").lower()
        if "champions league" in s or "uefa cl" in s or s.strip() in ("ucl", "cl"):
            return 2
        if "europa league" in s or "uefa el" in s or s.strip() in ("uel", "el"):
            return 3
        if "super lig" in s or "süper lig" in s or "turkey" in s or "türkiye" in s:
            return 203
        if ("brazil" in s or "brasil" in s) and "serie a" in s:
            return 71
        if "premier league" in s or s.strip() in ("epl", "england premier league"):
            return 39
        return None

    with tempfile.TemporaryDirectory(prefix="qba-quantbet-model-") as temp:
        weights = Path(temp) / "weights.pth"
        mappings_path = Path(temp) / "mappings.json"
        training_report = train_model(csv_path=TRAINING_CSV, model_path=weights,
                                      mappings_path=mappings_path, variant="full")
        mappings = Mappings.load(mappings_path)
        net = load_model(weights, mappings)

        # Resolve external fixture team labels against the model's exact vocabulary.
        # Ambiguous normalized labels are deliberately rejected rather than guessed.
        import re, unicodedata
        def team_key(value):
            value = unicodedata.normalize("NFKD", str(value or "").lower())
            value = "".join(ch for ch in value if not unicodedata.combining(ch))
            value = re.sub(r"\b(fc|afc|cf|sc|club|football club)\b", " ", value)
            return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())
        lookup = {}
        ambiguous = set()
        for name in mappings.teams:
            if name == "<UNK>":
                continue
            key = team_key(name)
            if key in lookup and lookup[key] != name:
                ambiguous.add(key)
            else:
                lookup[key] = name
        for key in ambiguous:
            lookup.pop(key, None)
        def resolve_team(value):
            key = team_key(canon(str(value or "")))
            return lookup.get(key)

        history_by_league = {}
        for league_id, group in source_df.sort_values("date").groupby("league_id"):
            history = []
            for row in group.itertuples():
                home_name = resolve_team(row.home_team)
                away_name = resolve_team(row.away_team)
                if not home_name or not away_name:
                    continue
                history.append((row.date.to_pydatetime(), home_name, away_name,
                                int(row.home_goals), int(row.away_goals)))
            history_by_league[int(league_id)] = history

        def score_rows(rows):
            scored, rejected = [], {}
            for row in rows:
                kickoff = __import__("datetime").datetime.fromisoformat(
                    row["kickoff"].replace("Z", "+00:00")
                )
                if kickoff <= training_end + timedelta(hours=36):
                    rejected["not_after_training_cutoff"] = rejected.get("not_after_training_cutoff", 0) + 1
                    continue
                league_id = map_league(row.get("league"))
                if league_id is None or league_id not in mappings.leagues:
                    rejected["unsupported_competition"] = rejected.get("unsupported_competition", 0) + 1
                    continue
                home, away = resolve_team(row.get("home_raw", "")), resolve_team(row.get("away_raw", ""))
                if not mappings.supported(home) or not mappings.supported(away):
                    rejected["unsupported_team"] = rejected.get("unsupported_team", 0) + 1
                    continue
                feature = features(history_by_league.get(league_id, []), home, away,
                                   kickoff - timedelta(hours=36))
                if not feature["home_history"] or not feature["away_history"]:
                    rejected["missing_pre_match_history"] = rejected.get("missing_pre_match_history", 0) + 1
                    continue
                h_idx, a_idx = mappings.teams[home], mappings.teams[away]
                l_idx = mappings.leagues[league_id]
                cont = make_continuous(*feature["raw"], mappings.scaler_mean, mappings.scaler_scale)
                probabilities = predict_proba(net, mappings, h_idx, a_idx, l_idx,
                                               feature["seq"], cont)
                item = dict(row)
                item["p"] = dict(zip(("home", "draw", "away"), [float(x) for x in probabilities]))
                item["fixtureKey"] = row["home"] + "|" + row["away"] + "|" + kickoff.isoformat()
                scored.append(item)
            return scored, rejected

        scored_train, rejected_train = score_rows(train_rows)
        scored_test, rejected_test = score_rows(test_rows)
        def forecast_only_metrics(items):
            def quality(part):
                if not part:return {"n":0,"hit_rate":None,"brier":None,"log_loss":None,"roi":None}
                brier_score=0.0; loss=0.0; hits=0
                for item in part:
                    p=item["p"]; actual=item["actual"]
                    brier_score += sum((p[k]-(1.0 if k==actual else 0.0))**2 for k in ("home","draw","away"))
                    loss -= math.log(max(1e-12,min(1-1e-12,p[actual])))
                    hits += max(p,key=p.get)==actual
                return {"n":len(part),"hit_rate":hits/len(part),"brier":brier_score/len(part),
                        "log_loss":loss/len(part),"roi":None}
            if not items:return {**quality(items),"breakdowns":{"byCompetition":{},"byGameDayUtc":{},"chronologicalQuartiles":{}}}
            by_comp={};by_day={}
            for item in items:
                meta=ledger_context(item)
                by_comp.setdefault(meta["competition"],[]).append(item)
                by_day.setdefault(meta["gameDayUtc"],[]).append(item)
            ordered=sorted(items,key=lambda x:str(x.get("kickoff") or ""))
            quartiles={}
            for i in range(4):
                part=ordered[i*len(ordered)//4:(i+1)*len(ordered)//4]
                if part:quartiles["Q"+str(i+1)]={"start":part[0].get("kickoff"),"end":part[-1].get("kickoff"),**quality(part)}
            return {**quality(items),"breakdowns":{
                "byCompetition":{k:quality(v) for k,v in sorted(by_comp.items())},
                "byGameDayUtc":{k:quality(v) for k,v in sorted(by_day.items())},
                "chronologicalQuartiles":quartiles}}
        # QuantBet SAFE/VALUE remain strategy overlays and require verified prices.
        # With forecast-only rows, score the native neural probabilities but do not
        # invent prices or report a synthetic betting ROI.
        profiles = {}
        if all("odds" in x for x in scored_train+scored_test):
            for profile in ("safe", "value"):
                profiles[profile] = {
                    "train": run_quantbet(scored_train, "train", profile, probability_source="QuantBet native SuperSoccerNet"),
                    "test": run_quantbet(scored_test, "test", profile, probability_source="QuantBet native SuperSoccerNet"),
                }
            primary = profiles["safe"]
            train_metrics, test_metrics = primary["train"], primary["test"]
        else:
            train_metrics = forecast_only_metrics(scored_train)
            test_metrics = forecast_only_metrics(scored_test)
        return {
            "engine": "quantbet_neural",
            "status": "executed" if scored_train or scored_test else "no_supported_fixtures",
            "library": "QuantBet SuperSoccerNet",
            "libraryVersion": "pinned-source",
            "modelArchitecture": "team/league embeddings + LSTM last-five sequence + continuous form/goal-difference + calibrated MLP",
            "modelVariant": "full",
            "trainingDataset": str(TRAINING_CSV),
            "trainingRows": int(len(source_df)),
            "trainingDateRange": [source_df["date"].min().isoformat(), source_df["date"].max().isoformat()],
            "trainingModelHoldout": training_report,
            "qbaFixtureCutoff": (training_end + timedelta(hours=36)).isoformat(),
            "qbaScoredFixtures": {"train": len(scored_train), "test": len(scored_test)},
            "rejectedFixtures": {"train": rejected_train, "test": rejected_test},
            "profiles": profiles,
            "evaluationMode": "native probability quality only; strategy overlays require timestamped executable odds" if not profiles else "native probability and SAFE/VALUE strategy replay",
            "predictions": {
                "train": [{"fixtureKey": r["fixtureKey"], "kickoff": r["kickoff"], "probabilities": r["p"]} for r in scored_train],
                "test": [{"fixtureKey": r["fixtureKey"], "kickoff": r["kickoff"], "probabilities": r["p"]} for r in scored_test],
            },
            "train": train_metrics,
            "test": test_metrics,
            "sourceDataset": "QuantBet's pinned historical match CSV for model training; QBA post-training fixtures for chronological paper evaluation",
            "selection": "Native SuperSoccerNet probabilities; native SAFE/VALUE filters and fractional-Kelly staking; one selection per event; 50 bps odds haircut and 2% commission",
            "leakageControls": "Only fixtures after the final training-data timestamp plus 36 hours are scored; team form uses only same-competition results available 36 hours before kickoff; unsupported teams/leagues abstain.",
            "limitations": "Model training uses the source repository's historical dataset. Only QBA fixtures in competitions and teams represented in the model vocabulary can be scored; this is not evidence of profitability."
        }

def main():
    if engine=="quantbet_neural":
        result=run_quantbet_neural(forecast_train,forecast_test)
    elif engine=="forecasting_calibration":
        result=run_forecasting_calibration(train,test)
        result.update({"engine":engine,"status":"executed",
            "sourceDataset":"FootInsights pre-kickoff 1X2 probabilities joined to exact-hash-verified TipsAudit Pinnacle pin_open 1X2 prices/results",
            "selection":"Leakage-safe walk-forward calibration on training data; untouched chronological holdout; one selection per event; paper only"})
    else:
        runner={"backtestbuddy":run_backtestbuddy,"betting_backtester":run_betting_backtester,"smart_odds":run_oddsquant,"quantbet_safe":lambda part,name:run_quantbet(part,name,"safe"),"quantbet_value":lambda part,name:run_quantbet(part,name,"value")}[engine]
        result={"engine":engine,"status":"executed","train":runner(train,"train"),"test":runner(test,"test"),
                "sourceDataset":"FootInsights pre-kickoff 1X2 probabilities joined to exact-hash-verified TipsAudit Pinnacle pin_open 1X2 prices/results",
                "selection":"One bet per match maximum; train/test chronologically separated; paper only"}
    if engine=="betting_backtester":
        result["resultEncoding"]="Minimal synthetic score tuples encode only the already verified 1X2 outcome for the event contract; they are not actual match scores."
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":main()
