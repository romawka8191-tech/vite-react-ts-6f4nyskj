import { parseCSV } from "./historical-sample.js";
const VALID_PICKS=new Set(["1","X","2","1X","12","X2"]);
const probabilityFor=row=>{
  const p={1:Number(row.fair_prob_home),X:Number(row.fair_prob_draw),2:Number(row.fair_prob_away)};
  const values=[...row.prediction_pick].map(k=>p[k]);
  if(values.some(x=>!Number.isFinite(x)||x<0||x>1))return null;
  return values.reduce((a,b)=>a+b,0);
};
const didWin=row=>row.prediction_pick.split("").includes(row.result);
const qbaMarketFavorite=row=>{
  const p={1:Number(row.fair_prob_home),X:Number(row.fair_prob_draw),2:Number(row.fair_prob_away)};
  const pick=Object.entries(p).filter(([,v])=>Number.isFinite(v)).sort((a,b)=>b[1]-a[1])[0]?.[0]||null;
  const odds=Number(pick==="1"?row.best_soft_home:pick==="X"?row.best_soft_draw:row.best_soft_away);
  return {pick,probability:pick?p[pick]:null,odds:Number.isFinite(odds)&&odds>1?odds:null,won:pick===row.result};
};
const baselineMetric=rows=>{
  let wins=0,profit=0,bank=0,peak=0,drawdown=0,oddsTotal=0,n=0;
  for(const row of rows){
    const b=qbaMarketFavorite(row);if(!b.pick||!b.odds)continue;
    const pnl=b.won?b.odds-1:-1;wins+=b.won?1:0;profit+=pnl;bank+=pnl;peak=Math.max(peak,bank);drawdown=Math.max(drawdown,peak-bank);oddsTotal+=b.odds;n++;
  }
  return {n,wins,losses:n-wins,hitRate:n?wins/n:null,profitUnits:profit,roi:n?profit/n:null,averageOdds:n?oddsTotal/n:null,maxDrawdownUnits:drawdown};
};
const metric=rows=>{
  let wins=0,profit=0,bank=0,peak=0,drawdown=0,clvTotal=0,clvN=0,clvPositive=0,probTotal=0;
  for(const row of rows){
    const won=didWin(row),odds=Number(row.prediction_odds_taken),ret=won?odds-1:-1;
    wins+=won?1:0;profit+=ret;bank+=ret;peak=Math.max(peak,bank);drawdown=Math.max(drawdown,peak-bank);
    const p=probabilityFor(row);if(p!==null)probTotal+=p;
    const clv=Number(row.prediction_clv_pct);if(row.prediction_clv_pct!==""&&Number.isFinite(clv)){clvTotal+=clv;clvN++;if(clv>0)clvPositive++;}
  }
  const n=rows.length;
  return {n,wins,losses:n-wins,hitRate:n?wins/n:null,profitUnits:profit,roi:n?profit/n:null,averageOdds:n?rows.reduce((s,r)=>s+Number(r.prediction_odds_taken),0)/n:null,averageMarketProbability:n?probTotal/n:null,maxDrawdownUnits:drawdown,meanClvPct:clvN?clvTotal/clvN:null,positiveClvRate:clvN?clvPositive/clvN:null};
};
export function runTipsAuditBenchmark(csvText){
  const rows=parseCSV(csvText);
  const all=rows.filter(r=>VALID_PICKS.has(r.prediction_pick)&&["1","X","2"].includes(r.result)&&!r.void_reason&&Number(r.prediction_odds_taken)>1&&Number.isFinite(Date.parse(r.kickoff_utc))&&["0","1"].includes(r.prediction_won));
  const mismatches=all.filter(r=>didWin(r)!==(r.prediction_won==="1"));
  const clean=all.filter(r=>didWin(r)===(r.prediction_won==="1")).sort((a,b)=>Date.parse(a.kickoff_utc)-Date.parse(b.kickoff_utc));
  const cutoff=clean.length?Date.parse(clean[Math.floor(clean.length*.7)].kickoff_utc):null;
  const train=cutoff===null?[]:clean.filter(r=>Date.parse(r.kickoff_utc)<cutoff);
  const test=cutoff===null?[]:clean.filter(r=>Date.parse(r.kickoff_utc)>=cutoff);
  const singleRows=clean.filter(r=>r.prediction_pick.length===1);
  const doubleRows=clean.filter(r=>r.prediction_pick.length===2);
  const strategies=[
    {id:"all_picks",name:"Все зарегистрированные прогнозы",description:"Все одиночные исходы и двойные шансы из внешнего публичного журнала.",test:()=>true},
    {id:"single_1x2",name:"Только 1 / X / 2",description:"Одиночные исходы без двойного шанса.",test:r=>r.prediction_pick.length===1},
    {id:"double_chance",name:"Двойной шанс",description:"Только 1X, 12 и X2.",test:r=>r.prediction_pick.length===2},
    {id:"market_p65",name:"Рыночная вероятность ≥65%",description:"Вероятность выбранного исхода/двойного шанса по fair probabilities источника не ниже 65%.",test:r=>(probabilityFor(r)??0)>=.65},
    {id:"market_p75",name:"Рыночная вероятность ≥75%",description:"Вероятность выбранного исхода/двойного шанса по fair probabilities источника не ниже 75%.",test:r=>(probabilityFor(r)??0)>=.75}
  ];
  return {
    source:"TipsAudit public track record",
    sourceUrl:"https://github.com/tipsaudit/track-record-public",
    datasetUrl:"https://github.com/tipsaudit/track-record-public/blob/main/datasets/tipsaudit-predictions-all.csv",
    license:"CC BY 4.0",
    attribution:"TipsAudit public track record dataset, CC BY 4.0. Source: https://tipsaudit.com",
    sourceRows:rows.length,eligibleRows:clean.length,voidRows:rows.filter(r=>!!r.void_reason||!r.result).length,
    mismatchedOutcomeRows:mismatches.length,reversedTeamRows:clean.filter(r=>r.teams_reversed_after_logging==="1").length,
    dateFrom:clean[0]?.kickoff_utc||null,dateTo:clean.at(-1)?.kickoff_utc||null,
    importedAt:new Date().toISOString(),
    methodology:"Flat 1-unit stake per recorded pick, actual prediction_odds_taken, result graded from the published 1/X/2 result. Chronological 70/30 split by kickoff. No commission or slippage deducted.",
    split:{train:train.length,test:test.length,cutoff:cutoff===null?null:new Date(cutoff).toISOString(),chronological:true},
    recentPredictions:clean.slice(-60).reverse().map(r=>({
      id:r.id,kickoff:r.kickoff_utc,league:r.league,country:r.country,
      home:r.home,away:r.away,pick:r.prediction_pick,
      odds:Number(r.prediction_odds_taken),
      probability:probabilityFor(r),
      probabilities:{home:Number(r.fair_prob_home),draw:Number(r.fair_prob_draw),away:Number(r.fair_prob_away)},
      qbaMarketFavorite:qbaMarketFavorite(r),result:r.result,won:didWin(r),clvPct:r.prediction_clv_pct===""?null:Number(r.prediction_clv_pct),
      sourceRecordHash:r.record_hash
    })),
    headToHead:{
      comparisonMethod:"QBA market-favorite replay on the same TipsAudit fixtures; favorite is the maximum Pinnacle fair probability, price is the source best-soft price. This is a market baseline, not a stored independent QBA prediction.",
      externalJournal:{all:metric(clean),train:metric(train),test:metric(test)},
      qbaMarketFavorite:{all:baselineMetric(clean),train:baselineMetric(train),test:baselineMetric(test)},
      pickAgreement:{n:clean.length,singlePickCount:singleRows.length,doubleChanceCount:doubleRows.length,exactSinglePicks:singleRows.filter(r=>r.prediction_pick===qbaMarketFavorite(r).pick).length,singleExactFavoriteRate:singleRows.length?singleRows.filter(r=>r.prediction_pick===qbaMarketFavorite(r).pick).length/singleRows.length:null,externalPickIncludesFavorite:clean.filter(r=>{const f=qbaMarketFavorite(r);return !!f.pick&&r.prediction_pick.includes(f.pick)}).length,allPicksContainFavoriteRate:clean.length?clean.filter(r=>{const f=qbaMarketFavorite(r);return !!f.pick&&r.prediction_pick.includes(f.pick)}).length/clean.length:null},
      byPickType:{
        singles:{externalJournal:{all:metric(singleRows),train:metric(train.filter(r=>r.prediction_pick.length===1)),test:metric(test.filter(r=>r.prediction_pick.length===1))},qbaMarketFavorite:{all:baselineMetric(singleRows),train:baselineMetric(train.filter(r=>r.prediction_pick.length===1)),test:baselineMetric(test.filter(r=>r.prediction_pick.length===1))}},
        doubleChance:{externalJournal:{all:metric(doubleRows),train:metric(train.filter(r=>r.prediction_pick.length===2)),test:metric(test.filter(r=>r.prediction_pick.length===2))},qbaMarketFavorite:{all:baselineMetric(doubleRows),train:baselineMetric(train.filter(r=>r.prediction_pick.length===2)),test:baselineMetric(test.filter(r=>r.prediction_pick.length===2))}}
      },
      externalWinsVsBaseline:clean.filter(r=>didWin(r)&&!qbaMarketFavorite(r).won).length,
      baselineWinsVsExternal:clean.filter(r=>!didWin(r)&&qbaMarketFavorite(r).won).length
    },
    overall:metric(clean),
    strategies:strategies.map(s=>({id:s.id,name:s.name,description:s.description,all:metric(clean.filter(s.test)),train:metric(train.filter(s.test)),test:metric(test.filter(s.test))})),
    caveats:[
      "Это независимый внешний публичный журнал прогнозов TipsAudit, а не сделки или прогнозы агентов QBA.",
      "Период данных ограничен опубликованной выборкой 2026 года; это не многолетний архив всех матчей и рынков.",
      "fair probabilities в источнике рассчитаны из котировок Pinnacle; это рыночная вероятность, не независимая модель QBA.",
      "Результаты рассчитаны по записанным коэффициентам до комиссий и проскальзывания; двойные шансы сохранены как отдельный тип ставки.",
      "Пять строк с изменённым порядком команд сохранены в исходном порядке источника; результат и выбор сверяются по кодам 1/X/2."
    ]
  };
}
