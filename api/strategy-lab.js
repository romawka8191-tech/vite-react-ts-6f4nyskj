import { get, put } from "@vercel/blob";
import { runStrategyLab } from "./quant.js";
import { buildHistoricalSample } from "./historical-sample.js";
const PATH="quantum-betting-analytics/agents-state.json";
const HIST_PATH="quantum-betting-analytics/historical-sharpapi-2026-v2.json";
const HIST_URL="https://raw.githubusercontent.com/Sharp-API/SharpAPI-Sample-Data/main/data/worldcup_2026_odds_snapshot.csv";
async function read(){
  const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});
  if(!b)return {candidates:[],results:{}};
  return JSON.parse(await new Response(b.stream).text());
}
async function loadHistorical(){
  try{
    const b=await get(HIST_PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});
    if(b)return JSON.parse(await new Response(b.stream).text());
  }catch(e){
    if(!/not found|does not exist|404/i.test(String(e?.message||e)))throw e;
  }
  const response=await fetch(HIST_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
  if(!response.ok)throw Error("Не удалось получить лицензированный архив SharpAPI: HTTP "+response.status);
  const sample=buildHistoricalSample(await response.text());
  if(!sample.events.length)throw Error("В архиве не найдены полные подтверждаемые рынки для тестового набора.");
  await put(HIST_PATH,JSON.stringify(sample),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
  return sample;
}
const number=(v,d,min,max)=>{const n=Number(v);return Number.isFinite(n)?Math.max(min,Math.min(max,n)):d};
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  try{
    const [s,historical]=await Promise.all([read(),loadHistorical()]);
    const options={
      stake:number(req.query?.stake,1,.01,1000),
      commissionPct:number(req.query?.commission,2,0,20),
      slippageBps:number(req.query?.slippage,50,0,500),
      startingBank:number(req.query?.bank,100,1,1000000)
    };
    const candidates=[...(historical.candidates||[]),...(s.candidates||[])];
    const results={...(historical.results||{}),...(s.results||{})};
    const report=runStrategyLab(candidates,results,options);
    report.dataSources={
      historical:{source:historical.source,sourceUrl:historical.sourceUrl,license:historical.license,attribution:historical.attribution,importedAt:historical.importedAt,sourceRows:historical.sourceRows,eligibleRows:historical.eligibleRows,events:historical.events,candidateRows:historical.candidates?.length||0},
      liveCollection:{observations:s.candidates?.length||0,uniqueEvents:new Set((s.candidates||[]).map(x=>x.eventId)).size,verifiedResults:Object.keys(s.results||{}).length}
    };
    report.sampleWarnings=[
      "Лицензированный архивный пилот содержит только два завершённых матча ЧМ-2026; результаты стратегий не являются статистически значимыми.",
      "Исторический файл — один предматчевый снимок котировок, а не временной ряд открытия/закрытия.",
      "В архивном пилоте тестируется только полный трёхисходный moneyline; прочие рынки не включены."
    ];
    report.blockers.push("Для статистической оценки каждой стратегии требуется минимум 30 out-of-sample матчей; текущий лицензированный пилот существенно меньше.");
    report.source="SharpAPI CC BY 4.0 World Cup sample + current QBA snapshots with verified settlements";
    return res.status(200).json({ok:true,report});
  }catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}
