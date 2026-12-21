const norm=s=>String(s||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/\b(fc|afc|cf|sc|club|football club)\b/g,"").replace(/[^a-z0-9]+/g," ").trim().replace(/\s+/g," ");
const pickKey=v=>{const s=String(v||"").trim().toLowerCase();if(["home","1","1x"].includes(s))return "home";if(["draw","x","tie"].includes(s))return "draw";if(["away","2"].includes(s))return "away";return null;};
const n=v=>{const x=Number(v);return Number.isFinite(x)?x:null;};
const bool=v=>{const s=String(v??"").trim().toLowerCase();if(["true","1","yes"].includes(s))return true;if(["false","0","no"].includes(s))return false;return null;};
const metric=rows=>{
 const z=rows.length;if(!z)return {n:0,wins:0,hitRate:null,brier:null,logLoss:null};
 let wins=0,brier=0,log=0;
 for(const r of rows){const p=[r.pHome,r.pDraw,r.pAway],actual=r.actual;wins+=r.predicted===actual?1:0;brier+=p.reduce((s,v,i)=>s+(v-(["home","draw","away"][i]===actual?1:0))**2,0);const pa=p[["home","draw","away"].indexOf(actual)];log-=Math.log(Math.max(1e-8,Math.min(1-1e-8,pa)));}
 return {n:z,wins,hitRate:wins/z,brier:brier/z,logLoss:log/z};
};
export function runFootInsightsJournal(rows,tipsRows=[]){
 const raw=rows||[];
 const mapped=raw.filter(r=>String(r.market||"").toLowerCase()==="1x2").map(r=>({
  kickoff:r.kickoff_utc||"",league:r.league||"Unknown",home:r.home_team||"",away:r.away_team||"",
  predicted:pickKey(r.predicted),actual:pickKey(r.actual),
  pHome:n(r.p_home),pDraw:n(r.p_draw),pAway:n(r.p_away),
  confidence:n(r.confidence),version:r.model_version||"Unknown",
  publishedAt:r.published_at||"",correctFlag:bool(r.correct),matchUrl:r.match_url||""
 }));
 const hasPublished=r=>Number.isFinite(Date.parse(r.publishedAt));
 const beforeKickoff=r=>hasPublished(r)&&Date.parse(r.publishedAt)<Date.parse(r.kickoff);
 const flagConsistent=r=>r.correctFlag===null||r.correctFlag===(r.predicted===r.actual);
 const valid=mapped.filter(r=>Number.isFinite(Date.parse(r.kickoff))&&r.home&&r.away&&r.predicted&&r.actual&&[r.pHome,r.pDraw,r.pAway].every(v=>v!==null&&v>=0&&v<=1)&&Math.abs(r.pHome+r.pDraw+r.pAway-1)<0.02&&beforeKickoff(r)&&flagConsistent(r));
 const sorted=valid.sort((a,b)=>Date.parse(a.kickoff)-Date.parse(b.kickoff));
 const cutoff=sorted.length?Math.floor(sorted.length*.7):0,train=sorted.slice(0,cutoff),test=sorted.slice(cutoff);
 const tipMap=new Map();
 for(const r of tipsRows){
  if(!["1","X","2"].includes(r.prediction_pick)||!["1","X","2"].includes(r.result)||["1","true"].includes(String(r.teams_reversed_after_logging||"").toLowerCase()))continue;
  const key=norm(r.home)+"|"+norm(r.away);
  if(!tipMap.has(key))tipMap.set(key,[]);
  tipMap.get(key).push(r);
 }
 const comparisons=[];
 for(const f of valid){
  const key=norm(f.home)+"|"+norm(f.away),candidates=tipMap.get(key)||[];
  const ft=Date.parse(f.kickoff);
  const t=candidates.filter(r=>Math.abs(Date.parse(r.kickoff_utc)-ft)<=6*60*60*1000).sort((a,b)=>Math.abs(Date.parse(a.kickoff_utc)-ft)-Math.abs(Date.parse(b.kickoff_utc)-ft))[0];
  if(!t)continue;
  const tipPick=t.prediction_pick==="1"?"home":t.prediction_pick==="X"?"draw":"away";
  const tipActual=t.result==="1"?"home":t.result==="X"?"draw":"away";
  const tipP=[n(t.fair_prob_home),n(t.fair_prob_draw),n(t.fair_prob_away)];
  if(tipP.some(v=>v===null||v<0||v>1))continue;
  const sum=tipP.reduce((a,b)=>a+b,0);if(sum<=0)continue;
  comparisons.push({
   kickoff:f.kickoff,match:f.home+" — "+f.away,league:f.league,
   footPick:f.predicted,tipPick,footProbability:f[({home:"pHome",draw:"pDraw",away:"pAway"})[f.predicted]],
   tipProbability:tipP[["home","draw","away"].indexOf(tipPick)]/sum,
   footWon:f.predicted===f.actual,tipWon:tipPick===tipActual,
   samePick:f.predicted===tipPick,actual:f.actual,
   footBrier:metric([f]).brier,
   tipBrier:(()=>{const p=tipP.map(v=>v/sum),a=tipActual;return p.reduce((s,v,i)=>s+(v-(["home","draw","away"][i]===a?1:0))**2,0);})()
  });
 }
 const scoreComparison=arr=>{
  const count=arr.length;if(!count)return {n:0,agreementRate:null,footHitRate:null,tipsHitRate:null,footBrier:null,tipsBrier:null};
  const deltas=arr.map(x=>x.footBrier-x.tipBrier),mean=deltas.reduce((a,b)=>a+b,0)/count,variance=count>1?deltas.reduce((a,b)=>a+(b-mean)**2,0)/(count-1):0,se=Math.sqrt(variance/count);
  return {n:count,agreementRate:arr.filter(x=>x.samePick).length/count,footHitRate:arr.filter(x=>x.footWon).length/count,tipsHitRate:arr.filter(x=>x.tipWon).length/count,footBrier:arr.reduce((s,x)=>s+x.footBrier,0)/count,tipsBrier:arr.reduce((s,x)=>s+x.tipBrier,0)/count,meanBrierDelta:mean,brierDeltaCI95:{low:mean-1.96*se,high:mean+1.96*se},hitRateDelta:arr.reduce((a,x)=>a+(Number(x.footWon)-Number(x.tipWon)),0)/count};
 };
 const compareSorted=comparisons.slice().sort((a,b)=>Date.parse(a.kickoff)-Date.parse(b.kickoff));
 const compareCut=compareSorted.length?Math.floor(compareSorted.length*.7):0;
 const group=(arr,key)=>{const m=new Map();for(const r of arr){if(!m.has(r[key]))m.set(r[key],[]);m.get(r[key]).push(r);}return [...m.entries()].map(([name,v])=>({name,...metric(v)})).sort((a,b)=>b.n-a.n).slice(0,12);};
 return {
  source:"FootInsights settled football predictions",sourceUrl:"https://huggingface.co/datasets/footinsights/football-predictions-settled",
  csvUrl:"https://footinsights.com/data/predictions.csv",license:"CC BY 4.0",
  attribution:"FootInsights (2026). FootInsights settled football predictions. https://doi.org/10.5281/zenodo.23471483",
  rawRows:raw.length,oneXTwoRows:mapped.length,eligibleRows:valid.length,excludedRows:mapped.length-valid.length,
  audit:{publishedBeforeKickoff:valid.length,missingPublishedAt:mapped.filter(r=>!hasPublished(r)).length,publishedAtOrAfterKickoff:mapped.filter(r=>hasPublished(r)&&!beforeKickoff(r)).length,correctFlagMismatch:mapped.filter(r=>!flagConsistent(r)).length,invalidProbabilities:mapped.filter(r=>[r.pHome,r.pDraw,r.pAway].some(v=>v===null||v<0||v>1)||Math.abs((r.pHome||0)+(r.pDraw||0)+(r.pAway||0)-1)>=0.02).length},
  dateFrom:sorted[0]?.kickoff||null,dateTo:sorted.at(-1)?.kickoff||null,
  split:{train:train.length,test:test.length,cutoff:test[0]?.kickoff||null},
  overall:metric(valid),train:metric(train),test:metric(test),
  byLeagueTest:group(test,"league"),
  comparison:{method:"Exact normalized home/away team names and kickoff within six hours. Both sources restricted to pre-kickoff 1X2 predictions; TipsAudit rows with reversed team order are excluded.",...scoreComparison(comparisons),train:scoreComparison(compareSorted.slice(0,compareCut)),test:scoreComparison(compareSorted.slice(compareCut)),comparisons:comparisons.slice().sort((a,b)=>Date.parse(b.kickoff)-Date.parse(a.kickoff)).slice(0,80)},
  recentPredictions:sorted.slice(-60).reverse().map(r=>({kickoff:r.kickoff,league:r.league,home:r.home,away:r.away,pick:r.predicted,probabilities:{home:r.pHome,draw:r.pDraw,away:r.pAway},actual:r.actual,won:r.predicted===r.actual,confidence:r.confidence,version:r.version,publishedAt:r.publishedAt,matchUrl:r.matchUrl})),
  methodology:"Only 1x2 rows with a complete probability triple summing to approximately one, a settled outcome, and a published_at timestamp before kickoff are scored. The correct flag is checked against predicted and actual. Brier is the mean multiclass sum-of-squared-errors; Log Loss uses the probability assigned to the actual result. Chronological 70/30 split by kickoff. Exact same-fixture comparison against TipsAudit uses a six-hour kickoff tolerance.",
  caveats:["Внешний независимый журнал; результаты не принадлежат QBA.","CC BY 4.0; указание источника обязательно.","Это футбольный 1X2 benchmark; нельзя сравнивать его агрегированный hit rate напрямую с multi-sport рынками Olympus.","Сравнение с TipsAudit ограничено точными совпадениями матчей и одинаковым рынком 1X2; коэффициенты и ROI здесь не рассчитываются.","Совпадение выбора с TipsAudit почти полное; поскольку ранее одиночные прогнозы TipsAudit совпадали с фаворитом рынка, это не является независимым подтверждением направления — скорее оба источника повторяют рыночный консенсус."]
 };
}
