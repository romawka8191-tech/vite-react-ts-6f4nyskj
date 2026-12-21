// QBA quantitative utilities. Market-derived probabilities are never labelled independent model forecasts.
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
export function evaluateSixLegCoupon(legs){
  if(!Array.isArray(legs)||legs.length!==6)return {eligible:false,reason:"В экспрессе должно быть ровно шесть событий."};
  const ids=legs.map(x=>String(x.eventId||""));
  if(ids.some(x=>!x)||new Set(ids).size!==6)return {eligible:false,reason:"Нужны шесть уникальных подтверждённых ID событий."};
  const bad=legs.find(x=>!(Number(x.odds)>1)||!x.source||!x.checkedAt||!x.commenceTime||Date.parse(x.commenceTime)<=Date.now()||x.market!=="h2h");
  if(bad)return {eligible:false,reason:"Есть событие без проверенного будущего времени, цены, источника или поддерживаемого рынка."};
  const invalid=legs.find(x=>typeof x.independentProbability!=="number"||!Number.isFinite(x.independentProbability)||x.independentProbability<=0||x.independentProbability>=1);
  if(invalid)return {eligible:false,reason:"Нет числовой независимой вероятности в диапазоне (0,1) для каждого плеча."};
  if(legs.some(x=>!x.completeMarket))return {eligible:false,reason:"Нет полной линии для каждого события."};
  return {eligible:false,reason:"Базовые проверки пройдены, но совместная вероятность и корреляции ещё не валидированы. Shield остаётся закрытым.",jointProbability:null};
}
