// QBA quantitative utilities. Market-derived probabilities are never labelled independent model forecasts.
import { calibrationSummary, sequentialRiskMetrics, oddsStressTest, closingValueSummary } from "../lib/research-toolkit.js";

/**
 * Learning registry: every discovered fixture is retained even when odds,
 * market completeness, or model history are missing. Missing data is labelled,
 * never converted into a rejected event or a prediction.
 */
export function mergeLearningEvents(existing=[],fixtures=[],observations=[],observedAt=new Date().toISOString()){
  const map=new Map((existing||[]).map(x=>[[String(x.sportKey||""),String(x.eventId||"")].join("|"),x]));
  for(const f of fixtures||[]){
    if(!f?.eventId)continue;
    const key=[String(f.sportKey||""),String(f.eventId)].join("|");
    const old=map.get(key)||{};
    map.set(key,{...old,...f,firstSeenAt:old.firstSeenAt||f.firstObservedAt||observedAt,lastSeenAt:observedAt,
      observations:Array.isArray(old.observations)?old.observations:[],learningStatus:old.learningStatus||"discovered"});
  }
  for(const o of observations||[]){
    if(!o?.eventId)continue;
    const key=[String(o.sportKey||""),String(o.eventId)].join("|");
    const old=map.get(key)||{eventId:String(o.eventId),sportKey:o.sportKey,sportTitle:o.sportTitle,
      event:o.event,home:o.home,away:o.away,commenceTime:o.commenceTime,firstSeenAt:observedAt,
      observations:[],learningStatus:"odds_observed"};
    const snap={selection:o.selection,odds:Number(o.bestOdds)||null,bookmaker:o.bookmaker||null,
      quoteUpdatedAt:o.quoteUpdatedAt||null,checkedAt:o.checkedAt||observedAt,
      consensusProbability:Number.isFinite(Number(o.consensusProbability))?Number(o.consensusProbability):null,
      completeMarket:o.completeMarket===true,booksCompared:Number(o.booksCompared)||0};
    const last=old.observations?.[old.observations.length-1];
    const duplicate=last&&last.selection===snap.selection&&last.odds===snap.odds&&last.bookmaker===snap.bookmaker&&last.quoteUpdatedAt===snap.quoteUpdatedAt;
    map.set(key,{...old,...o,firstSeenAt:old.firstSeenAt||observedAt,lastSeenAt:observedAt,
      observations:duplicate?(old.observations||[]):[...(old.observations||[]),snap].slice(-60),
      learningStatus:o.completeMarket===true?"market_observed_complete":"market_observed_partial"});
  }
  return [...map.values()].sort((a,b)=>Date.parse(b.lastSeenAt||0)-Date.parse(a.lastSeenAt||0)).slice(0,10000);
}



/** Build a one-time migration batch from the pre-learning fixture and quote stores. */
export function buildLearningBackfill(matchFixtures=[],candidates=[]){
  const fixtures=[...(matchFixtures||[])];
  const observations=[];
  for(const c of candidates||[]){
    if(!c?.eventId)continue;
    fixtures.push({eventId:String(c.eventId),sportKey:c.sportKey,sportTitle:c.sportTitle,home:c.home,away:c.away,
      commenceTime:c.commenceTime,provider:c.provider||"the-odds-api",providerEventId:c.providerEventId||c.eventId,
      firstObservedAt:c.firstCheckedAt||c.checkedAt||null});
    const history=Array.isArray(c.quoteHistory)&&c.quoteHistory.length?c.quoteHistory:[c];
    for(const q of history){
      observations.push({...c,...q,eventId:String(c.eventId),sportKey:c.sportKey,sportTitle:c.sportTitle,
        home:c.home,away:c.away,commenceTime:c.commenceTime,selection:q.selection||c.selection,
        bestOdds:q.odds??q.bestOdds??c.bestOdds,bookmaker:q.bookmaker||c.bookmaker,
        checkedAt:q.checkedAt||c.firstCheckedAt||c.checkedAt,
        quoteUpdatedAt:q.quoteUpdatedAt||c.quoteUpdatedAt,
        consensusProbability:q.consensusProbability??c.consensusProbability,
        completeMarket:q.completeMarket??c.completeMarket,booksCompared:q.booksCompared??c.booksCompared});
    }
  }
  return {fixtures,observations};
}

