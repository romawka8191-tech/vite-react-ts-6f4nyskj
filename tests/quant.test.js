import test from "node:test";
import assert from "node:assert/strict";
import { deVig, analyzeH2H, clv, resolveFixture, chronologicalSplit, fitFootballModel, evaluateSixLegCoupon, buildExperimentalSixLegCoupon, buildLearningBackfill, mergeLearningEvents, runStrategyLab } from "../api/quant.js";


test("learning registry keeps discovered fixtures with no odds and labels partial markets",()=>{
  const fixtures=[{eventId:"no-odds",sportKey:"soccer_test",home:"A",away:"B",commenceTime:"2030-01-01T00:00:00Z"},
    {eventId:"partial",sportKey:"soccer_test",home:"C",away:"D",commenceTime:"2030-01-02T00:00:00Z"}];
  const observations=[{eventId:"partial",sportKey:"soccer_test",home:"C",away:"D",selection:"C",bestOdds:2.1,bookmaker:"Book",
    checkedAt:"2026-12-24T12:00:00Z",quoteUpdatedAt:"2026-12-24T11:59:00Z",completeMarket:false,booksCompared:1}];
  const rows=mergeLearningEvents([],fixtures,observations,"2026-12-24T12:00:00Z");
  assert.equal(rows.length,2);
  assert.equal(rows.find(x=>x.eventId==="no-odds").learningStatus,"discovered");
  assert.equal(rows.find(x=>x.eventId==="partial").learningStatus,"market_observed_partial");
  assert.equal(rows.find(x=>x.eventId==="partial").observations.length,1);
});
test("learning registry appends quote history without duplicate snapshots",()=>{
  const f=[{eventId:"e1",sportKey:"soccer_test",home:"A",away:"B",commenceTime:"2030-01-01T00:00:00Z"}];
  const o=[{eventId:"e1",sportKey:"soccer_test",selection:"A",bestOdds:2,bookmaker:"Book",quoteUpdatedAt:"2026-12-24T11:59:00Z",completeMarket:true}];
  const first=mergeLearningEvents([],f,o,"2026-12-24T12:00:00Z");
  const second=mergeLearningEvents(first,f,o,"2026-12-24T12:01:00Z");
  assert.equal(second.length,1);
  assert.equal(second[0].observations.length,1);
  assert.equal(second[0].learningStatus,"market_observed_complete");
});


