import { deVig, analyzeH2H, clv, resolveFixture, chronologicalSplit, fitFootballModel, evaluateSixLegCoupon } from "./quant.js";
import { calibrationSummary, sequentialRiskMetrics, oddsStressTest, closingValueSummary } from "../lib/research-toolkit.js";
function check(name,fn){try{const result=fn();if(result!==true)throw Error("assertion failed");return {name,ok:true}}catch(e){return {name,ok:false,error:String(e?.message||e)}}}
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false});
  const now=Date.parse("2026-12-21T12:00:00.000Z");
  const checks=[
    check("de-vig sums to one",()=>Math.abs(deVig([{name:"A",price:2.1},{name:"B",price:1.9}]).reduce((s,x)=>s+x.proportionalProbability,0)-1)<1e-10),
    check("fresh complete two-way market",()=>analyzeH2H({id:"e",sport_key:"basketball_nba",home_team:"H",away_team:"A",bookmakers:[{title:"B",last_update:"2026-12-21T11:59:00Z",markets:[{key:"h2h",outcomes:[{name:"H",price:1.8},{name:"A",price:2.1}]}]}]},now).every(x=>x.completeMarket)),
    check("stale quotes excluded",()=>analyzeH2H({id:"e",sport_key:"basketball_nba",home_team:"H",away_team:"A",bookmakers:[{title:"B",last_update:"2026-12-20T00:00:00Z",markets:[{key:"h2h",outcomes:[{name:"H",price:1.8},{name:"A",price:2.1}]}]}]},now).length===0),
    check("draw alias normalized",()=>analyzeH2H({id:"e",sport_key:"soccer_epl",home_team:"H",away_team:"A",bookmakers:[{title:"B",last_update:"2026-12-21T11:59:00Z",markets:[{key:"h2h",outcomes:[{name:"H",price:2.1},{name:"A",price:3.2},{name:"The Draw",price:3.4}]}]}]},now).find(x=>x.selection==="Draw")?.bestOdds===3.4),
    check("CLV sign",()=>clv(2.1,1.9)>0&&clv(1.8,2)<0),
    check("Turkish diacritics and initials",()=>resolveFixture({home:"Beşiktaş J.K.",away:"Fenerbahçe",commenceTime:"2026-12-22T17:00:00Z"},{home:"Besiktas JK",away:"Fenerbahce",commenceTime:"2026-12-22T17:20:00Z"}).matched),
    check("reversed home-away identity",()=>resolveFixture({home:"Ajax",away:"PSV",commenceTime:"2026-12-22T18:00:00Z"},{home:"PSV",away:"Ajax",commenceTime:"2026-12-22T18:10:00Z"}).orientation==="swapped"),
    check("chronological split",()=>{const x=chronologicalSplit([{commenceTime:"2026-01-03"},{commenceTime:"2026-01-01"},{commenceTime:"2026-01-02"}],.67);return x.leakageSafe&&x.train.length===2&&x.test.length===1}),
    check("paper coupon gate accepts six complete market-based legs without independent model probabilities",()=>{const legs=Array.from({length:6},(_,i)=>({eventId:"e"+i,odds:2,source:"The Odds API",bookmaker:"Book",checkedAt:now,quoteUpdatedAt:now,commenceTime:"2030-01-01T00:00:00Z",market:"h2h",completeMarket:true,marketConsensusProbability:.55}));return evaluateSixLegCoupon(legs).eligible===true}),
    check("football model refuses short sample",()=>fitFootballModel([],{home:"A",away:"B",league:"soccer_test"}).status==="insufficient_history"),
    check("model excludes post-kickoff results",()=>{const h=Array.from({length:60},(_,i)=>({home:i%2?"A":"B",away:i%2?"B":"A",homeGoals:1,awayGoals:0,commenceTime:new Date(Date.UTC(2025,0,1+i)).toISOString(),league:"soccer_test"}));h.push({home:"A",away:"B",homeGoals:9,awayGoals:0,commenceTime:"2026-01-01T00:00:00Z",league:"soccer_test"});const m=fitFootballModel(h,{home:"A",away:"B",league:"soccer_test",commenceTime:"2025-02-01T00:00:00Z"});return m.status==="insufficient_history"&&m.matches===31}),
    check("calibration ECE is bounded",()=>{const x=calibrationSummary([{probability:.8,won:true},{probability:.2,won:false}],5);return x.n===2&&x.ece>=0&&x.ece<=1}),
    check("stake cap is enforced",()=>{const x=sequentialRiskMetrics([{eventId:"a",commenceTime:"2026-01-01",odds:2,won:false}],{stake:10,startingBank:100,maxStakePct:2});return x.curve[0].stake===2}),
    check("adverse odds stress test",()=>{const x=oddsStressTest([{odds:2,won:true},{odds:2,won:false}],{commissionPct:0,slippageBps:0});return x.length===4&&x[3].roi<x[0].roi}),
    check("CLV unavailable without closing odds",()=>!closingValueSummary([{odds:2,won:true}]).available)
  ];
  const failed=checks.filter(x=>!x.ok);
  return res.status(failed.length?500:200).json({ok:failed.length===0,total:checks.length,passed:checks.length-failed.length,failed,checks,checkedAt:new Date().toISOString()});
}
