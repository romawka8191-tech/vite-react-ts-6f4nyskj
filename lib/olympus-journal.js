// Independent external journal audit for Olympus Bets Analytics.
// Source license: CC BY 4.0. Attribution: Olympus Bets Analytics. Resolved Prediction Record.
// Probability metrics are computed from model_prob and binary result. Financial metrics use the publisher's units_won field as reported.
function parseCSV(input){
 const text=String(input||"").replace(/^\uFEFF/,"");const rows=[];let row=[],value="",quoted=false;
 for(let i=0;i<text.length;i++){const c=text[i];if(c==='"'&&quoted&&text[i+1]==='"'){value+='"';i++;}else if(c==='"')quoted=!quoted;else if(c===','&&!quoted){row.push(value);value="";}else if((c==="\n"||c==="\r")&&!quoted){if(c==="\r"&&text[i+1]==="\n")i++;row.push(value);value="";if(row.some(x=>x!==""))rows.push(row);row=[];}else value+=c;}
 if(value!==""||row.length){row.push(value);if(row.some(x=>x!==""))rows.push(row);}if(!rows.length)return [];
 const headers=rows.shift().map(x=>x.trim());return rows.map(values=>Object.fromEntries(headers.map((h,i)=>[h,values[i]??""])));
}
const outcomeOf=v=>{const s=String(v||"").trim().toLowerCase();if(["win","won","winner","w","1","true"].includes(s))return 1;if(["loss","lost","loser","lose","l","0","false"].includes(s))return 0;return null;};
const number=v=>{if(v===null||v===undefined||String(v).trim()==="")return null;const n=Number(v);return Number.isFinite(n)?n:null;};
function score(rows){
 const n=rows.length;if(!n)return {n:0,wins:0,losses:0,hitRate:null,brier:null,logLoss:null,ece:null};
 let wins=0,brier=0,log=0;const bins=Array.from({length:10},()=>({n:0,p:0,y:0}));
 for(const r of rows){const y=r.outcome,p=Math.max(1e-6,Math.min(1-1e-6,r.probability));wins+=y;brier+=(p-y)**2;log+=-(y*Math.log(p)+(1-y)*Math.log(1-p));const i=Math.min(9,Math.floor(p*10));bins[i].n++;bins[i].p+=p;bins[i].y+=y;}
 const ece=bins.reduce((s,b)=>s+(b.n/n)*(b.n?Math.abs(b.p/b.n-b.y/b.n):0),0);
 return {n,wins,losses:n-wins,hitRate:wins/n,brier:brier/n,logLoss:log/n,ece};
}
function financial(rows){
 const n=rows.length;if(!n)return {n:0,stakeUnits:0,reportedNetUnits:0,roi:null,maxDrawdownUnits:0};
 let stake=0,net=0,bank=0,peak=0,dd=0;
 for(const r of rows){stake+=r.units;net+=r.unitsWon;bank+=r.unitsWon;peak=Math.max(peak,bank);dd=Math.max(dd,peak-bank);}
 return {n,stakeUnits:stake,reportedNetUnits:net,roi:stake?net/stake:null,maxDrawdownUnits:dd};
}
export function runOlympusJournal(csvText){
 const raw=parseCSV(csvText);
 const mapped=raw.map(r=>({date:r.date||"",league:r.league||"Unknown",market:r.market||"Unknown",matchup:r.matchup||"",pick:r.pick||"",oddsAmerican:number(r.odds_american),probability:number(r.model_prob),outcome:outcomeOf(r.result),units:number(r.units),unitsWon:number(r.units_won),result:r.result||"",tier:r.tier||"Unknown",confidenceTier:r.confidence_tier||"Unknown",resolvedAt:r.resolved_at||""}));
 const valid=mapped.filter(r=>r.probability!==null&&r.probability>=0&&r.probability<=1&&r.outcome!==null&&r.matchup&&Number.isFinite(Date.parse(r.date)));
 const sorted=valid.sort((a,b)=>Date.parse(a.date)-Date.parse(b.date));
 const cutoff=sorted.length?Math.floor(sorted.length*.7):0;
 const train=sorted.slice(0,cutoff),test=sorted.slice(cutoff);
 const group=(rows,key,fn)=>{const m=new Map();for(const r of rows){const k=r[key]||"Unknown";if(!m.has(k))m.set(k,[]);m.get(k).push(r);}return [...m.entries()].map(([name,items])=>({name,...fn(items)})).sort((a,b)=>b.n-a.n).slice(0,12);};
 const settled=mapped.filter(r=>r.outcome!==null&&r.matchup&&Number.isFinite(Date.parse(r.date))&&r.units!==null&&r.units>0&&r.unitsWon!==null).sort((a,b)=>Date.parse(a.date)-Date.parse(b.date));
 const financialCut=settled.length?Math.floor(settled.length*.7):0;
 const financialTrain=settled.slice(0,financialCut),financialTest=settled.slice(financialCut);
 const pInvalid=r=>r.probability===null||r.probability<0||r.probability>1;
 const validProbability=r=>!pInvalid(r);
 const excludedReasons={
  missingProbability:mapped.filter(pInvalid).length,
  unresolvedOrVoidResult:mapped.filter(r=>validProbability(r)&&r.outcome===null).length,
  missingMatchup:mapped.filter(r=>validProbability(r)&&r.outcome!==null&&!r.matchup).length,
  invalidDate:mapped.filter(r=>validProbability(r)&&r.outcome!==null&&r.matchup&&!Number.isFinite(Date.parse(r.date))).length
 };
 const sampleExcluded=mapped.filter(r=>!(r.probability!==null&&r.probability>=0&&r.probability<=1&&r.outcome!==null&&r.matchup&&Number.isFinite(Date.parse(r.date)))).slice(0,12).map(r=>({date:r.date,league:r.league,market:r.market,matchup:r.matchup,result:r.result,modelProbability:r.probability}));
 const recent=[...sorted].slice(-60).reverse().map(r=>({date:r.date,league:r.league,market:r.market,matchup:r.matchup,pick:r.pick,oddsAmerican:r.oddsAmerican,modelProbability:r.probability,result:r.outcome?"Выигрыш":"Проигрыш",tier:r.tier,confidenceTier:r.confidenceTier,units:r.units,unitsWon:r.unitsWon}));
 return {
  source:"Olympus Bets Analytics — Resolved Prediction Record",
  sourceUrl:"https://app.olympus-bets.com/dataset",
  csvUrl:"https://app.olympus-bets.com/track_record.csv",
  license:"CC BY 4.0",
  attribution:"Olympus Bets Analytics. Resolved Prediction Record. https://app.olympus-bets.com/dataset",
  rawRows:raw.length,eligibleRows:valid.length,excludedRows:raw.length-valid.length,excludedReasons,sampleExcluded,
  dateFrom:sorted[0]?.date||null,dateTo:sorted.at(-1)?.date||null,
  split:{train:train.length,test:test.length,cutoff:test[0]?.date||null,chronological:true},
  overall:score(valid),train:score(train),test:score(test),
  bySport:group(valid,"league",score),byMarket:group(valid,"market",score),byTier:group(valid,"tier",score),byConfidenceTier:group(valid,"confidenceTier",score),byConfidenceTierTest:group(test,"confidenceTier",score),
  financial:{sourceField:"units_won",all:financial(settled),train:financial(financialTrain),test:financial(financialTest),bySport:group(settled,"league",financial),bySportTrain:group(financialTrain,"league",financial),bySportTest:group(financialTest,"league",financial),method:"Сумма поля units_won / сумма units. Это опубликованный финансовый результат источника; коэффициенты и комиссии независимо не пересчитывались."},
  settledRows:settled.length,
  recentPredictions:recent,
  importedAt:new Date().toISOString(),
  methodology:"Independent binary scoring from the published model_prob and result fields. Brier, log loss and ECE are calculated directly from the downloaded rows. A separate financial summary uses the source's units_won divided by units; this is reported as publisher-supplied accounting, not independently reconstructed from odds. Train/test is a chronological 70/30 split by event date.",
  caveats:[
   "Это внешний журнал другой организации, не прогнозы и не сделки агентов QBA.",
   "Описание источника заявляет, что прогнозы фиксируются до начала событий и включают проигрыши; QBA проверяет структуру и математическую согласованность CSV, но не имеет доступа к внутреннему неизменяемому журналу издателя.",
   "Показатели Brier, Log Loss и ECE оценивают качество вероятностей, а не прибыльность ставок.",
   "ROI по units_won отражает учётную колонку издателя; цены, комиссии и расчёт возвратов не пересчитаны независимо.",
   "Наличие разных видов спорта и рынков требует сегментации; агрегированный показатель не следует трактовать как качество каждого отдельного спорта."
  ]
 };
}