export function median(values){
  const a=(values||[]).filter(Number.isFinite).sort((x,y)=>x-y);
  if(!a.length)return null;
  const m=Math.floor(a.length/2);
  return a.length%2?a[m]:(a[m-1]+a[m])/2;
}
export function deVig(outcomes){
  const rows=(outcomes||[]).map(o=>({name:String(o.name||""),odds:Number(o.price)})).filter(o=>o.name&&Number.isFinite(o.odds)&&o.odds>1);
  if(rows.length<2)return null;
  const raw=rows.map(o=>1/o.odds),overround=raw.reduce((a,b)=>a+b,0)-1;
  const proportional=raw.map(p=>p/(1+overround));
  let lo=.01,hi=20;
  for(let i=0;i<80;i++){const mid=(lo+hi)/2;if(raw.reduce((n,p)=>n+Math.pow(p,mid),0)>1)lo=mid;else hi=mid}
  const exponent=(lo+hi)/2,pow=raw.map(p=>Math.pow(p,exponent)),sum=pow.reduce((a,b)=>a+b,0);
  return rows.map((o,i)=>({name:o.name,odds:o.odds,rawProbability:raw[i],proportionalProbability:proportional[i],powerProbability:pow[i]/sum,overround,exponent}));
}
const norm=s=>{const n=String(s||"").toLowerCase().replace(/ı/g,"i").replace(/ß/g,"ss").replace(/æ/g,"ae").replace(/œ/g,"oe").normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/&/g," and ").replace(/[^a-z0-9]+/g," ").trim().replace(/\s+/g," ").replace(/\b([a-z])\s+([a-z])\b/g,"$1$2");return ["the draw","tie"].includes(n)?"draw":n};
function expectedH2H(event){
  const soccer=String(event.sport_key||"").startsWith("soccer_");
  return soccer?[String(event.home_team||""),String(event.away_team||""),"Draw"]:[String(event.home_team||""),String(event.away_team||"")];
}
export function analyzeH2H(event,checkedAt,maxQuoteAgeMinutes=20){
  const now=Date.parse(checkedAt)||Date.now(),expected=expectedH2H(event),expectedNorm=new Set(expected.map(norm));
  const books=(event.bookmakers||[]).map(book=>{
    const market=(book.markets||[]).find(m=>m.key==="h2h");
    const updated=Date.parse(book.last_update||"");
    if(!market||!Number.isFinite(updated)||now-updated>maxQuoteAgeMinutes*60000||updated>now+60000)return null;
    const outcomes=deVig(market.outcomes||[]);
    if(!outcomes)return null;
    const names=new Set(outcomes.map(o=>norm(o.name)));
    const complete=expectedNorm.size===names.size&&[...expectedNorm].every(n=>names.has(n));
    return {name:book.title,updatedAt:book.last_update,outcomes,complete};
  }).filter(Boolean);
  return expected.map(name=>{
    const quotes=books.map(b=>({book:b.name,updatedAt:b.updatedAt,completeMarket:b.complete,...b.outcomes.find(o=>norm(o.name)===norm(name))})).filter(q=>Number.isFinite(q.odds)&&q.odds>1);
    if(!quotes.length)return null;
    const best=quotes.reduce((a,b)=>b.odds>a.odds?b:a);
    const proportional=median(quotes.map(q=>q.proportionalProbability)),power=median(quotes.map(q=>q.powerProbability));
    const completeBooks=books.filter(b=>b.complete).length;
    return {eventId:event.id,sportKey:event.sport_key,sportTitle:event.sport_title,event:String(event.home_team||"")+" — "+String(event.away_team||""),home:event.home_team,away:event.away_team,commenceTime:event.commence_time,market:"h2h",selection:name,bestOdds:best.odds,bookmaker:best.book,quoteUpdatedAt:best.updatedAt,consensusProbability:proportional,powerConsensusProbability:power,fairOdds:proportional?1/proportional:null,edgeVsConsensus:proportional?proportional*best.odds-1:null,booksCompared:quotes.length,completeMarket:books.length>0&&completeBooks===books.length&&quotes.length===books.length,completeBooks,booksFresh:books.length,marketOverroundMedian:median(books.map(b=>b.outcomes.find(o=>norm(o.name)===norm(name))?.overround).filter(Number.isFinite)),checkedAt,interpretation:"Свежие котировки сравниваются после снятия маржи. Это рыночный консенсус, не независимый прогноз.",quoteSet:quotes.map(q=>({book:q.book,odds:q.odds,updatedAt:q.updatedAt,proportionalProbability:q.proportionalProbability,powerProbability:q.powerProbability}))};
  }).filter(Boolean);
}
export function resolveFixture(a,b,windowHours=6){
  if(!a||!b)return {matched:false,reason:"missing_event"};
  const ah=norm(a.home),aa=norm(a.away),bh=norm(b.home),ba=norm(b.away);
  const direct=ah===bh&&aa===ba,swapped=ah===ba&&aa===bh;
  const ta=Date.parse(a.commenceTime||""),tb=Date.parse(b.commenceTime||"");
  if(!direct&&!swapped)return {matched:false,reason:"team_identity_mismatch"};
  if(!Number.isFinite(ta)||!Number.isFinite(tb)||Math.abs(ta-tb)>windowHours*3600000)return {matched:false,reason:"kickoff_window_mismatch"};
  return {matched:true,orientation:direct?"same":"swapped",deltaMinutes:Math.round((tb-ta)/60000)};
}
export function chronologicalSplit(rows,trainFraction=.7){
  const sorted=[...(rows||[])].filter(x=>Number.isFinite(Date.parse(x.commenceTime))).sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
  const cut=Math.floor(sorted.length*Math.max(0,Math.min(1,trainFraction))),train=sorted.slice(0,cut),test=sorted.slice(cut);
  return {train,test,cutoff:sorted[cut]?.commenceTime||null,leakageSafe:!test.length||train.every(x=>Date.parse(x.commenceTime)<Date.parse(test[0].commenceTime))};
}
// Odds-based CLV: positive means the taken price was better than the closing price.
export function clv(takenOdds,closeOdds){
  const taken=Number(takenOdds),close=Number(closeOdds);
  if(!(taken>1&&close>1))return null;
  return taken/close-1;
}
export function poissonPMF(k,lambda){
  if(k<0||!Number.isInteger(k)||!(lambda>=0)||!Number.isFinite(lambda))return 0;
  let p=Math.exp(-lambda);for(let i=1;i<=k;i++)p*=lambda/i;return p;
}
export function fitFootballModel(history,fixture){
  const targetTime=Date.parse(fixture?.commenceTime||"")||Date.now();
  let valid=(history||[]).filter(x=>x&&x.home&&x.away&&norm(x.home)!==norm(x.away)&&Number.isFinite(Number(x.homeGoals))&&Number.isFinite(Number(x.awayGoals))&&Number(x.homeGoals)>=0&&Number(x.awayGoals)>=0&&Number.isFinite(Date.parse(x.commenceTime||""))&&Date.parse(x.commenceTime)<targetTime);
  if(fixture?.league)valid=valid.filter(x=>x.league===fixture.league);
  if(valid.length<50)return {status:"insufficient_history",matches:valid.length,required:50,reason:"Нужно минимум 50 завершённых матчей до даты события в той же лиге."};
  const teams=[...new Set(valid.flatMap(x=>[x.home,x.away]))],cutoff=Math.max(...valid.map(x=>Date.parse(x.commenceTime)));
  const decayDays=180,weight=x=>Math.exp(-Math.max(0,cutoff-Date.parse(x.commenceTime))/(decayDays*86400000));
  const weightedMean=(rows,key)=>{const den=rows.reduce((s,x)=>s+weight(x),0);return den?rows.reduce((s,x)=>s+weight(x)*Number(x[key]),0)/den:0};
  const homeAvg=weightedMean(valid,"homeGoals"),awayAvg=weightedMean(valid,"awayGoals"),prior=8,attack={},defence={},counts={};
  for(const t of teams){
    const h=valid.filter(x=>norm(x.home)===norm(t)),a=valid.filter(x=>norm(x.away)===norm(t));
    counts[t]=h.length+a.length;
    const ha=weightedMean(h,"homeGoals"),aa=weightedMean(a,"awayGoals"),hd=weightedMean(h,"awayGoals"),ad=weightedMean(a,"homeGoals");
    const wh=h.reduce((s,x)=>s+weight(x),0),wa=a.reduce((s,x)=>s+weight(x),0);
    const hAtt=(ha*wh+homeAvg*prior)/(wh+prior),aAtt=(aa*wa+awayAvg*prior)/(wa+prior);
    const hDef=(hd*wh+awayAvg*prior)/(wh+prior),aDef=(ad*wa+homeAvg*prior)/(wa+prior);
    attack[norm(t)]=(hAtt/(homeAvg||1)+aAtt/(awayAvg||1))/2;
    defence[norm(t)]=(hDef/(awayAvg||1)+aDef/(homeAvg||1))/2;
  }
  const home=norm(fixture?.home),away=norm(fixture?.away);
  if(!attack[home]||!attack[away]||!defence[home]||!defence[away]||counts[teams.find(t=>norm(t)===home)]<8||counts[teams.find(t=>norm(t)===away)]<8)
    return {status:"unseen_or_undersampled_team",matches:valid.length,reason:"Для обеих команд требуется не менее восьми матчей в исторической выборке."};
  const lambdaHome=Math.min(5,Math.max(.05,homeAvg*attack[home]*defence[away]));
  const lambdaAway=Math.min(5,Math.max(.05,awayAvg*attack[away]*defence[home]));
  const matrix=[];let total=0,pHome=0,pDraw=0,pAway=0;
  for(let h=0;h<=15;h++)for(let a=0;a<=15;a++){const p=poissonPMF(h,lambdaHome)*poissonPMF(a,lambdaAway);matrix.push({h,a,p});total+=p}
  if(!(total>0)||!Number.isFinite(total))return {status:"invalid_distribution",matches:valid.length};
  for(const x of matrix){const p=x.p/total;if(x.h>x.a)pHome+=p;else if(x.h===x.a)pDraw+=p;else pAway+=p}
  return {status:"experimental",model:"league_scoped_time_weighted_shrunk_poisson",matches:valid.length,league:fixture.league||null,homeSample:counts[teams.find(t=>norm(t)===home)],awaySample:counts[teams.find(t=>norm(t)===away)],leagueHomeGoals:homeAvg,leagueAwayGoals:awayAvg,lambdaHome,lambdaAway,probabilities:[{selection:fixture.home,probability:pHome},{selection:"Draw",probability:pDraw},{selection:fixture.away,probability:pAway}],warning:"Экспериментальная Poisson-модель без обученного Dixon-Coles rho. Не является сигналом до отдельной league-specific walk-forward калибровки."};
}
export function bootstrapMeanCI(values,iterations=1000){
  const v=(values||[]).filter(Number.isFinite);if(v.length<2)return {low:null,high:null,n:v.length};
  let seed=918273;const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296};
  const means=[];for(let i=0;i<iterations;i++){let s=0;for(let j=0;j<v.length;j++)s+=v[Math.floor(rnd()*v.length)];means.push(s/v.length)}
  means.sort((a,b)=>a-b);return {low:means[Math.floor(iterations*.025)],high:means[Math.floor(iterations*.975)],n:v.length,iterations,method:"match-level percentile bootstrap; deterministic seed"};
}
export function simulateStrategy(candidates,results){
  const byEvent=new Map();
  for(const c of candidates||[]){
    const r=results?.[c.eventId];if(!r?.completed||!Array.isArray(r.scores)||!c.completeMarket)continue;
    const h=r.scores.find(x=>norm(x.name)===norm(r.home)),a=r.scores.find(x=>norm(x.name)===norm(r.away));
    if(!h||!a)continue;const hs=Number(h.score),as=Number(a.score);if(!Number.isFinite(hs)||!Number.isFinite(as))continue;
    const actual=hs===as?"draw":hs>as?r.home:r.away,odds=Number(c.firstOdds||c.bestOdds),p=Number(c.consensusProbability),edge=Number(c.edgeVsConsensus);
    if(!(odds>1&&p>0&&p<1))continue;
    const pick=norm(c.selection),won=pick===norm(actual)||(actual==="draw"&&["draw","tie","the draw"].includes(pick));
    if(!byEvent.has(c.eventId))byEvent.set(c.eventId,[]);
    byEvent.get(c.eventId).push({eventId:c.eventId,commenceTime:c.commenceTime,odds,probability:p,edge,won,selection:c.selection,market:"h2h"});
  }
  const all=[...byEvent.values()].flat(),filters={
    market_favourite:{test:x=>x.probability>=.5,rank:(a,b)=>b.probability-a.probability},
    market_underdog:{test:x=>x.probability<=.33,rank:(a,b)=>a.probability-b.probability},
    market_edge_2pct:{test:x=>x.edge>=.02,rank:(a,b)=>b.edge-a.edge},
    market_edge_5pct:{test:x=>x.edge>=.05,rank:(a,b)=>b.edge-a.edge},
    market_edge_10pct:{test:x=>x.edge>=.10,rank:(a,b)=>b.edge-a.edge}
  },out=[];
  for(const [name,rule] of Object.entries(filters)){
    const selected=[...new Map([...all.filter(rule.test)].sort(rule.rank).map(x=>[x.eventId,x])).values()].sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
    let bank=0,peak=0,maxDD=0,wins=0;const returns=[];
    for(const x of selected){const pnl=x.won?x.odds-1:-1;bank+=pnl;peak=Math.max(peak,bank);maxDD=Math.max(maxDD,peak-bank);if(x.won)wins++;returns.push(pnl)}
    const ci=bootstrapMeanCI(returns),split=chronologicalSplit(selected,.7),test=split.test,testPnl=test.reduce((s,x)=>s+(x.won?x.odds-1:-1),0);
    out.push({strategy:name,n:selected.length,wins,hitRate:selected.length?wins/selected.length:null,profitUnits:bank,roi:selected.length?bank/selected.length:null,maxDrawdownUnits:maxDD,meanUnitReturnCI:ci,walkForward:{train:split.train.length,test:test.length,testProfitUnits:testPnl,testROI:test.length?testPnl/test.length:null,cutoff:split.cutoff},status:"exploratory_market_baseline",note:"Рыночные вероятности, выборочная история, без комиссий и проскальзывания. Не независимая модель и не валидированный walk-forward прогноз."});
  }
  return out;
}

