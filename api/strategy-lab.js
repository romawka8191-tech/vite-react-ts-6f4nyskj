import { get, put } from "@vercel/blob";
import { runStrategyLab } from "./quant.js";
import { buildHistoricalSample, parseCSV } from "./historical-sample.js";
import { compareTipsAuditPredictions } from "../lib/prediction-comparison.js";
import { runTipsAuditBenchmark } from "./external-benchmark.js";
import { runOlympusJournal } from "../lib/olympus-journal.js";
import { runFootInsightsJournal } from "../lib/footinsights-journal.js";
import { engineRegistry, excludedSources } from "../lib/engine-registry.js";
import { buildEngineAdapterRequest, adapterManifest } from "../lib/engine-adapter.js";
const PATH="quantum-betting-analytics/agents-state.json";
const HIST_PATH="quantum-betting-analytics/historical-sharpapi-2026-v2.json";
const HIST_URL="https://raw.githubusercontent.com/Sharp-API/SharpAPI-Sample-Data/main/data/worldcup_2026_odds_snapshot.csv";
const TIPS_CSV_PATH="quantum-betting-analytics/tipsaudit-predictions-all.csv";
const TIPS_REPORT_PATH="quantum-betting-analytics/tipsaudit-benchmark-report.json";
const TIPS_URL="https://raw.githubusercontent.com/tipsaudit/track-record-public/main/datasets/tipsaudit-predictions-all.csv";
const OLYMPUS_PATH="quantum-betting-analytics/olympus-track-record-cache.json";
const OLYMPUS_URL="https://app.olympus-bets.com/track_record.csv";
const FOOTINSIGHTS_PATH="quantum-betting-analytics/footinsights-predictions-cache.json";
const FOOTINSIGHTS_URL="https://footinsights.com/data/predictions.csv";
const PYTHON_RUNNER_URL="https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/runner-results/latest.json";
const MULTISPORT_REPORT_URL="https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/multisport-results/multisport.json";
const MULTISPORT_MODEL_URL="https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/multisport-model-results/multisport-model.json";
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
async function loadTipsAudit(refresh=false){
  let csv="";
  if(!refresh){
    const stored=await get(TIPS_CSV_PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});
    if(stored)csv=await new Response(stored.stream).text();
  }
  if(!csv||refresh){
    const response=await fetch(TIPS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
    if(!response.ok)throw Error("Не удалось получить архив TipsAudit: HTTP "+response.status);
    csv=await response.text();
    await put(TIPS_CSV_PATH,csv,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"text/csv"});
  }
  const report=runTipsAuditBenchmark(csv);
  await put(TIPS_REPORT_PATH,JSON.stringify(report),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
  return {report,csv};
}
async function loadOlympusJournal(refresh=false){
 let cache=null;
 if(!refresh){
  try{const b=await get(OLYMPUS_PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});if(b)cache=JSON.parse(await new Response(b.stream).text());}catch(e){if(!/not found|does not exist|404/i.test(String(e?.message||e)))throw e;}
 }
 const fresh=cache?.csv&&Date.now()-Date.parse(cache.fetchedAt||"")<12*60*60*1000;
 let csv=fresh?cache.csv:"";
 if(!csv){
  const response=await fetch(OLYMPUS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
  if(!response.ok){if(cache?.csv)csv=cache.csv;else throw Error("Не удалось получить Olympus track_record.csv: HTTP "+response.status);}
  else{
   csv=await response.text();
   const required=["date","league","market","matchup","model_prob","result","units_won"];
   const header=csv.split(/\\r?\\n/,1)[0]||"";
   if(required.some(k=>!header.split(",").includes(k)))throw Error("Формат Olympus CSV не совпал с опубликованной схемой; импорт остановлен.");
   await put(OLYMPUS_PATH,JSON.stringify({fetchedAt:new Date().toISOString(),csv}),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
  }
 }
 return runOlympusJournal(csv);
}
async function loadFootInsights(refresh=false){
 let cache=null;
 if(!refresh){
  try{const b=await get(FOOTINSIGHTS_PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});if(b)cache=JSON.parse(await new Response(b.stream).text());}catch(e){if(!/not found|does not exist|404/i.test(String(e?.message||e)))throw e;}
 }
 const fresh=cache?.csv&&Date.now()-Date.parse(cache.fetchedAt||"")<12*60*60*1000;
 let csv=fresh?cache.csv:"",error=null;
 if(!csv){
  try{
   const response=await fetch(FOOTINSIGHTS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
   if(!response.ok)throw Error("FootInsights CSV HTTP "+response.status);
   csv=await response.text();
   const header=csv.split(/\\r?\\n/,1)[0]||"";
   const required=["kickoff_utc","home_team","away_team","market","predicted","actual","p_home","p_draw","p_away","correct"];
   if(required.some(k=>!header.split(",").includes(k)))throw Error("FootInsights CSV schema mismatch");
   await put(FOOTINSIGHTS_PATH,JSON.stringify({fetchedAt:new Date().toISOString(),csv}),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
  }catch(e){error=String(e?.message||e);csv=cache?.csv||"";}
 }
 return {csv,error,sourceUrl:FOOTINSIGHTS_URL};
}
async function loadMultiSportBenchmark(){
 try{
  const response=await fetch(MULTISPORT_REPORT_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"}});
  if(!response.ok)return {status:"waiting_for_first_import",httpStatus:response.status,sourceUrl:"https://huggingface.co/datasets/live2sport/global_sports_matches_2026"};
  const report=await response.json();
  if(report.status!=="evaluated"||report.sourceChecksumVerified!==true||report.executionEnabled!==false||report.realMoneyExecution!==false)throw Error("Live2Sport report failed checksum or paper-only contract validation.");
  return {...report,reportUrl:MULTISPORT_REPORT_URL,dataArchiveUrl:"https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/multisport-results/live2sport_2026.csv.gz"};
 }catch(e){return {status:"unavailable",error:String(e?.message||e),executionEnabled:false,realMoneyExecution:false};}
}
async function loadMultiSportModel(){
 try{
  const response=await fetch(MULTISPORT_MODEL_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"}});
  if(!response.ok)return {status:"waiting_for_training",httpStatus:response.status,executionEnabled:false,realMoneyExecution:false};
  const model=await response.json();
  if(model.status!=="trained"||model.checksumVerified!==true||model.executionEnabled!==false||model.realMoneyExecution!==false)throw Error("Live2Sport model report failed checksum or paper-only contract validation.");
  return {...model,reportUrl:MULTISPORT_MODEL_URL};
 }catch(e){return {status:"unavailable",error:String(e?.message||e),executionEnabled:false,realMoneyExecution:false};}
}
function runnerVersionSupported(value){
 const parts=String(value||"").split(".").map(Number),minimum=[0,2,2];
 if(parts.length!==3||parts.some(x=>!Number.isInteger(x)||x<0))return false;
 for(let i=0;i<3;i++){if(parts[i]>minimum[i])return true;if(parts[i]<minimum[i])return false;}
 return true;
}
async function loadPythonRunner(){
 try{
  // GitHub raw can serve a stale CDN object even when Cache-Control: no-cache is sent.
  // A unique query key plus fetch cache:no-store makes each Strategy Lab refresh
  // read the currently published immutable runner-results branch.
  const requestUrl=PYTHON_RUNNER_URL+"?qba_refresh="+Date.now();
  const response=await fetch(requestUrl,{
   cache:"no-store",
   headers:{
    "User-Agent":"Quantum-Betting-Analytics/1.0",
    "Cache-Control":"no-cache, no-store, max-age=0",
    "Pragma":"no-cache"
   }
  });
  if(!response.ok)return {available:false,status:"waiting_for_first_run",httpStatus:response.status};
  const report=await response.json();
  if(report.schemaVersion!=="1.0"||!runnerVersionSupported(report.runnerVersion)||report.mode!=="paper_research_only"||report.realMoneyExecution!==false||report.executionEnabled!==false)throw Error("Python Runner report is stale or failed safety contract validation.");
  return {available:true,status:"report_available",reportUrl:PYTHON_RUNNER_URL,fetchedFrom:requestUrl,...report};
 }catch(e){return {available:false,status:"unavailable",error:String(e?.message||e)};}
}
const number=(v,d,min,max)=>{const n=Number(v);return Number.isFinite(n)?Math.max(min,Math.min(max,n)):d};
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  // Fast, read-only Runner endpoint: no Blob reads, CSV parsing, legacy backtests,
  // or external benchmark imports. Keeps the eight-engine report available inside
  // Vercel Hobby's 15-second function limit.
  if(req.query?.runnerOnly==="1"){
    try{
      const pythonRunner=await loadPythonRunner();
      if(!pythonRunner.available)return res.status(503).json({ok:false,error:pythonRunner.error||"Python Runner report is not available yet.",report:{pythonRunner}});
      return res.status(200).json({ok:true,report:{pythonRunner}});
    }catch(error){
      return res.status(503).json({ok:false,error:String(error?.message||error)});
    }
  }
  try{
    const [s,historical,tipsAudit,olympusJournal,footInsights,pythonRunner,multiSportMarketCalibration,multiSportModelTraining]=await Promise.all([read(),loadHistorical(),loadTipsAudit(req.query?.refresh==="1"),loadOlympusJournal(req.query?.refresh==="1"),loadFootInsights(req.query?.refresh==="1"),loadPythonRunner(),loadMultiSportBenchmark(),loadMultiSportModel()]);
    const externalBenchmark=tipsAudit.report;
    const options={
      stake:number(req.query?.stake,1,.01,1000),
      commissionPct:number(req.query?.commission,2,0,20),
      slippageBps:number(req.query?.slippage,50,0,500),
      startingBank:number(req.query?.bank,100,1,1000000)
    };
    const candidates=[...(historical.candidates||[]),...(s.candidates||[])];
    const results={...(historical.results||{}),...(s.results||{})};
    const report=runStrategyLab(candidates,results,options);
    report.externalBenchmark=externalBenchmark;
    report.olympusJournal=olympusJournal;
    report.footInsights=runFootInsightsJournal(parseCSV(footInsights.csv),parseCSV(tipsAudit.csv));
    report.footInsightsImportError=footInsights.error;
    report.pythonRunner={...pythonRunner,multiSportMarketCalibration,multiSportModelTraining};
    report.predictionComparison=compareTipsAuditPredictions(parseCSV(tipsAudit.csv),candidates,results);
    const adapter=buildEngineAdapterRequest({
      engineId:"native_qba",candidates,results,
      stake:options.stake,commissionPct:options.commissionPct,
      slippageBps:options.slippageBps,startingBank:options.startingBank
    });
    report.engineAdapter={
      ...adapterManifest(engineRegistry),
      runnerConfigured:pythonRunner.available,
      dataset:adapter.summary,
      excludedSources,
      note:"Python Runner работает через изолированные GitHub Actions jobs и публикует неизменяемый отчёт. Восемь источников имеют разные роли: ingestion и orchestration не считаются прибыльными стратегиями; калибровка внешних вероятностей не считается независимым прогнозом; нейросетевые модели учитываются отдельно только после подтверждённого запуска на собственных признаках. Docs-only источник остаётся справочным. Денежное исполнение отключено."
    };
    report.engineRegistry=engineRegistry.map(x=>{const source=pythonRunner.sources?.find(v=>v.id===x.id);return {...x,executionStatus:source?.integrationStatus||source?.status||"awaiting_first_runner",sourceCommit:source?.commit||null,pythonFiles:source?.pythonFiles??null,compileOk:source?.compileOk??null,testStatus:source?.testStatus||"not_run"};});
    report.dataSources={
      multiSportMarketCalibration:{status:multiSportMarketCalibration.status,source:"Live2Sport / TVEvents.org",sourceUrl:"https://huggingface.co/datasets/live2sport/global_sports_matches_2026",dataArchiveUrl:"https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/multisport-results/live2sport_2026.csv.gz",license:"CC BY 4.0",publisherDeclaredMatches:331831,publisherDeclaredSports:26,publisherDeclaredCompetitions:2559,importedRows:multiSportMarketCalibration.audit?.eligibleRows??null,sourceRows:multiSportMarketCalibration.audit?.sourceRows??null,sourceSports:multiSportMarketCalibration.audit?.sourceSports??null,eligibleSports:multiSportMarketCalibration.audit?.eligibleSports??null,sourceCompetitions:multiSportMarketCalibration.audit?.sourceCompetitions??null,eligibleCompetitions:multiSportMarketCalibration.audit?.eligibleCompetitions??null,checksumVerified:multiSportMarketCalibration.sourceChecksumVerified??false},
      historical:{source:historical.source,sourceUrl:historical.sourceUrl,license:historical.license,attribution:historical.attribution,importedAt:historical.importedAt,sourceRows:historical.sourceRows,eligibleRows:historical.eligibleRows,events:historical.events,candidateRows:historical.candidates?.length||0},
      liveCollection:{observations:s.candidates?.length||0,uniqueEvents:new Set((s.candidates||[]).map(x=>x.eventId)).size,verifiedResults:Object.keys(s.results||{}).length}
    };
    report.sampleWarnings=[
      "Лицензированный архивный пилот содержит только два завершённых матча ЧМ-2026; результаты стратегий не являются статистически значимыми.",
      "Исторический файл — один предматчевый снимок котировок, а не временной ряд открытия/закрытия.",
      "В архивном пилоте тестируется только полный трёхисходный moneyline; прочие рынки не включены."
    ];
    report.blockers.push("Для статистической оценки каждой стратегии QBA требуется минимум 30 out-of-sample матчей; текущий пилот QBA существенно меньше.");
    report.source="SharpAPI CC BY 4.0 World Cup sample + current QBA snapshots with verified settlements";
    return res.status(200).json({ok:true,report});
  }catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}
