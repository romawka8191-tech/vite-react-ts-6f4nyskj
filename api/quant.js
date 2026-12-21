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