function resultForSelection(c,r){
  if(!r?.completed||!Array.isArray(r.scores)||!r.home||!r.away)return null;
  const h=r.scores.find(x=>norm(x.name)===norm(r.home)),a=r.scores.find(x=>norm(x.name)===norm(r.away));
  if(!h||!a)return null;
  const hs=Number(h.score),as=Number(a.score);if(!Number.isFinite(hs)||!Number.isFinite(as))return null;
  const actual=hs===as?"draw":hs>as?r.home:r.away;
  return norm(c.selection)===norm(actual)||(actual==="draw"&&norm(c.selection)==="draw");
}
function strategyMetrics(rows,{stake=1,commissionPct=2,slippageBps=50,startingBank=100}={}){
  const commission=Math.max(0,Math.min(20,commissionPct))/100,slippage=Math.max(0,Math.min(500,slippageBps))/10000;
  let bank=startingBank,peak=bank,maxDD=0,wins=0,profit=0,totalStake=0,ev=0,brier=0,logLoss=0;
  const returns=[],odds=[];
  for(const x of rows){
    const effectiveOdds=x.odds*(1-slippage),won=x.won;
    const gross=won?stake*(effectiveOdds-1):-stake,pnl=won?gross*(1-commission):gross;
    bank+=pnl;profit+=pnl;totalStake+=stake;peak=Math.max(peak,bank);maxDD=Math.max(maxDD,peak-bank);
    if(won)wins++;returns.push(pnl/stake);odds.push(x.odds);
    const p=Math.max(1e-9,Math.min(1-1e-9,x.probability));
    brier+=(p-(won?1:0))**2;logLoss+=-(won?Math.log(p):Math.log(1-p));
    ev+=p*(effectiveOdds-1)*(1-commission)-(1-p);
  }
  const n=rows.length,ci=bootstrapMeanCI(returns,2000);
  const calibration=calibrationSummary(rows),risk=sequentialRiskMetrics(rows,{stake,commissionPct,slippageBps,startingBank,maxStakePct:1,maxDailyLossPct:5});
  const stress=oddsStressTest(rows,{stake,commissionPct,slippageBps});
  const closingValue=closingValueSummary(rows);
  return {n,wins,losses:n-wins,hitRate:n?wins/n:null,profitUnits:profit,roi:totalStake?profit/totalStake:null,yield:totalStake?profit/totalStake:null,averageOdds:n?odds.reduce((a,b)=>a+b,0)/n:null,averageExpectedValue:n?ev/n:null,brier:n?brier/n:null,logLoss:n?logLoss/n:null,maxDrawdownUnits:maxDD,maxDrawdownPct:startingBank?maxDD/startingBank:null,endingBank:bank,meanReturnCI:ci,commissionPct,slippageBps,calibration:{ece:calibration.ece,mce:calibration.mce,n:calibration.n},risk:{maxLosingStreak:risk.maxLosingStreak,sharpeLike:risk.sharpeLike,sortinoLike:risk.sortinoLike,skippedByRiskControls:risk.skippedByRiskControls},stressTest:stress,clv:closingValue};
}
export function runStrategyLab(candidates,results,options={}){
  const opts={stake:1,commissionPct:2,slippageBps:50,startingBank:100,...options};
  const grouped=new Map();
  for(const c of candidates||[]){
    const first=c.quoteHistory?.[0]||{};
    const complete=first.completeMarket??c.completeMarket;
    const odds=Number(c.firstOdds||first.odds||c.bestOdds);
    const probability=Number(first.consensusProbability??c.consensusProbability);
    if(complete!==true||!(odds>1)||!Number.isFinite(probability))continue;
    const won=resultForSelection(c,results?.[c.eventId]);if(won===null)continue;
    const p=probability,edge=Number(first.edgeVsConsensus??c.edgeVsConsensus),time=Date.parse(c.commenceTime||"");
    if(!(p>0&&p<1&&Number.isFinite(time)))continue;
    const row={eventId:c.eventId,commenceTime:c.commenceTime,selection:c.selection,odds,probability:p,edge:Number.isFinite(edge)?edge:null,won};
    if(!grouped.has(c.eventId))grouped.set(c.eventId,[]);
    grouped.get(c.eventId).push(row);
  }
  const eventGroups=[...grouped.entries()].map(([eventId,rows])=>({eventId,commenceTime:rows[0].commenceTime,rows})).sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
  const split=chronologicalSplit(eventGroups,.7);
  const trainIds=new Set(split.train.map(x=>x.eventId)),testIds=new Set(split.test.map(x=>x.eventId));
  const definitions=[
    {id:"value_2pct",name:"Value ≥ 2%",description:"Преимущество лучшей цены над рыночным консенсусом от 2%.",test:x=>x.edge!==null&&x.edge>=.02},
    {id:"value_5pct",name:"Value ≥ 5%",description:"Строгий порог рыночного ценового преимущества от 5%.",test:x=>x.edge!==null&&x.edge>=.05},
    {id:"value_10pct",name:"Value ≥ 10%",description:"Высокий порог рыночного ценового преимущества от 10%.",test:x=>x.edge!==null&&x.edge>=.10},
    {id:"favourites",name:"Фавориты",description:"Рыночная вероятность от 55%, коэффициент не выше 2.00.",test:x=>x.probability>=.55&&x.odds<=2},
    {id:"underdog_value",name:"Аутсайдеры с value",description:"Вероятность до 35% и преимущество цены от 3%.",test:x=>x.probability<=.35&&x.edge!==null&&x.edge>=.03}
  ];
  const select=(groups,rule)=>groups.flatMap(g=>{
    const eligible=g.rows.filter(rule.test).sort((a,b)=>(b.edge??-Infinity)-(a.edge??-Infinity));
    return eligible.length?[eligible[0]]:[];
  });
  const strategies=definitions.map(d=>{
    const all=select(eventGroups,d),train=select(eventGroups.filter(g=>trainIds.has(g.eventId)),d),test=select(eventGroups.filter(g=>testIds.has(g.eventId)),d);
    return {id:d.id,name:d.name,description:d.description,all:strategyMetrics(all,opts),train:strategyMetrics(train,opts),test:strategyMetrics(test,opts),walkForward:{train:train.length,test:test.length,cutoff:split.cutoff,chronological:true},status:test.length>=30?"exploratory":"insufficient_test_sample",warning:"Фильтр применяется до выбора одного исхода на матч. Исторический тест рыночных сигналов, а не независимый прогноз; малая выборка не доказывает будущую прибыльность."};
  });
  return {status:"research_only",method:"chronological_70_30_match_level_walk_forward",source:"verified pre-match odds snapshots matched to verified final scores",options:opts,eligibleSettledEvents:eventGroups.length,split:{train:split.train.length,test:split.test.length,cutoff:split.cutoff,leakageSafe:split.leakageSafe},strategies,minimumTestEvents:30,readyForApproval:false,blockers:["Используются только полные рынки и подтверждённые результаты; выборка может быть мала.","Вероятность взята из рыночного консенсуса, а не независимой модели.","Нет проверенной истории closing odds для полноценного CLV.","Пока тестируется только H2H; возвраты и специальные рынки не включены.","Корреляции плеч экспрессов не моделируются; тестер не регистрирует ставки."]};
}
export function buildExperimentalSixLegCoupon(candidates,{now=Date.now(),maxQuoteAgeMinutes=20}={}){
  const byEvent=new Map();
  for(const c of candidates||[]){
    const kickoff=Date.parse(c.commenceTime||""),checked=Date.parse(c.checkedAt||""),quoted=Date.parse(c.quoteUpdatedAt||"");
    const odds=Number(c.bestOdds),p=Number(c.consensusProbability);
    if(!c.eventId||c.market!=="h2h"||c.completeMarket!==true||!(kickoff>now+5*60*1000)||
       !(odds>1)||!(p>0&&p<1)||!c.bookmaker||!Number.isFinite(checked)||
       now-checked>maxQuoteAgeMinutes*60000||checked>now+60000||
       !Number.isFinite(quoted)||now-quoted>maxQuoteAgeMinutes*60000||quoted>now+60000)continue;
    const row={eventId:String(c.eventId),sportKey:c.sportKey,sportTitle:c.sportTitle,
      event:c.event||String(c.home||"")+" — "+String(c.away||""),home:c.home,away:c.away,
      commenceTime:c.commenceTime,market:"h2h",selection:c.selection,odds,
      source:"The Odds API",bookmaker:c.bookmaker,checkedAt:c.checkedAt,quoteUpdatedAt:c.quoteUpdatedAt,
      marketConsensusProbability:p,completeMarket:true,classification:"EXPERIMENTAL — PAPER ONLY"};
    const previous=byEvent.get(row.eventId);
    if(!previous||row.marketConsensusProbability>previous.marketConsensusProbability)byEvent.set(row.eventId,row);
  }
  const legs=[...byEvent.values()].sort((a,b)=>b.marketConsensusProbability-a.marketConsensusProbability||
    Date.parse(a.commenceTime)-Date.parse(b.commenceTime)).slice(0,6);
  if(legs.length!==6)return {eligible:false,reason:"Недостаточно шести разных будущих событий с полной H2H-линией и свежими зафиксированными котировками.",qualifyingEvents:legs.length};
  const gate=evaluateSixLegCoupon(legs,{now,maxQuoteAgeMinutes});
  if(!gate.eligible)return {...gate,qualifyingEvents:legs.length};
  const totalOdds=legs.reduce((n,x)=>n*x.odds,1);
  const fingerprint=legs.map(x=>x.eventId).sort().join("|");
  return {eligible:true,mode:"paper_only",classification:"EXPERIMENTAL — PAPER ONLY",
    strategy:"market_favourite_consensus",strategyDescription:"На каждом матче выбран исход с наибольшей нормализованной рыночной вероятностью; это не независимый прогноз.",
    legs,totalOdds:Number(totalOdds.toFixed(8)),jointProbability:null,correlationValidated:false,
    fingerprint,createdAt:new Date(now).toISOString(),stake:1,currency:"EUR",
    warning:"Экспериментальный бумажный купон. Совместная вероятность и корреляции не валидированы; прибыльность не доказана. Реальные ставки запрещены."};
}
export function evaluateSixLegCoupon(legs,{now=Date.now(),maxQuoteAgeMinutes=20}={}){
  if(!Array.isArray(legs)||legs.length!==6)return {eligible:false,reason:"В экспрессе должно быть ровно шесть событий."};
  const ids=legs.map(x=>String(x.eventId||""));
  if(ids.some(x=>!x)||new Set(ids).size!==6)return {eligible:false,reason:"Нужны шесть уникальных ID событий."};
  const bad=legs.find(x=>!(Number(x.odds)>1)||!x.source||!x.checkedAt||!x.commenceTime||
    Date.parse(x.commenceTime)<=now+5*60*1000||x.market!=="h2h");
  if(bad)return {eligible:false,reason:"Есть событие без проверенного будущего времени, цены, источника или поддерживаемого рынка."};
  const stale=legs.find(x=>{const t=Date.parse(x.checkedAt),q=Date.parse(x.quoteUpdatedAt||x.checkedAt);return !Number.isFinite(t)||!Number.isFinite(q)||now-t>maxQuoteAgeMinutes*60000||now-q>maxQuoteAgeMinutes*60000||t>now+60000||q>now+60000;});
  if(stale)return {eligible:false,reason:"Котировка или время проверки устарели; требуется новый снимок."};
  if(legs.some(x=>x.completeMarket!==true))return {eligible:false,reason:"Нет полной линии H2H для каждого события."};
  if(legs.some(x=>!(Number(x.marketConsensusProbability)>0&&Number(x.marketConsensusProbability)<1)))return {eligible:false,reason:"Нет нормализованной рыночной вероятности для каждого плеча."};
  return {eligible:true,mode:"paper_only",classification:"EXPERIMENTAL — PAPER ONLY",jointProbability:null,correlationValidated:false,
    warning:"Допуск только в экспериментальный бумажный журнал. Рыночная вероятность не является независимым прогнозом; корреляции не валидированы."};
}
