// Quantitative market utilities adapted from documented public research patterns.
// No third-party source files are copied. This module is original implementation.
export function median(values){
  const a=values.filter(Number.isFinite).sort((x,y)=>x-y);
  if(!a.length)return null;
  const m=Math.floor(a.length/2);
  return a.length%2?a[m]:(a[m-1]+a[m])/2;
}
export function deVig(outcomes){
  const rows=(outcomes||[]).map(o=>({name:String(o.name||""),odds:Number(o.price)}))
    .filter(o=>o.name&&Number.isFinite(o.odds)&&o.odds>1);
  if(rows.length<2)return null;
  const raw=rows.map(o=>1/o.odds),overround=raw.reduce((a,b)=>a+b,0)-1;
  const proportional=raw.map(p=>p/(1+overround));
  let lo=0.01,hi=20;
  for(let i=0;i<80;i++){
    const mid=(lo+hi)/2,sum=raw.reduce((n,p)=>n+Math.pow(p,mid),0);
    if(sum>1)lo=mid;else hi=mid;
  }
  const exponent=(lo+hi)/2,powerRaw=raw.map(p=>Math.pow(p,exponent));
  const powerSum=powerRaw.reduce((a,b)=>a+b,0);
  const power=powerRaw.map(p=>p/powerSum);
  return rows.map((o,i)=>({name:o.name,odds:o.odds,rawProbability:raw[i],proportionalProbability:proportional[i],powerProbability:power[i],overround,exponent}));
}
export function analyzeH2H(event,checkedAt){
  const books=(event.bookmakers||[]).map(book=>{
    const market=(book.markets||[]).find(m=>m.key==="h2h");
    const outcomes=deVig(market?.outcomes||[]);
    return outcomes&&outcomes.length>=2?{name:book.title,updatedAt:book.last_update||null,outcomes}:null;
  }).filter(Boolean);
  const names=[...new Set(books.flatMap(b=>b.outcomes.map(o=>o.name)))];
  return names.map(name=>{
    const quotes=books.map(b=>({book:b.name,updatedAt:b.updatedAt,...b.outcomes.find(o=>o.name===name)})).filter(q=>q.odds>1);
    if(!quotes.length)return null;
    const best=quotes.reduce((a,b)=>b.odds>a.odds?b:a);
    const proportional=median(quotes.map(q=>q.proportionalProbability));
    const power=median(quotes.map(q=>q.powerProbability));
    const allComplete=books.every(b=>b.outcomes.length===names.length);
    return {
      eventId:event.id,sportKey:event.sport_key,sportTitle:event.sport_title,
      event:String(event.home_team||"")+" — "+String(event.away_team||""),
      home:event.home_team,away:event.away_team,commenceTime:event.commence_time,
      market:"h2h",selection:name,bestOdds:best.odds,bookmaker:best.book,
      quoteUpdatedAt:best.updatedAt,consensusProbability:proportional,
      powerConsensusProbability:power,fairOdds:proportional?1/proportional:null,
      edgeVsConsensus:proportional?proportional*best.odds-1:null,
      booksCompared:quotes.length,completeMarket:allComplete,
      marketOverroundMedian:median(books.map(b=>b.outcomes.find(o=>o.name===name)?.overround).filter(Number.isFinite)),
      checkedAt,interpretation:"Сравнение цены с рыночным консенсусом после снятия маржи; не независимый прогноз и не доказательство +EV.",
      quoteSet:quotes.map(q=>({book:q.book,odds:q.odds,updatedAt:q.updatedAt,proportionalProbability:q.proportionalProbability,powerProbability:q.powerProbability}))
    };
  }).filter(Boolean);
}
export function resolveFixture(a,b,windowHours=6){
  const norm=s=>String(s||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g," ").trim().replace(/\s+/g," ");
  if(!a||!b)return {matched:false,reason:"missing_event"};
  const direct=norm(a.home)===norm(b.home)&&norm(a.away)===norm(b.away);
  const swapped=norm(a.home)===norm(b.away)&&norm(a.away)===norm(b.home);
  const ta=Date.parse(a.commenceTime||""),tb=Date.parse(b.commenceTime||"");
  if(!direct&&!swapped)return {matched:false,reason:"team_identity_mismatch"};
  if(!Number.isFinite(ta)||!Number.isFinite(tb)||Math.abs(ta-tb)>windowHours*3600000)return {matched:false,reason:"kickoff_window_mismatch"};
  return {matched:true,orientation:direct?"same":"swapped",deltaMinutes:Math.round((tb-ta)/60000)};
}
export function chronologicalSplit(rows,trainFraction=0.7){
  const sorted=[...rows].filter(x=>Number.isFinite(Date.parse(x.commenceTime))).sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
  const cut=Math.floor(sorted.length*Math.max(0,Math.min(1,trainFraction)));
  return {train:sorted.slice(0,cut),test:sorted.slice(cut),cutoff:sorted[cut]?.commenceTime||null,leakageSafe:!sorted.slice(0,cut).some(x=>Date.parse(x.commenceTime)>=Date.parse(sorted[cut]?.commenceTime||"9999-12-31"))};
}
export function clv(openOdds,closeOdds){
  const a=Number(openOdds),b=Number(closeOdds);
  if(!(a>1&&b>1))return null;
  return b/a-1;
}