test("learning backfill migrates legacy fixtures and quote histories into one event registry",()=>{
  const legacyFixtures=[{eventId:"old-no-odds",sportKey:"soccer_test",home:"A",away:"B",commenceTime:"2030-01-01T00:00:00Z"}];
  const legacyCandidates=[{eventId:"old-with-quotes",sportKey:"soccer_test",home:"C",away:"D",commenceTime:"2030-01-02T00:00:00Z",selection:"C",
    bookmaker:"Book",firstCheckedAt:"2026-12-24T11:00:00Z",quoteHistory:[{odds:2.1,bookmaker:"Book",checkedAt:"2026-12-24T11:00:00Z",quoteUpdatedAt:"2026-12-24T10:59:00Z",consensusProbability:.52,completeMarket:false}]}];
  const batch=buildLearningBackfill(legacyFixtures,legacyCandidates);
  const rows=mergeLearningEvents([],batch.fixtures,batch.observations,"2026-12-24T12:00:00Z");
  assert.equal(rows.length,2);
  assert.equal(rows.find(x=>x.eventId==="old-no-odds").learningStatus,"discovered");
  const quoted=rows.find(x=>x.eventId==="old-with-quotes");
  assert.equal(quoted.learningStatus,"market_observed_partial");
  assert.equal(quoted.observations.length,1);
  assert.equal(quoted.observations[0].odds,2.1);
});
test("learning registry does not downgrade a previously observed market when fixture metadata refreshes",()=>{
 const fixture={eventId:"keep-observed",sportKey:"soccer_test",home:"A",away:"B",commenceTime:"2030-01-01T00:00:00Z"};
 const observation={eventId:"keep-observed",sportKey:"soccer_test",selection:"A",bestOdds:2,bookmaker:"Book",completeMarket:true};
 const first=mergeLearningEvents([], [fixture], [observation], "2026-12-24T12:00:00Z");
 const second=mergeLearningEvents(first,[fixture],[],"2026-12-24T12:01:00Z");
 assert.equal(second[0].learningStatus,"market_observed_complete");
 assert.equal(second[0].observations.length,1);
});
test("de-vig probabilities normalize to one",()=>{
  const p=deVig([{name:"A",price:2.1},{name:"B",price:1.9}]);
  assert.ok(p);
  assert.ok(Math.abs(p.reduce((s,x)=>s+x.proportionalProbability,0)-1)<1e-12);
});
test("fresh complete two-way market is recognized",()=>{
  const now="2026-12-21T12:00:00.000Z";
  const event={id:"e1",sport_key:"basketball_nba",home_team:"Home",away_team:"Away",commence_time:"2026-12-22T12:00:00Z",bookmakers:[
    {title:"Book A",last_update:"2026-12-21T11:59:00Z",markets:[{key:"h2h",outcomes:[{name:"Home",price:1.8},{name:"Away",price:2.1}]}]},
    {title:"Book B",last_update:"2026-12-21T11:58:00Z",markets:[{key:"h2h",outcomes:[{name:"Home",price:1.9},{name:"Away",price:2.0}]}]}
  ]};
  const rows=analyzeH2H(event,now);
  assert.equal(rows.length,2);
  assert.ok(rows.every(x=>x.completeMarket));
});
test("stale bookmaker quotes are excluded",()=>{
  const rows=analyzeH2H({id:"e",sport_key:"basketball_nba",home_team:"H",away_team:"A",bookmakers:[{title:"Old",last_update:"2026-12-20T00:00:00Z",markets:[{key:"h2h",outcomes:[{name:"H",price:1.8},{name:"A",price:2.1}]}]}]},"2026-12-21T12:00:00Z");
  assert.equal(rows.length,0);
});
test("soccer draw label aliases normalize",()=>{
  const rows=analyzeH2H({id:"s",sport_key:"soccer_epl",home_team:"Home",away_team:"Away",bookmakers:[{title:"Book",last_update:"2026-12-21T11:59:00Z",markets:[{key:"h2h",outcomes:[{name:"Home",price:2.1},{name:"Away",price:3.2},{name:"The Draw",price:3.4}]}]}]},"2026-12-21T12:00:00Z");
  assert.equal(rows.length,3);
  assert.ok(rows.every(x=>x.completeMarket));
  assert.equal(rows.find(x=>x.selection==="Draw").bestOdds,3.4);
});
test("CLV is positive when taken odds beat later closing odds",()=>{
  assert.ok(Math.abs(clv(2.1,1.9)-(2.1/1.9-1))<1e-12);
  assert.ok(clv(2.1,1.9)>0);
  assert.ok(clv(1.8,2.0)<0);
});
test("fixture resolver matches accented names",()=>{
  const r=resolveFixture({home:"Beşiktaş J.K.",away:"Fenerbahçe",commenceTime:"2026-12-22T17:00:00Z"},{home:"Besiktas JK",away:"Fenerbahce",commenceTime:"2026-12-22T17:20:00Z"});
  assert.equal(r.matched,true);
});
test("chronological split never puts later events in training",()=>{
  const r=chronologicalSplit([{commenceTime:"2026-01-03"},{commenceTime:"2026-01-01"},{commenceTime:"2026-01-02"}],.67);
  assert.equal(r.train.length,2);
  assert.equal(r.test.length,1);
  assert.equal(r.leakageSafe,true);
});
test("football model refuses undersized sample",()=>{
  assert.equal(fitFootballModel([],{home:"A",away:"B",league:"soccer_test"}).status,"insufficient_history");
});
test("experimental six-leg gate accepts fresh complete markets without independent model probabilities",()=>{
  const now=Date.parse("2026-12-24T12:00:00Z");
  const legs=Array.from({length:6},(_,i)=>({eventId:"e"+i,odds:1.7+i*.1,source:"The Odds API",bookmaker:"Book "+i,
    checkedAt:new Date(now-60000).toISOString(),quoteUpdatedAt:new Date(now-60000).toISOString(),
    commenceTime:new Date(now+3600000+i*60000).toISOString(),market:"h2h",completeMarket:true,marketConsensusProbability:.62-i*.01}));
  const gate=evaluateSixLegCoupon(legs,{now});
  assert.equal(gate.eligible,true);
  assert.equal(gate.mode,"paper_only");
  assert.equal(gate.jointProbability,null);
  assert.equal(gate.correlationValidated,false);
});
test("experimental coupon builder selects six distinct fresh future fixtures and labels them",()=>{
  const now=Date.parse("2026-12-24T12:00:00Z");
  const candidates=Array.from({length:12},(_,i)=>({eventId:"event-"+Math.floor(i/2),home:"Home "+Math.floor(i/2),away:"Away "+Math.floor(i/2),
    event:"Home — Away",sportKey:"soccer_test",commenceTime:new Date(now+3600000+Math.floor(i/2)*60000).toISOString(),
    market:"h2h",selection:"Home",bestOdds:1.8+i*.01,bookmaker:"Book",checkedAt:new Date(now-60000).toISOString(),
    quoteUpdatedAt:new Date(now-60000).toISOString(),consensusProbability:.55+i*.005,completeMarket:true}));
  const result=buildExperimentalSixLegCoupon(candidates,{now});
  assert.equal(result.eligible,true);
  assert.equal(result.legs.length,6);
  assert.equal(new Set(result.legs.map(x=>x.eventId)).size,6);
  assert.equal(result.classification,"EXPERIMENTAL — PAPER ONLY");
  assert.equal(result.jointProbability,null);
});
test("experimental coupon builder rejects stale quotes and incomplete markets",()=>{
  const now=Date.parse("2026-12-24T12:00:00Z");
  const candidates=Array.from({length:6},(_,i)=>({eventId:"e"+i,home:"A"+i,away:"B"+i,commenceTime:new Date(now+3600000).toISOString(),
    market:"h2h",bestOdds:2,bookmaker:"Book",checkedAt:new Date(now-3600000).toISOString(),quoteUpdatedAt:new Date(now-3600000).toISOString(),
    consensusProbability:.5,completeMarket:true}));
  assert.equal(buildExperimentalSixLegCoupon(candidates,{now}).eligible,false);
});
test("football model returns normalized non-negative probabilities on valid league sample",()=>{
  const history=Array.from({length:60},(_,i)=>({home:i%2?"A":"B",away:i%2?"B":"A",homeGoals:1+(i%3===0?1:0),awayGoals:i%2,commenceTime:new Date(Date.UTC(2025,0,1+i)).toISOString(),league:"soccer_test"}));
  const m=fitFootballModel(history,{home:"A",away:"B",league:"soccer_test"});
  assert.equal(m.status,"experimental");
  assert.ok(m.probabilities.every(x=>x.probability>=0&&Number.isFinite(x.probability)));
  assert.ok(Math.abs(m.probabilities.reduce((s,x)=>s+x.probability,0)-1)<1e-9);
});

