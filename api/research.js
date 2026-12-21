import { get } from "@vercel/blob";
import { median, resolveFixture, chronologicalSplit, clv } from "./quant.js";
const PATH="quantum-betting-analytics/agents-state.json";
async function read(){
  const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});
  if(!b)return {candidates:[],results:{}};
  return JSON.parse(await new Response(b.stream).text());
}
function report(s){
  const rows=s.candidates||[],groups=new Map();
  for(const c of rows){if(!groups.has(c.eventId))groups.set(c.eventId,[]);groups.get(c.eventId).push(c)}
  const settled=[];
  for(const [eventId,items] of groups){
    const result=s.results?.[eventId];
    if(!result?.completed||!Array.isArray(result.scores))continue;
    const home=result.scores.find(x=>String(x.name||"").toLowerCase()===String(result.home||"").toLowerCase());
    const away=result.scores.find(x=>String(x.name||"").toLowerCase()===String(result.away||"").toLowerCase());
    if(!home||!away||!Number.isFinite(Number(home.score))||!Number.isFinite(Number(away.score)))continue;
    const actual=Number(home.score)===Number(away.score)?"draw":Number(home.score)>Number(away.score)?result.home:result.away;
    const usable=items.filter(x=>x.completeMarket&&Number.isFinite(Number(x.consensusProbability)));
    if(usable.length<2)continue;
    const actualRow=usable.find(x=>String(x.selection).toLowerCase()===String(actual).toLowerCase()||
      (actual==="draw"&&["draw","tie","the draw"].includes(String(x.selection).toLowerCase())));
    if(!actualRow)continue;
    const probs=usable.map(x=>Math.max(0,Number(x.consensusProbability))),sum=probs.reduce((a,b)=>a+b,0);
    if(!(sum>0))continue;
    const normalized=probs.map(p=>p/sum),idx=usable.indexOf(actualRow);
    settled.push({eventId,commenceTime:items[0].commenceTime,brier:normalized.reduce((n,p,i)=>n+(p-(i===idx?1:0))**2,0),logLoss:-Math.log(Math.max(1e-15,normalized[idx]))});
  }
  const times=rows.map(c=>c.quoteHistory||[{odds:c.bestOdds,checkedAt:c.checkedAt}]).flat();
  const validTimes=times.map(x=>x.checkedAt).filter(Boolean);
  const quoteAges=rows.map(c=>Date.now()-Date.parse(c.quoteUpdatedAt||c.checkedAt)).filter(Number.isFinite).map(x=>Math.max(0,x)/60000);
  const split=chronologicalSplit(settled,0.7);
  const avg=(key)=>settled.length?settled.reduce((n,x)=>n+x[key],0)/settled.length:null;
  return {
    status:"research_only",sourceRows:rows.length,uniqueEvents:groups.size,
    quoteSnapshots:times.length,settledCalibrationEvents:settled.length,
    brierScore:avg("brier"),logLoss:avg("logLoss"),
    medianQuoteAgeMinutes:median(quoteAges),
    oldestSnapshot:validTimes.length?validTimes.sort()[0]:null,
    chronologicalEvaluation:{trainEvents:split.train.length,testEvents:split.test.length,cutoff:split.cutoff,leakageSafe:split.leakageSafe},
    clvFunctionAvailable:true,fixtureResolverAvailable:true,
    backtestStatus:"not_ready",
    blockers:["Нет достаточной выборки завершённых событий с полным набором рыночных исходов.","Нет независимых исторических модельных прогнозов, зафиксированных до начала матчей.","Нет надёжной истории closing odds для CLV по каждой записи.","Нет проверенной стратегии купонов и правил расчёта всех рынков."],
    safeguards:["Никаких случайных train/test-разбиений для временных рядов.","Бутстрэп должен ресемплировать матчи, а не отдельные коррелированные исходы.","ROI, yield, hit rate и drawdown не публикуются до корректной симуляции ставок и settlement.","Рыночная вероятность не считается независимым прогнозом."]
  };
}
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  try{return res.status(200).json({ok:true,report:report(await read())})}
  catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)})}
}
