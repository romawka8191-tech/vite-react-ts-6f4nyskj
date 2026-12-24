import { runStrategyLab } from "./quant.js";
import { readQbaAgentState, readQbaCacheText, readQbaCacheJson, writeQbaCache } from "../lib/qba-primary-storage.js";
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
  const stored=await readQbaAgentState();
  if(stored?.state&&typeof stored.state==="object")return stored.state;
  return {candidates:[],results:{}};
}
async function loadHistorical(){
  const cached=await readQbaCacheJson(HIST_PATH);
  if(cached)return cached;
  const response=await fetch(HIST_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"},signal:AbortSignal.timeout(7000)});
  if(!response.ok)throw Error("Не удалось получить лицензированный архив SharpAPI: HTTP "+response.status);
  const sample=buildHistoricalSample(await response.text());
  if(!sample.events.length)throw Error("В архиве не найдены полные подтверждаемые рынки для тестового набора.");
  await writeQbaCache(HIST_PATH,sample);
  return sample;
}
async function loadTipsAudit(refresh=false){
  let csv="";
  if(!refresh)csv=await readQbaCacheText(TIPS_CSV_PATH)||"";
  if(!csv||refresh){
    const response=await fetch(TIPS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"},signal:AbortSignal.timeout(7000)});
    if(!response.ok)throw Error("Не удалось получить архив TipsAudit: HTTP "+response.status);
    csv=await response.text();
    await writeQbaCache(TIPS_CSV_PATH,csv);
  }
  const report=runTipsAuditBenchmark(csv);
  await writeQbaCache(TIPS_REPORT_PATH,report);
  return {report,csv};
}
async function loadOlympusJournal(refresh=false){
 let cache=refresh?null:await readQbaCacheJson(OLYMPUS_PATH);
 const fresh=cache?.csv&&Date.now()-Date.parse(cache.fetchedAt||"")<12*60*60*1000;
 let csv=fresh?cache.csv:"";
 if(!csv){
  const response=await fetch(OLYMPUS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"},signal:AbortSignal.timeout(7000)});
  if(!response.ok){if(cache?.csv)csv=cache.csv;else throw Error("Не удалось получить Olympus track_record.csv: HTTP "+response.status);}
  else{
   csv=await response.text();
   const required=["date","league","market","matchup","model_prob","result","units_won"];
   const header=csv.split(/\r?\n/,1)[0]||"";
   if(required.some(k=>!header.split(",").includes(k)))throw Error("Формат Olympus CSV не совпал с опубликованной схемой; импорт остановлен.");
   await writeQbaCache(OLYMPUS_PATH,{fetchedAt:new Date().toISOString(),csv});
  }
 }
 return runOlympusJournal(csv);
}
async function loadFootInsights(refresh=false){
 let cache=refresh?null:await readQbaCacheJson(FOOTINSIGHTS_PATH);
 const fresh=cache?.csv&&Date.now()-Date.parse(cache.fetchedAt||"")<12*60*60*1000;
 let csv=fresh?cache.csv:"",error=null;
 if(!csv){
  try{
   const response=await fetch(FOOTINSIGHTS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"},signal:AbortSignal.timeout(7000)});
   if(!response.ok)throw Error("FootInsights CSV HTTP "+response.status);
   csv=await response.text();
   const header=csv.split(/\r?\n/,1)[0]||"";
   const required=["kickoff_utc","home_team","away_team","market","predicted","actual","p_home","p_draw","p_away","correct"];
   if(required.some(k=>!header.split(",").includes(k)))throw Error("FootInsights CSV schema mismatch");
   await writeQbaCache(FOOTINSIGHTS_PATH,{fetchedAt:new Date().toISOString(),csv});
  }catch(e){error=String(e?.message||e);csv=cache?.csv||"";}
 }
 return {csv,error,sourceUrl:FOOTINSIGHTS_URL};
}
async function loadMultiSportBenchmark(){
 try{
  const response=await fetch(MULTISPORT_REPORT_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"},signal:AbortSignal.timeout(7000)});
  if(!response.ok)return {status:"waiting_for_first_import",httpStatus:response.status,sourceUrl:"https://huggingface.co/datasets/live2sport/global_sports_matches_2026"};
  const report=await response.json();
  if(report.status!=="evaluated"||report.sourceChecksumVerified!==true||report.executionEnabled!==false||report.realMoneyExecution!==false)throw Error("Live2Sport report failed checksum or paper-only contract validation.");
  return {...report,reportUrl:MULTISPORT_REPORT_URL,dataArchiveUrl:"https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/multisport-results/live2sport_2026.csv.gz"};
 }catch(e){return {status:"unavailable",error:String(e?.message||e),executionEnabled:false,realMoneyExecution:false};}
}
async function loadMultiSportModel(){
 try{
  const response=await fetch(MULTISPORT_MODEL_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"},signal:AbortSignal.timeout(7000)});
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
  const response=await fetch(PYTHON_RUNNER_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"},signal:AbortSignal.timeout(7000)});
  if(!response.ok)return {available:false,status:"waiting_for_first_run",httpStatus:response.status};
  const report=await response.json();
  if(report.schemaVersion!=="1.0"||!runnerVersionSupported(report.runnerVersion)||report.mode!=="paper_research_only"||report.realMoneyExecution!==false||report.executionEnabled!==false)throw Error("Python Runner report is stale or failed safety contract validation.");
  return {available:true,status:"report_available",reportUrl:PYTHON_RUNNER_URL,...report};
 }catch(e){return {available:false,status:"unavailable",error:String(e?.message||e)};}
}

const number=(v,d,min,max)=>{const n=Number(v);return Number.isFinite(n)?Math.max(min,Math.min(max,n)):d};
const HIST_JOB_PATH="quantum-betting-analytics/historical-reconciliation-job.json";
const HIST_REPORT_PATH="quantum-betting-analytics/historical-reconciliation-report.json";
const HIST_STAGES=["historical","tipsAudit","olympus","footInsights","final"];
async function readHistoricalJob(){return await readQbaCacheJson(HIST_JOB_PATH)||{status:"not_started",stages:{}};}
async function saveHistoricalJob(job){job.updatedAt=new Date().toISOString();await writeQbaCache(HIST_JOB_PATH,job);return job;}
async function buildHistoricalReport(job){
 const [s,historical,tipsCsv,externalBenchmark,olympusJournal,footInsights,pythonRunner,multiSportMarketCalibration,multiSportModelTraining]=await Promise.all([
  read(),loadHistorical(),readQbaCacheText(TIPS_CSV_PATH),readQbaCacheJson(TIPS_REPORT_PATH),loadOlympusJournal(false).catch(error=>({status:"unavailable",error:String(error?.message||error)})),
  loadFootInsights(false),loadPythonRunner(),loadMultiSportBenchmark(),loadMultiSportModel()
 ]);
 if(typeof tipsCsv!=="string"||!externalBenchmark)throw new Error("Historical benchmark cache is incomplete; rerun the TipsAudit stage.");
 const options={stake:1,commissionPct:2,slippageBps:50,startingBank:100};
 const candidates=[...(historical.candidates||[]),...(s.candidates||[])];
 const results={...(historical.results||{}),...(s.results||{})};
 const report=runStrategyLab(candidates,results,options);
 report.externalBenchmark=externalBenchmark;
 report.olympusJournal=olympusJournal;
 report.footInsights=runFootInsightsJournal(parseCSV(footInsights.csv||""),parseCSV(tipsCsv));
 report.footInsightsImportError=footInsights.error||null;
 report.pythonRunner={...pythonRunner,multiSportMarketCalibration,multiSportModelTraining};
 report.predictionComparison=compareTipsAuditPredictions(parseCSV(tipsCsv),candidates,results);
 const adapter=buildEngineAdapterRequest({engineId:"native_qba",candidates,results,stake:options.stake,commissionPct:options.commissionPct,slippageBps:options.slippageBps,startingBank:options.startingBank});
 report.engineAdapter={...adapterManifest(engineRegistry),runnerConfigured:pythonRunner.available,dataset:adapter.summary,excludedSources,note:"Python Runner работает через изолированные GitHub Actions jobs и публикует неизменяемый отчёт. Восемь источников имеют разные роли; docs-only источник остаётся справочным. Денежное исполнение отключено."};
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
 report.historicalReconciliation={jobId:job.jobId,completedAt:new Date().toISOString(),status:"completed",stages:job.stages};
 return report;
}
export default async function handler(req,res){
 res.setHeader("Cache-Control","no-store");
 if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
 if(req.query?.runnerOnly==="1"){
  try{const pythonRunner=await loadPythonRunner();if(!pythonRunner.available)return res.status(503).json({ok:false,error:pythonRunner.error||"Python Runner report is not available yet.",report:{pythonRunner}});return res.status(200).json({ok:true,report:{pythonRunner}});}
  catch(error){return res.status(503).json({ok:false,error:String(error?.message||error)});}
 }
 if(req.query?.historicalJob==="1"){
  const action=String(req.query?.action||"status");
  if(action==="status"){try{return res.status(200).json({ok:true,job:await readHistoricalJob()});}catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}}
  if(action==="report"){try{const job=await readHistoricalJob();if(job.status!=="completed")return res.status(409).json({ok:false,error:"Historical reconciliation is not complete.",job});const report=await readQbaCacheJson(HIST_REPORT_PATH);if(!report)return res.status(404).json({ok:false,error:"Completed report is missing."});return res.status(200).json({ok:true,report});}catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}}
  const {isAuthorizedGitHubActionsOidc}=await import("../lib/github-actions-oidc.js");
  if(!await isAuthorizedGitHubActionsOidc(req,{audience:"qba-historical-reconciliation"}))return res.status(401).json({ok:false,error:"Unauthorized historical reconciliation workflow."});
  try{
   if(action==="start"){
    const jobId=String(req.query?.jobId||"").trim();if(!/^[0-9]{5,20}$/.test(jobId))return res.status(400).json({ok:false,error:"Invalid jobId."});
    let previous=await readHistoricalJob();
    if(previous.status==="running"){
     const lastUpdate=Date.parse(previous.updatedAt||previous.startedAt||"");
     const stale=!Number.isFinite(lastUpdate)||Date.now()-lastUpdate>120000;
     if(!stale)return res.status(409).json({ok:false,error:"A historical reconciliation is already running.",job:previous});
     previous={...previous,status:"failed",errors:[...(previous.errors||[]),{stage:previous.currentStage||"unknown",message:"Previous invocation stopped updating; resuming from the last persisted stage.",at:new Date().toISOString()}]};
     await saveHistoricalJob(previous);
    }
    const canResume=previous.status==="failed"&&Number.isInteger(previous.stageIndex)&&previous.stageIndex>=0&&previous.stageIndex<HIST_STAGES.length;
    const stageIndex=canResume?previous.stageIndex:0;
    const job={...(canResume?previous:{}),jobId,status:"running",startedAt:canResume?(previous.startedAt||new Date().toISOString()):new Date().toISOString(),resumedAt:canResume?new Date().toISOString():null,updatedAt:new Date().toISOString(),currentStage:HIST_STAGES[stageIndex],stageIndex,stages:canResume?(previous.stages||{}):{},outputs:canResume?(previous.outputs||{}):{},errors:canResume?(previous.errors||[]):[],paperOnly:true,realMoneyExecution:false};
    await saveHistoricalJob(job);return res.status(200).json({ok:true,job});
   }
   if(action!=="stage")return res.status(400).json({ok:false,error:"Unknown historical action."});
   const jobId=String(req.query?.jobId||"").trim(),stage=String(req.query?.stage||"");
   let job=await readHistoricalJob();if(job.status!=="running"||job.jobId!==jobId)return res.status(409).json({ok:false,error:"Historical job is not active or jobId does not match.",job});
   const expected=HIST_STAGES[job.stageIndex];if(stage!==expected)return res.status(409).json({ok:false,error:"Unexpected stage. Expected "+expected,job});
   job.currentStage=stage;await saveHistoricalJob(job);
   try{
    if(stage==="historical"){const value=await loadHistorical();job.outputs.historical={source:value.source,sourceRows:value.sourceRows,eligibleRows:value.eligibleRows,eventCount:value.events?.length||0,candidateRows:value.candidates?.length||0};}
    if(stage==="tipsAudit"){const value=await loadTipsAudit(false);job.outputs.tipsAudit={status:"completed",rows:value.report?.rows??null};}
    if(stage==="olympus"){try{const value=await loadOlympusJournal(false);job.outputs.olympus={status:value?.status||"loaded"};}catch(error){job.outputs.olympus={status:"unavailable",error:String(error?.message||error)};job.errors.push({stage:"olympus",severity:"warning",message:String(error?.message||error),at:new Date().toISOString()});}}
    if(stage==="footInsights"){const value=await loadFootInsights(false);job.outputs.footInsights={csvAvailable:Boolean(value.csv),error:value.error||null,sourceUrl:value.sourceUrl};}
    if(stage==="final"){const report=await buildHistoricalReport(job);await writeQbaCache(HIST_REPORT_PATH,report);}
    job.stages[stage]={status:"completed",completedAt:new Date().toISOString()};
    job.stageIndex+=1;
    if(job.stageIndex>=HIST_STAGES.length){job.status="completed";job.currentStage=null;job.completedAt=new Date().toISOString();}
    else job.currentStage=HIST_STAGES[job.stageIndex];
    await saveHistoricalJob(job);
   if(job.status==="completed"){const report=await readQbaCacheJson(HIST_REPORT_PATH);if(report?.historicalReconciliation){report.historicalReconciliation.completedAt=job.completedAt;report.historicalReconciliation.stages=job.stages;await writeQbaCache(HIST_REPORT_PATH,report);}}
   return res.status(200).json({ok:true,job});
   }catch(error){
    job.errors.push({stage,message:String(error?.message||error),at:new Date().toISOString()});job.status="failed";job.currentStage=null;await saveHistoricalJob(job);
    return res.status(503).json({ok:false,error:String(error?.message||error),job});
   }
  }catch(error){return res.status(503).json({ok:false,error:String(error?.message||error)});}
 }
 return res.status(400).json({ok:false,error:"Use runnerOnly=1 or historicalJob=1."});
}