test("football model excludes matches on or after fixture kickoff",()=>{
  const base=Array.from({length:60},(_,i)=>({home:i%2?"A":"B",away:i%2?"B":"A",homeGoals:1,awayGoals:0,commenceTime:new Date(Date.UTC(2025,0,1+i)).toISOString(),league:"soccer_test"}));
  const later={home:"A",away:"B",homeGoals:9,awayGoals:0,commenceTime:"2026-01-01T00:00:00Z",league:"soccer_test"};
  const m=fitFootballModel([...base,later],{home:"A",away:"B",league:"soccer_test",commenceTime:"2025-02-01T00:00:00Z"});
  assert.equal(m.status,"insufficient_history");
  assert.equal(m.matches,31);
});

test("fixture resolver detects reversed home-away orientation",()=>{
  const r=resolveFixture({home:"Ajax",away:"PSV",commenceTime:"2026-12-22T18:00:00Z"},{home:"PSV",away:"Ajax",commenceTime:"2026-12-22T18:10:00Z"});
  assert.equal(r.matched,true);
  assert.equal(r.orientation,"swapped");
});

test("strategy lab applies commission and slippage and uses chronological holdout",()=>{
  const candidates=[],results={};
  for(let i=0;i<100;i++){
    const eventId="match-"+i,won=i%5!==0,home="Home "+i,away="Away "+i;
    candidates.push({eventId,commenceTime:new Date(Date.UTC(2025,0,1+i)).toISOString(),home,away,selection:home,bestOdds:2,firstOdds:2,consensusProbability:.55,edgeVsConsensus:.04,completeMarket:true});
    results[eventId]={completed:true,home,away,scores:[{name:home,score:won?2:0},{name:away,score:won?0:1}]};
  }
  const report=runStrategyLab(candidates,results,{stake:1,commissionPct:2,slippageBps:50,startingBank:100});
  assert.equal(report.eligibleSettledEvents,100);
  assert.equal(report.split.train,70);
  assert.equal(report.split.test,30);
  assert.equal(report.split.leakageSafe,true);
  const strategy=report.strategies.find(x=>x.id==="value_2pct");
  assert.equal(strategy.all.n,100);
  assert.equal(strategy.test.n,30);
  assert.equal(strategy.test.wins,24);
  assert.ok(Math.abs(strategy.test.profitUnits-(24*.99*.98-6))<1e-9);
  assert.equal(strategy.status,"exploratory");
  assert.equal(report.readyForApproval,false);
});
test("strategy lab excludes incomplete markets and unverified results",()=>{
  const candidates=[{eventId:"x",commenceTime:"2025-01-01",selection:"A",bestOdds:2,consensusProbability:.6,edgeVsConsensus:.1,completeMarket:false}];
  const report=runStrategyLab(candidates,{});
  assert.equal(report.eligibleSettledEvents,0);
  assert.ok(report.strategies.every(x=>x.all.n===0&&x.test.n===0));
});

