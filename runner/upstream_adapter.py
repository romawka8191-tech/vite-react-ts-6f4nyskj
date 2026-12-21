#!/usr/bin/env python3
"""Thin adapters that exercise licensed upstream backtest libraries on QBA fixtures."""
import json, math, sys, random
from pathlib import Path

engine, input_path, output_path = sys.argv[1:4]
payload=json.loads(Path(input_path).read_text())
rows=payload["rows"]
split=int(payload["split"])
train,test=rows[:split],rows[split:]
OUT=Path(output_path)

def metrics_from_ledger(ledger):
    stake=sum(float(x.get("stake",0) or 0) for x in ledger)
    pnl=sum(float(x.get("net_pnl",x.get("profit",0)) or 0) for x in ledger)
    wins=sum(bool(x.get("won",x.get("win",False))) for x in ledger)
    peak=100.0; bank=100.0; dd=0.0
    for x in ledger:
        bank += float(x.get("net_pnl",x.get("profit",0)) or 0)
        peak=max(peak,bank); dd=max(dd,peak-bank)
    roi=pnl/stake if stake else None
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
    return {"bets":len(ledger),"wins":wins,"hitRate":wins/len(ledger) if ledger else None,
            "stakedUnits":stake,"profitUnits":pnl,"roi":roi,"bootstrap95":ci,
            "maxDrawdownUnits":dd,"endingBankroll":100+pnl}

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
        ledger.append({"stake":float(r["bt_stake"]),"profit":gross-commission,"won":bool(r["bt_win"])})
    m=metrics_from_ledger(ledger)
    m["library"]="BacktestBuddy"
    m["libraryVersion"]=getattr(btb,"__version__","unknown")
    m["costsApplied"]="50 bps odds haircut inside library; 2% commission applied to positive net market winnings per single selection"
    return m

def run_betting_backtester(part, name):
    from datetime import timedelta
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
        snap=OddsSnapshot(match_id=mid,timestamp=kickoff-timedelta(minutes=5),
            home=SelectionOdds(back_price=odds["home"],lay_price=odds["home"]),
            draw=SelectionOdds(back_price=odds["draw"],lay_price=odds["draw"]),
            away=SelectionOdds(back_price=odds["away"],lay_price=odds["away"]))
        events.append(OddsAvailable(snapshot=snap))
        outcome=r["actual"]
        hg,ag={"home":(1,0),"draw":(1,1),"away":(0,1)}[outcome]
        events.append(MatchSettled(result=MatchResult(match_id=mid,timestamp=kickoff+timedelta(hours=2),home_goals=hg,away_goals=ag)))
    raw=Backtester(event_source=Source(),strategy=ValueStrategy(),commission_model=NetWinningsCommission(rate=.02),
                   starting_bankroll=100.0,seed=0).run()
    ledger=[{"stake":x.stake,"net_pnl":x.net_pnl,"won":x.net_pnl>0} for x in raw.ledger]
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
        ledger.append({"stake":1.0,"profit":pnl,"won":won})
    m=metrics_from_ledger(ledger)
    from importlib.metadata import version
    m["library"]="OddsQuant"
    m["libraryVersion"]=version("oddsquant")
    m["costsApplied"]="50 bps odds haircut; 2% commission on positive winnings; one selection per event"
    m["sourcePolicyThresholds"]={"minimumExpectedValue":MINIMUM_VALUE_EXPECTED_VALUE,"minimumProbabilityEdge":MINIMUM_VALUE_EDGE}
    m["policyLimitations"]="Core EV/edge thresholds only. Full signal classifier not used because per-team sample, model calibration, and live freshness inputs are not present in the joined historical CSV."
    return m

def run_quantbet(part, name, profile_name):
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
        ledger.append({"stake":stake,"profit":pnl,"won":won})
        bankroll+=pnl
    m=metrics_from_ledger(ledger)
    m["library"]="QuantBet"
    m["libraryVersion"]="pinned-source"
    m["profile"]=profile_name
    m["staking"]="Native fractional Kelly; profile hard cap applied to current bankroll"
    m["costsApplied"]="50 bps odds haircut; 2% commission on positive winnings"
    m["modelInputLimitation"]="Uses FootInsights pre-kickoff probabilities as input; QuantBet's own trained neural model and feature pipeline are not run because the matched CSV does not contain its required team/player feature matrix."
    m["sourceCaveat"]="QuantBet's published negative paper-trading result is preserved; this adapter is not a claim that the source model is profitable."
    return m

def main():
    runner={"backtestbuddy":run_backtestbuddy,"betting_backtester":run_betting_backtester,"smart_odds":run_oddsquant,"quantbet_safe":lambda part,name:run_quantbet(part,name,"safe"),"quantbet_value":lambda part,name:run_quantbet(part,name,"value")}[engine]
    result={"engine":engine,"status":"executed","train":runner(train,"train"),"test":runner(test,"test"),
            "sourceDataset":"FootInsights pre-kickoff 1X2 probabilities joined to TipsAudit best-soft prices/results",
            "selection":"One bet per match maximum; train/test chronologically separated; paper only"}
    if engine=="betting_backtester":
        result["resultEncoding"]="Minimal synthetic score tuples encode only the already verified 1X2 outcome for the event contract; they are not actual match scores."
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":main()