export function poissonPMF(k,lambda){
  if(k<0||!Number.isInteger(k)||!(lambda>=0))return 0;
  let p=Math.exp(-lambda);for(let i=1;i<=k;i++)p*=lambda/i;return p;
}
export function fitFootballModel(history,fixture){
  const valid=(history||[]).filter(x=>x&&x.home&&x.away&&x.home!==x.away&&Number.isFinite(Number(x.homeGoals))&&Number.isFinite(Number(x.awayGoals))&&Number(x.homeGoals)>=0&&Number(x.awayGoals)>=0);
  if(valid.length<30)return {status:"insufficient_history",matches:valid.length,required:30,reason:"Нужно минимум 30 завершённых матчей сопоставимой лиги; состав команд и счёт должны быть проверены."};
  const teams=[...new Set(valid.flatMap(x=>[x.home,x.away]))];
  const homeAvg=valid.reduce((s,x)=>s+Number(x.homeGoals),0)/valid.length;
  const awayAvg=valid.reduce((s,x)=>s+Number(x.awayGoals),0)/valid.length;
  const avg=(a,b)=>a.reduce((s,x)=>s+Number(x[b]),0)/a.length;
  const attack={},defence={},homeGames={},awayGames={};
  for(const t of teams){
    const h=valid.filter(x=>x.home===t),a=valid.filter(x=>x.away===t);
    homeGames[t]=h.length;awayGames[t]=a.length;
    const wh=h.length/(h.length+8),wa=a.length/(a.length+8),den=Math.max(.0001,wh+wa);
    const homeAttack=h.length?avg(h,"homeGoals")/(homeAvg||1):0,awayAttack=a.length?avg(a,"awayGoals")/(awayAvg||1):0;
    const homeDefence=h.length?avg(h,"awayGoals")/(awayAvg||1):0,awayDefence=a.length?avg(a,"homeGoals")/(homeAvg||1):0;
    attack[t]=(homeAttack*wh+awayAttack*wa)/den;
    defence[t]=(homeDefence*wh+awayDefence*wa)/den;
  }
  if(!attack[fixture.home]||!attack[fixture.away])return {status:"unseen_team",matches:valid.length,reason:"Одна из команд отсутствует в проверенной исторической выборке."};
  const lambdaHome=homeAvg*attack[fixture.home]*defence[fixture.away];
  const lambdaAway=awayAvg*attack[fixture.away]*defence[fixture.home];
  const maxGoals=10, matrix=[];
  let pHome=0,pDraw=0,pAway=0,total=0;
  for(let h=0;h<=maxGoals;h++)for(let a=0;a<=maxGoals;a++){
    let p=poissonPMF(h,lambdaHome)*poissonPMF(a,lambdaAway);
    if(h===0&&a===0)p*=1-lambdaHome*lambdaAway*0.05;
    if(h===0&&a===1)p*=1+lambdaHome*0.05;
    if(h===1&&a===0)p*=1+lambdaAway*0.05;
    if(h===1&&a===1)p*=1-0.05;
    matrix.push({homeGoals:h,awayGoals:a,p});total+=p;
  }
  for(const x of matrix){const p=x.p/total;if(x.homeGoals>x.awayGoals)pHome+=p;else if(x.homeGoals===x.awayGoals)pDraw+=p;else pAway+=p}
  return {status:"experimental",model:"regularized_team_strength_poisson_dc_approx",matches:valid.length,leagueHomeGoals:homeAvg,leagueAwayGoals:awayAvg,lambdaHome,lambdaAway,probabilities:[{selection:fixture.home,probability:pHome},{selection:"Draw",probability:pDraw},{selection:fixture.away,probability:pAway}],warning:"Экспериментальная модель с простой регуляризацией и приближённой low-score correction; не использовать как независимую оценку до league-specific walk-forward калибровки."};
}
export function bootstrapMeanCI(values,iterations=1000){
  const v=values.filter(Number.isFinite);if(v.length<2)return {low:null,high:null,n:v.length};
  let seed=918273;const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296};
  const means=[];for(let i=0;i<iterations;i++){let s=0;for(let j=0;j<v.length;j++)s+=v[Math.floor(rnd()*v.length)];means.push(s/v.length)}
  means.sort((a,b)=>a-b);return {low:means[Math.floor(iterations*.025)],high:means[Math.floor(iterations*.975)],n:v.length,iterations,method:"match-level percentile bootstrap; deterministic seed"};
}
export function simulateStrategy(candidates,results,strategy){
  const byEvent=new Map();
  for(const c of candidates||[]){
    const r=results?.[c.eventId];if(!r?.completed||!Array.isArray(r.scores)||!c.completeMarket)continue;
    const h=r.scores.find(x=>String(x.name||"").toLowerCase()===String(r.home||"").toLowerCase());
    const a=r.scores.find(x=>String(x.name||"").toLowerCase()===String(r.away||"").toLowerCase());
    if(!h||!a)continue;
    const hs=Number(h.score),as=Number(a.score);if(!Number.isFinite(hs)||!Number.isFinite(as))continue;
    const actual=hs===as?"draw":hs>as?r.home:r.away;
    const odds=Number(c.firstOdds||c.bestOdds),p=Number(c.consensusProbability),edge=Number(c.edgeVsConsensus);
    if(!(odds>1&&p>0&&p<1))continue;
    const pick=String(c.selection||"").toLowerCase(),isWin=pick===String(actual).toLowerCase()||(actual==="draw"&&["draw","tie","the draw"].includes(pick));
    const key=c.eventId;
    if(!byEvent.has(key))byEvent.set(key,[]);
    byEvent.get(key).push({eventId:key,commenceTime:c.commenceTime,odds,probability:p,edge,won:isWin,selection:c.selection,market:"h2h"});
  }
  const all=[...byEvent.values()].flat();
  const filters={
    "market_favourite":{test:x=>x.probability>=.5,rank:(a,b)=>b.probability-a.probability},
    "market_underdog":{test:x=>x.probability<=.33,rank:(a,b)=>a.probability-b.probability},
    "market_edge_2pct":{test:x=>x.edge>=.02,rank:(a,b)=>b.edge-a.edge},
    "market_edge_5pct":{test:x=>x.edge>=.05,rank:(a,b)=>b.edge-a.edge},
    "market_edge_10pct":{test:x=>x.edge>=.10,rank:(a,b)=>b.edge-a.edge}
  };
  const out=[];
  for(const [name,rule] of Object.entries(filters)){
    const selected=[...new Map([...all.filter(rule.test)].sort(rule.rank).map(x=>[x.eventId,x])).values()].sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
    let bank=0,peak=0,maxDD=0,wins=0;
    const returns=[];
    for(const x of selected){const pnl=x.won?x.odds-1:-1;bank+=pnl;peak=Math.max(peak,bank);maxDD=Math.max(maxDD,peak-bank);if(x.won)wins++;returns.push(pnl)}
    const ci=bootstrapMeanCI(returns);
    const split=chronologicalSplit(selected,.7);
    const test=split.test;const testPnl=test.reduce((s,x)=>s+(x.won?x.odds-1:-1),0);
    out.push({strategy:name,n:selected.length,wins,hitRate:selected.length?wins/selected.length:null,profitUnits:bank,roi:selected.length?bank/selected.length:null,maxDrawdownUnits:maxDD,meanUnitReturnCI:ci,walkForward:{train:split.train.length,test:test.length,testProfitUnits:testPnl,testROI:test.length?testPnl/test.length:null,cutoff:split.cutoff},status:"exploratory_market_baseline",note:"Рыночные вероятности — не независимый прогноз; selection-level outcomes correlated by event. Не допускать к экспрессам."});
  }
  return out;
}
export function evaluateSixLegCoupon(legs){
  if(!Array.isArray(legs)||legs.length!==6)return {eligible:false,reason:"В экспрессе должно быть ровно шесть событий."};
  const ids=legs.map(x=>String(x.eventId||""));
  if(ids.some(x=>!x)||new Set(ids).size!==6)return {eligible:false,reason:"Нужны шесть уникальных подтверждённых ID событий."};
  const bad=legs.find(x=>!(Number(x.odds)>1)||!x.source||!x.checkedAt||!x.commenceTime||Date.parse(x.commenceTime)<=Date.now()||x.market!=="h2h");
  if(bad)return {eligible:false,reason:"Есть событие без проверенного будущего времени, цены, источника или поддерживаемого рынка."};
  if(legs.some(x=>!x.completeMarket||!Number.isFinite(Number(x.independentProbability))))return {eligible:false,reason:"Нет полной линии и независимой, проверенной вероятности для каждого плеча."};
  return {eligible:false,reason:"Шесть событий прошли базовую проверку, но совместная вероятность и корреляции ещё не валидированы. Shield остаётся закрытым.",jointProbability:null};
}