test("strategy lab pairs first odds with the same first probability snapshot",()=>{
  const candidate={eventId:"snapshot-1",commenceTime:"2025-01-01T00:00:00Z",selection:"Home",firstOdds:2,bestOdds:3,consensusProbability:.9,edgeVsConsensus:.5,completeMarket:true,quoteHistory:[{odds:2,consensusProbability:.5,edgeVsConsensus:.01,completeMarket:true}]};
  const results={"snapshot-1":{completed:true,home:"Home",away:"Away",scores:[{name:"Home",score:1},{name:"Away",score:0}]}};
  const report=runStrategyLab([candidate],results);
  assert.equal(report.eligibleSettledEvents,1);
  assert.equal(report.strategies.find(x=>x.id==="favourites").all.n,0);
  assert.equal(report.strategies.find(x=>x.id==="value_2pct").all.n,0);
});

test("strategy rules filter selections before one-pick-per-match deduplication",()=>{
  const eventId="filter-order",home="Home",away="Away";
  const candidates=[
    {eventId,commenceTime:"2025-01-01T00:00:00Z",home,away,selection:home,firstOdds:1.8,consensusProbability:.6,edgeVsConsensus:.08,completeMarket:true,quoteHistory:[{odds:1.8,consensusProbability:.6,edgeVsConsensus:.08,completeMarket:true}]},
    {eventId,commenceTime:"2025-01-01T00:00:00Z",home,away,selection:away,firstOdds:3,consensusProbability:.4,edgeVsConsensus:.2,completeMarket:true,quoteHistory:[{odds:3,consensusProbability:.4,edgeVsConsensus:.2,completeMarket:true}]}
  ];
  const results={[eventId]:{completed:true,home,away,scores:[{name:home,score:2},{name:away,score:0}]}};
  const report=runStrategyLab(candidates,results);
  assert.equal(report.strategies.find(x=>x.id==="favourites").all.n,1);
  assert.equal(report.strategies.find(x=>x.id==="value_5pct").all.n,1);
  assert.equal(report.strategies.find(x=>x.id==="favourites").all.wins,1);
  assert.equal(report.strategies.find(x=>x.id==="value_5pct").all.wins,0);
});

import { calibrationSummary, sequentialRiskMetrics, oddsStressTest, closingValueSummary } from "../lib/research-toolkit.js";
test("research toolkit computes reliability calibration bins",()=>{
 const r=calibrationSummary([{probability:.8,won:true},{probability:.7,won:false},{probability:.2,won:false},{probability:.3,won:false}],4);
 assert.equal(r.n,4);assert.ok(r.ece>=0&&r.ece<=1);assert.equal(r.bins.length,4);
});
test("sequential risk engine enforces per-bet stake cap and tracks drawdown",()=>{
 const r=sequentialRiskMetrics([{eventId:"a",commenceTime:"2026-01-01",odds:2,won:false},{eventId:"b",commenceTime:"2026-01-02",odds:2,won:true}],{stake:10,startingBank:100,maxStakePct:2,maxDailyLossPct:50});
 assert.equal(r.curve[0].stake,2);assert.equal(r.maxLosingStreak,1);assert.equal(r.n,2);
});
test("odds stress test worsens ROI as offered prices deteriorate",()=>{
 const r=oddsStressTest([{odds:2,won:true},{odds:2,won:false}],{stake:1,commissionPct:0,slippageBps:0});
 assert.equal(r.length,4);assert.ok(r[3].roi<r[0].roi);
});
test("CLV is explicitly unavailable without verified closing prices",()=>{
 assert.equal(closingValueSummary([{odds:2,won:true}]).available,false);
 const r=closingValueSummary([{odds:2,closingOdds:1.9}]);assert.equal(r.n,1);assert.ok(r.mean>0);
});
