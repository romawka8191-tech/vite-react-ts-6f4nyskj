import { createHash } from "node:crypto";
import { registerIndependentForecasts } from "../lib/forecast-journal.js";
import { buildCachedForecastInputs } from "../lib/cached-forecast-inputs.js";
import { chooseScoutSport } from "../lib/scout-priority.js";
import { canScout, canCollectResults, MAX_SCOUT_SPORTS_PER_RUN, isQuotaLimitError } from "../lib/scout-quota.js";
import { fetchLatestOpenMatchdaySnapshot, mergeForecastEvents, linkCachedQuotesToForecastEvents } from "../lib/open-matchday.js";
import { exportLedgerPage, isAuthorizedLedgerExport } from "../lib/forecast-export.js";
import { isAuthorizedGitHubActionsOidc } from "../lib/github-actions-oidc.js";
import { readQbaAgentState, writeQbaAgentState, createQbaForecastStorage, readQbaCacheText, writeQbaCache, readQbaCachePage } from "../lib/qba-primary-storage.js";
import { analyzeH2H, buildExperimentalSixLegCoupon, buildLearningBackfill, mergeLearningEvents } from "./quant.js";
import { buildResultCollectorWaitState } from "../lib/result-collector-status.js";
import { buildHistoricalSample } from "./historical-sample.js";
import { runTipsAuditBenchmark } from "./external-benchmark.js";
const RUNNER_REPORT_URL="https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/runner-results/latest.json";
const BASE="https://api.the-odds-api.com/v4";
const DAILY_CAP=12;
const HIST_PATH="quantum-betting-analytics/historical-sharpapi-2026-v2.json";
const HIST_RAW_PATH="quantum-betting-analytics/sharpapi-worldcup-2026-source.csv";
const HIST_URL="https://raw.githubusercontent.com/Sharp-API/SharpAPI-Sample-Data/main/data/worldcup_2026_odds_snapshot.csv";
const TIPS_CSV_PATH="quantum-betting-analytics/tipsaudit-predictions-all.csv";
const TIPS_REPORT_PATH="quantum-betting-analytics/tipsaudit-benchmark-report.json";
const TIPS_URL="https://raw.githubusercontent.com/tipsaudit/track-record-public/main/datasets/tipsaudit-predictions-all.csv";
const SCRAPER_TTL=24*60*60*1000;
const OPEN_MATCHDAY_CACHE_PATH="quantum-betting-analytics/open-matchday-snapshot.json";
const OPEN_MATCHDAY_TTL=6*60*60*1000;
const OPEN_MATCHDAY_MAX_STALE=36*60*60*1000;
const day=()=>new Date().toISOString().slice(0,10);
const fresh=()=>({version:2,catalog:null,cursor:0,priorityCursor:0,priorityBurst:0,daily:{day:day(),calls:0},runs:[],candidates:[],learningEvents:[],matchFixtures:[],rejected:[],results:{},scoreChecks:{},lastRun:null,lastError:null,scrapers:{},forecastJournalSummary:null});
async function read(){
  const stored=await readQbaAgentState();
  if(stored?.state&&typeof stored.state==="object")return {...fresh(),...stored.state,_qbaRevision:Number(stored.revision||0),daily:stored.state.daily||{day:day(),calls:0},results:stored.state.results||{},paperCoupons:Array.isArray(stored.state.paperCoupons)?stored.state.paperCoupons:[],scoreChecks:stored.state.scoreChecks||{},scrapers:stored.state.scrapers||{},matchFixtures:Array.isArray(stored.state.matchFixtures)?stored.state.matchFixtures:[],learningEvents:Array.isArray(stored.state.learningEvents)?stored.state.learningEvents:[]};
  return fresh();
}
async function write(s){s.updatedAt=new Date().toISOString();const saved=await writeQbaAgentState(s,Number(s._qbaRevision||0));if(!saved?.ok)throw new Error("QBA_PRIMARY_STATE_WRITE_FAILED");s._qbaRevision=Number(saved.revision||1)}

function reset(s){if(s.daily.day!==day()){s.daily={day:day(),calls:0};s.quotaStop=false}}
async function api(s,url,kind="scout"){
  reset(s);
  if(s.daily.calls>=DAILY_CAP)throw Error("Защитный лимит The Odds API: 12 запросов за UTC-день.");
  if(kind==="scout"&&!canScout(s))throw Error("Дневной резерв сохранён для получения результатов: новые сканы приостановлены.");
  const key=process.env.ODDS_API_KEY;if(!key)throw Error("ODDS_API_KEY не настроен.");
  const u=new URL(url);u.searchParams.set("apiKey",key);
  const r=await fetch(u);s.daily.calls++;
  const remaining=r.headers.get("x-requests-remaining");const data=await r.json().catch(()=>({}));
  if(!r.ok)throw Error(data.message||("The Odds API HTTP "+r.status));
  if(remaining!==null&&Number(remaining)<=3)s.quotaStop=true;
  return {data,remaining:remaining===null?null:Number(remaining)};
}
function analyse(e,at){ return analyzeH2H(e,at); }
function attachOutcome(c,result){
  if(!result||!result.completed||!Array.isArray(result.scores))return c;
  const normalized=String(c.selection||"").trim().toLowerCase();
  const isDrawPick=["draw","tie","the draw"].includes(normalized);
  const score=result.scores.find(x=>String(x.name||"").trim().toLowerCase()===normalized);
  const nums=result.scores.map(x=>Number(x.score));
  if(nums.length<2||nums.some(x=>!Number.isFinite(x)))return {...c,resultStatus:"completed_unreadable_score",resultCheckedAt:result.checkedAt};
  const tied=Math.max(...nums)===Math.min(...nums);
  if(isDrawPick)return {...c,resultStatus:"settled",outcome:tied?"win":"loss",resultSource:result.source,resultCheckedAt:result.checkedAt};
  if(!score)return {...c,resultStatus:"completed_no_selection_score",resultCheckedAt:result.checkedAt};
  const own=Number(score.score),max=Math.max(...result.scores.filter(x=>x!==score).map(x=>Number(x.score)));
  return {...c,resultStatus:"settled",selectionScore:own,opponentMaxScore:max,outcome:own>max?"win":"loss",resultSource:result.source,resultCheckedAt:result.checkedAt};
}
function labReport(s){
  const rows=s.candidates||[],groups=new Map();
  for(const c of rows){if(!groups.has(c.eventId))groups.set(c.eventId,[]);groups.get(c.eventId).push(c)}
  let evaluated=0,brierTotal=0,logLossTotal=0,trackedCompleted=0,settledSelections=0,wins=0,losses=0;
  for(const c of rows){const a=attachOutcome(c,s.results?.[c.eventId]);if(a.resultStatus==="settled"){settledSelections++;if(a.outcome==="win")wins++;else losses++}}
  for(const [eventId,items] of groups){
    const result=s.results?.[eventId];
    if(!result?.completed||!Array.isArray(result.scores)||result.scores.length<2)continue;
    const scores=result.scores.map(x=>({name:String(x.name||"").trim(),score:Number(x.score)}));
    const home=scores.find(x=>x.name.toLowerCase()===String(result.home||"").trim().toLowerCase());
    const away=scores.find(x=>x.name.toLowerCase()===String(result.away||"").trim().toLowerCase());
    if(!home||!away||!Number.isFinite(home.score)||!Number.isFinite(away.score))continue;
    trackedCompleted++;
    const actual=home.score===away.score?"draw":home.score>away.score?home.name:away.name;
    const usable=items.filter(x=>x.completeMarket===true&&Number.isFinite(Number(x.consensusProbability))&&Number(x.consensusProbability)>=0);
    const expected=actual==="draw"?["draw","the draw","tie"]:null;
    const actualIndex=usable.findIndex(x=>expected?expected.includes(String(x.selection||"").trim().toLowerCase()):String(x.selection||"").trim().toLowerCase()===actual.toLowerCase());
    if(usable.length<2||actualIndex<0)continue;
    const probs=usable.map(x=>Number(x.consensusProbability));
    const sum=probs.reduce((a,b)=>a+b,0);if(!(sum>0))continue;
    const normalized=probs.map(p=>p/sum);
    const brier=normalized.reduce((n,p,i)=>n+(p-(i===actualIndex?1:0))**2,0);
    const logLoss=-Math.log(Math.max(1e-15,normalized[actualIndex]));
    brierTotal+=brier;logLossTotal+=logLoss;evaluated++;
  }
  const quotes=rows.reduce((n,c)=>n+(c.quoteHistory?.length||1),0);
  return {status:"data_collection",observations:rows.length,uniqueEvents:groups.size,quoteSnapshots:quotes,resultsFetched:Object.keys(s.results||{}).length,completedEvents:trackedCompleted,calibratedEvents:evaluated,settledSelections,wins,losses,brierScore:evaluated?brierTotal/evaluated:null,logLoss:evaluated?logLossTotal/evaluated:null,unsettledEvents:Math.max(0,groups.size-trackedCompleted),backtestStatus:"not_ready",evaluation:"market_probability_calibration",note:"Калибровка считается только по матчам с проверенными итоговыми счётом обеих команд и полным набором рыночных исходов. Это не ROI и не доказательство прибыльной стратегии."};
}
function runnerVersionSupported(value){
 const parts=String(value||"").split(".").map(Number),minimum=[0,2,2];
 if(parts.length!==3||parts.some(x=>!Number.isInteger(x)||x<0))return false;
 for(let i=0;i<3;i++){if(parts[i]>minimum[i])return true;if(parts[i]<minimum[i])return false;}
 return true;
}
async function loadRunnerTelemetry(){
 try{
  const response=await fetch(RUNNER_REPORT_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"}});
  if(!response.ok)return null;
  const report=await response.json();
  const validMode=report.mode==="paper_research_only"||report.mode==="live_execution";
  const validExecutionFlags=typeof report.executionEnabled==="boolean"&&typeof report.realMoneyExecution==="boolean"&&
   (report.mode==="live_execution"?report.executionEnabled===true&&report.realMoneyExecution===true:
    report.mode==="paper_research_only"&&report.executionEnabled===false&&report.realMoneyExecution===false);
  if(report.schemaVersion!=="1.0"||!runnerVersionSupported(report.runnerVersion)||!validMode||!validExecutionFlags)return null;
  const bus=report.agentBus||null;
  const registry=report.researchRegistry||null;
  return {
   runAt:report.runAt,
   engineAgentTeam:report.engineAgentTeam||null,
   quantumMasterModel:report.quantumMasterModel||null,
   agentBus:bus?{
    status:bus.status,
    runtimeComponentsDiscovered:bus.runtimeComponentsDiscovered,
    messagesPublished:bus.messagesPublished,
    messagesReceived:bus.messagesReceived,
    messagesAcknowledged:bus.messagesAcknowledged,
    messagesRejected:bus.messagesRejected,
    runtimeReadiness:bus.runtimeReadiness?{
     status:bus.runtimeReadiness.status,
     componentsReady:bus.runtimeReadiness.componentsReady??0,
     componentsPartiallyReady:bus.runtimeReadiness.componentsPartiallyReady??0,
     componentsNotReady:bus.runtimeReadiness.componentsNotReady??0,
     componentsBlockedByDependencies:bus.runtimeReadiness.componentsBlockedByDependencies??0,
     partialNodes:(bus.runtimeReadiness.partialNodes||[]).slice(0,100),
     notReadyNodes:(bus.runtimeReadiness.notReadyNodes||[]).slice(0,100)
    }:null,
    coordinator:{
     status:bus.coordinator?.status,
     unresolvedDependencies:bus.coordinator?.unresolvedDependencies||[],
     dependenciesNotReadyCount:(bus.coordinator?.dependenciesNotReady||[]).length,
     componentsWithResults:bus.coordinator?.componentsWithResults??0,
     componentsWithoutResults:bus.coordinator?.componentsWithoutResults??0
    }
   }:null,
   researchRegistry:registry?{version:registry.version,studyCount:registry.studyCount,dataSourceCount:(registry.dataSources||[]).length}:null
  };
 }catch(_e){return null}
}
function pub(s){return {updatedAt:s.updatedAt,lastRun:s.lastRun,lastError:s.lastError,forecastJournal:s.forecastJournalSummary||null,daily:s.daily,scrapers:s.scrapers||{},catalogCount:s.catalog?.sports?.length||0,totalCandidates:s.candidates?.length||0,totalLearningEvents:s.learningEvents?.length||0,learningWithQuotes:(s.learningEvents||[]).filter(x=>(x.observations||[]).length>0).length,learningPartialMarkets:(s.learningEvents||[]).filter(x=>x.learningStatus==="market_observed_partial").length,totalRejected:s.rejected?.length||0,paperCoupons:(s.paperCoupons||[]).slice(-20),lab:labReport(s),resultEvents:Object.keys(s.results||{}).length,recentRuns:(s.runs||[]).slice(0,10),recentCandidates:(s.candidates||[]).slice(0,30).map(c=>attachOutcome(c,s.results?.[c.eventId])),recentLearning:(s.learningEvents||[]).slice(0,30).map(c=>{const r=s.results?.[c.eventId];return r?.completed?{...c,resultStatus:"completed",finalScore:r.homeScore+":"+r.awayScore,observedOutcome:r.homeScore===r.awayScore?"draw":r.homeScore>r.awayScore?"home_win":"away_win",resultSource:r.source,resultCheckedAt:r.checkedAt}:c}),recentRejected:(s.rejected||[]).slice(0,30)}}
async function collectOneResultSet(s,run){
  const now=Date.now(),graceMs=3*60*60*1000;
  const resultUniverse=[...(s.learningEvents||[]),...(s.candidates||[])];
  const uniqueResultEvents=[...new Map(resultUniverse.filter(c=>c?.eventId).map(c=>[String(c.eventId),c])).values()];
  const unresolved=uniqueResultEvents.filter(c=>Number.isFinite(Date.parse(c.commenceTime))&&Date.parse(c.commenceTime)<=now&&!s.results?.[c.eventId]);
  const future=uniqueResultEvents.filter(c=>Number.isFinite(Date.parse(c.commenceTime))&&Date.parse(c.commenceTime)>now);
  const waitState=buildResultCollectorWaitState({unresolved,future,scoreChecks:s.scoreChecks||{},nowMs:now,graceMs,cooldownMs:2*60*60*1000});
  const {ready,sports,dueSports,sport}=waitState;
  const pendingEvents=waitState.pendingEvents;
  if(!sport){
    run.agents.ResultCollector={...waitState,note:waitState.reason};
    return;
  }
  if(!canCollectResults(s)){
    const resetAt=new Date(Date.UTC(new Date(now).getUTCFullYear(),new Date(now).getUTCMonth(),new Date(now).getUTCDate()+1)).toISOString();
    run.agents.ResultCollector={status:"waiting_quota",reasonCode:"daily_quota_reached",reason:"Достигнут дневной лимит запросов. Повторная попытка после UTC-сброса.",pendingEvents,eligibleEvents:ready.length,upcomingEvents:future.length,nextCheckAt:resetAt,checkedAt:new Date(now).toISOString(),note:"Ожидание квоты API."};
    return;
  }
  const q=await api(s,BASE+"/sports/"+encodeURIComponent(sport)+"/scores/?daysFrom=3&dateFormat=iso","results");
  const checkedAt=new Date().toISOString();s.scoreChecks[sport]=checkedAt;
  let saved=0;
  for(const e of q.data||[]){
    if(e.completed&&Array.isArray(e.scores)&&e.id){const vals=e.scores.map(x=>({name:String(x.name||"").trim(),score:Number(x.score)}));const h=vals.find(x=>x.name.toLowerCase()===String(e.home_team||"").trim().toLowerCase());const a=vals.find(x=>x.name.toLowerCase()===String(e.away_team||"").trim().toLowerCase());if(h&&a&&Number.isFinite(h.score)&&Number.isFinite(a.score)){s.results[e.id]={eventId:e.id,sportKey:sport,home:e.home_team,away:e.away_team,commenceTime:e.commence_time,completed:true,scores:e.scores,homeScore:h.score,awayScore:a.score,source:"The Odds API Scores",checkedAt};saved++}}
  }
  run.apiRemainingAfterScores=q.remaining;
  run.agents.ResultCollector={status:saved>0?"completed":"checked_no_results",reasonCode:saved>0?"results_saved":"no_final_scores_returned",reason:saved>0?"Получены и сохранены подтверждённые финальные результаты.":"Источник проверен, но подтверждённых финальных счетов для этой лиги пока не вернул.",sport,eventsReturned:(q.data||[]).length,finalResultsSaved:saved,pendingEvents,eligibleEvents:ready.length,checkedAt,source:"The Odds API Scores",nextCheckAt:new Date(Date.parse(checkedAt)+2*60*60*1000).toISOString(),note:saved>0?"Результаты сохранены.":"Проверка выполнена; следующая попытка через 2 часа."};
}
async function readBlobText(path){
  return readQbaCacheText(path);
}
async function saveBlob(path,content,contentType){
  await writeQbaCache(path,content);
}
const sha256=value=>createHash("sha256").update(value).digest("hex");

async function loadOpenMatchdaySnapshot(s,run,now=new Date().toISOString()){
  const nowMs=Date.parse(now);
  let cached=null;
  try{
    const raw=await readBlobText(OPEN_MATCHDAY_CACHE_PATH);
    if(raw)cached=JSON.parse(raw);
  }catch(error){
    run.agents.OpenMatchdayCacheRead={status:"error",error:String(error?.message||error)};
  }
  const cachedAt=cached?.fetchedAt?Date.parse(cached.fetchedAt):NaN;
  const cacheAge=Number.isFinite(cachedAt)?Math.max(0,nowMs-cachedAt):Infinity;
  if(cached?.schemaVersion===1&&cached.sourceCommitAt&&Date.parse(cached.sourceCommitAt)<=nowMs&&cacheAge<OPEN_MATCHDAY_TTL){
    const summary={status:"cached",source:"open-matchday",sourceUrl:"https://github.com/oladeeayo/open-matchday",license:"personal research / non-commercial with attribution",sourceCommit:cached.sourceCommit,sourceCommitAt:cached.sourceCommitAt,fetchedAt:cached.fetchedAt,checkedAt:now,fixtureRows:cached.diagnostics?.fixtureRows||0,resultRows:cached.diagnostics?.resultRows||0,fileSha256:cached.fileSha256,attribution:cached.attribution,modelInputsDoNotIncludeBookmakerOdds:true};
    s.scrapers.openMatchday=summary;run.agents.OpenMatchday=summary;
    return cached;
  }
  try{
    const snapshot=await fetchLatestOpenMatchdaySnapshot({now});
    await saveBlob(OPEN_MATCHDAY_CACHE_PATH,JSON.stringify(snapshot),"application/json");
    const summary={status:"refreshed",source:"open-matchday",sourceUrl:"https://github.com/oladeeayo/open-matchday",license:"personal research / non-commercial with attribution",sourceCommit:snapshot.sourceCommit,sourceCommitAt:snapshot.sourceCommitAt,fetchedAt:snapshot.fetchedAt,checkedAt:now,fixtureRows:snapshot.diagnostics.fixtureRows,resultRows:snapshot.diagnostics.resultRows,fileSha256:snapshot.fileSha256,attribution:snapshot.attribution,modelInputsDoNotIncludeBookmakerOdds:true};
    s.scrapers.openMatchday=summary;run.agents.OpenMatchday=summary;
    return snapshot;
  }catch(error){
    const errorText=String(error?.message||error);
    if(cached?.schemaVersion===1&&cached.sourceCommitAt&&Date.parse(cached.sourceCommitAt)<=nowMs&&cacheAge<=OPEN_MATCHDAY_MAX_STALE){
      const summary={status:"cached_stale",source:"open-matchday",sourceUrl:"https://github.com/oladeeayo/open-matchday",license:"personal research / non-commercial with attribution",sourceCommit:cached.sourceCommit,sourceCommitAt:cached.sourceCommitAt,fetchedAt:cached.fetchedAt,checkedAt:now,ageHours:Math.round(cacheAge/3600000*10)/10,fixtureRows:cached.diagnostics?.fixtureRows||0,resultRows:cached.diagnostics?.resultRows||0,fileSha256:cached.fileSha256,attribution:cached.attribution,warning:errorText,modelInputsDoNotIncludeBookmakerOdds:true};
      s.scrapers.openMatchday=summary;run.agents.OpenMatchday=summary;
      return cached;
    }
    const summary={status:"error",source:"open-matchday",checkedAt:now,error:errorText,fixtureRows:0,resultRows:0,modelInputsDoNotIncludeBookmakerOdds:true};
    s.scrapers.openMatchday=summary;run.agents.OpenMatchday=summary;
    return null;
  }
}
async function runScraperHub(s,run){
  const checkedAt=new Date().toISOString(),sources={},errors=[];
  // SharpAPI: licensed historical odds snapshot; kept separate from live QBA signals.
  try{
    let sample=null,raw=await readBlobText(HIST_RAW_PATH),fetched=false;
    const previous=s.scrapers?.sharpapi||{};
    const due=!raw||!previous.fetchedAt||Date.now()-Date.parse(previous.fetchedAt)>=SCRAPER_TTL;
    if(due){
      const response=await fetch(HIST_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
      if(!response.ok)throw Error("SharpAPI HTTP "+response.status);
      raw=await response.text();
      if(raw.length<100)throw Error("SharpAPI CSV is unexpectedly small");
      sample=buildHistoricalSample(raw);
      if(!sample.events.length)throw Error("SharpAPI source contains no validated pilot events");
      await saveBlob(HIST_RAW_PATH,raw,"text/csv");
      await saveBlob(HIST_PATH,JSON.stringify(sample),"application/json");
      fetched=true;
    }else{
      const cached=await readBlobText(HIST_PATH);
      if(cached)sample=JSON.parse(cached);
      else if(raw){sample=buildHistoricalSample(raw);await saveBlob(HIST_PATH,JSON.stringify(sample),"application/json")}
    }
    if(!sample){
      const cached=await readBlobText(HIST_PATH);
      if(cached)sample=JSON.parse(cached);
    }
    if(!sample)throw Error("No SharpAPI cache or source data");
    const digest=raw?sha256(raw):sha256(JSON.stringify(sample));
    s.scrapers.sharpapi={status:fetched?"refreshed":"cached",source:"SharpAPI World Cup 2026 odds sample",sourceUrl:"https://github.com/Sharp-API/SharpAPI-Sample-Data",license:"CC BY 4.0",attribution:"Odds data from SharpAPI (sharpapi.io), Sports Betting Odds Sample Dataset, 2026.",fetchedAt:fetched?checkedAt:(previous.fetchedAt||sample.importedAt||null),checkedAt,sha256:digest,hashOf:raw?"source_csv":"cached_structured_sample",sourceRows:sample.sourceRows,eligibleRows:sample.eligibleRows,events:sample.events?.length||0,candidateRows:sample.candidates?.length||0};
    sources.sharpapi={...s.scrapers.sharpapi};
  }catch(e){errors.push({source:"SharpAPI",error:String(e?.message||e)});sources.sharpapi={status:"error",error:String(e?.message||e)}}
  // TipsAudit: public CC BY 4.0 track record; benchmark only, never QBA model history.
  try{
    let csv=await readBlobText(TIPS_CSV_PATH),report=null,fetched=false;
    const previous=s.scrapers?.tipsaudit||{};
    const due=!csv||!previous.fetchedAt||Date.now()-Date.parse(previous.fetchedAt)>=SCRAPER_TTL;
    if(due){
      const response=await fetch(TIPS_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
      if(!response.ok)throw Error("TipsAudit HTTP "+response.status);
      csv=await response.text();
      if(csv.length<100)throw Error("TipsAudit CSV is unexpectedly small");
      report=runTipsAuditBenchmark(csv);
      await saveBlob(TIPS_CSV_PATH,csv,"text/csv");
      await saveBlob(TIPS_REPORT_PATH,JSON.stringify(report),"application/json");
      fetched=true;
    }else{
      const cached=await readBlobText(TIPS_REPORT_PATH);
      if(cached)report=JSON.parse(cached);
      else if(csv){report=runTipsAuditBenchmark(csv);await saveBlob(TIPS_REPORT_PATH,JSON.stringify(report),"application/json")}
    }
    if(!report&&csv)report=runTipsAuditBenchmark(csv);
    if(!report)throw Error("No TipsAudit cache or source data");
    s.scrapers.tipsaudit={status:fetched?"refreshed":"cached",source:"TipsAudit public track record",sourceUrl:"https://github.com/tipsaudit/track-record-public",datasetUrl:"https://github.com/tipsaudit/track-record-public/blob/main/datasets/tipsaudit-predictions-all.csv",license:"CC BY 4.0",attribution:"TipsAudit public track record dataset, CC BY 4.0. Source: https://tipsaudit.com",fetchedAt:fetched?checkedAt:(previous.fetchedAt||report.importedAt||null),checkedAt,sha256:csv?sha256(csv):null,sourceRows:report.sourceRows,eligibleRows:report.eligibleRows,voidRows:report.voidRows,mismatches:report.mismatchedOutcomeRows,dateFrom:report.dateFrom,dateTo:report.dateTo,role:"external_benchmark_only"};
    sources.tipsaudit={...s.scrapers.tipsaudit};
  }catch(e){errors.push({source:"TipsAudit",error:String(e?.message||e)});sources.tipsaudit={status:"error",error:String(e?.message||e)}}
  // OddsPortal is intentionally not scraped: its terms prohibit scraping/aggregation without express consent.
  sources.oddsportal={status:"blocked_by_terms",source:"OddsPortal / OddsHarvester",note:"Не подключён: условия OddsPortal запрещают scraping/aggregation без express consent."};
  run.agents.ScraperHub={status:errors.length===2?"error":errors.length?"partial":"completed",checkedAt,sources,errors,sourceCount:Object.keys(sources).length,note:"SharpAPI и TipsAudit загружаются из публичных CSV с CC BY 4.0. TipsAudit остаётся только внешним benchmark; OddsPortal не сканируется без разрешения владельца."};
}
async function execute(trigger){
 const s=await read();reset(s);const run={id:"run_"+Date.now(),trigger,startedAt:new Date().toISOString(),status:"running",agents:{},eventCount:0,candidateCount:0,approvedCount:0,rejectedCount:0};
 if(!s.learningBackfillVersion){
  const backfill=buildLearningBackfill(s.matchFixtures||[],s.candidates||[]);
  s.learningEvents=mergeLearningEvents(s.learningEvents||[],backfill.fixtures,backfill.observations,run.startedAt);
  s.learningBackfillVersion=1;s.learningBackfillAt=run.startedAt;
  run.learningBackfill={fixtures:backfill.fixtures.length,quoteObservations:backfill.observations.length,registryTotal:s.learningEvents.length};
 }
 if(!canCollectResults(s)){
  await runScraperHub(s,run);
  const journalAt=new Date().toISOString();
  const cached=buildCachedForecastInputs([...(s.candidates||[]),...(s.matchFixtures||[])],journalAt);
  const openMatchday=await loadOpenMatchdaySnapshot(s,run,journalAt);
  s.learningEvents=mergeLearningEvents(s.learningEvents||[],openMatchday?.events||[],[],journalAt);
  run.agents.Learning={status:"completed",fixtures:s.learningEvents.length,withOdds:s.learningEvents.filter(x=>(x.observations||[]).length>0).length,
   partialMarkets:s.learningEvents.filter(x=>x.learningStatus==="market_observed_partial").length,
   withoutOdds:s.learningEvents.filter(x=>(x.observations||[]).length===0).length,
   note:"Реестр пополняется сохранёнными матчами, старой историей котировок и всеми будущими матчами из Open Matchday; API-квота не расходуется."};
  const eventMerge=mergeForecastEvents(openMatchday?.events||[],cached.events);
  const forecastEvents=eventMerge.events;
  const fixtureSource=eventMerge.diagnostics.addedScoutEvents&&openMatchday?.events?.length?"open-matchday+cached-scout":openMatchday?.events?.length?"open-matchday":"cached-scout";
  const historicalResults={...(openMatchday?.historicalResults||{}),...(s.results||{})};
  const quoteLinks=linkCachedQuotesToForecastEvents(cached.quoteRows,forecastEvents);
  try{
   const journal=await registerIndependentForecasts({ storage:createQbaForecastStorage(),
    events:forecastEvents,
    candidates:s.candidates||[],
    historicalResults,
    scannedQuotes:quoteLinks.rows,
    now:journalAt
   });
   run.agents.ForecastRegistrar={
    ...journal,
    cacheDiagnostics:cached.diagnostics,
    eventMergeDiagnostics:eventMerge.diagnostics,
    quoteLinkDiagnostics:quoteLinks.diagnostics,
    fixtureSource,
    fixtureSourceCommit:openMatchday?.sourceCommit||null,
    status:journal.status==="blocked_model_identity"?"blocked_model_identity":journal.failed||journal.matchRegistry?.failed||journal.quotes.failed||journal.settlements.failed?"partial":"completed",
    mode:openMatchday?.events?.length?"open_matchday_quota_pause":"cached_fixture_quota_pause"
   };
   run.agents.MatchRegistry={...(journal.matchRegistry||{}),status:journal.matchRegistry?.status||"completed",note:"Все обнаруженные матчи сохраняются отдельно от прогнозов; T−26h и поддержка модели не блокируют их запись."};
   s.forecastJournalSummary={checkedAt:journalAt,cacheDiagnostics:cached.diagnostics,eventMergeDiagnostics:eventMerge.diagnostics,quoteLinkDiagnostics:quoteLinks.diagnostics,fixtureSource,fixtureSourceCommit:openMatchday?.sourceCommit||null,...journal};
  }catch(error){
   run.agents.ForecastRegistrar={
    status:"error",mode:"quota_pause",cacheDiagnostics:cached.diagnostics,
    fixtureSource,
    error:String(error?.message||error)
   };
   run.agents.MatchRegistry={status:"error",error:String(error?.message||error)};
  }
  run.agents.Coordinator={
   status:"completed",
   sequence:["ScraperHub","MatchRegistry","ForecastRegistrar","Scout","Analyst","ResultCollector","Lab","Shield","Journal"],
   note:"При квотной паузе новые запросы к The Odds API не выполняются; все уже обнаруженные события сохраняются в отдельный реестр матчей."
  };
  run.status="paused_quota";
  run.error="Защитная пауза The Odds API; обработка ранее сохранённых будущих событий продолжается.";
  run.finishedAt=new Date().toISOString();s.lastRun=run;s.lastError=null;
  s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);
  return {ok:true,run,state:pub(s)};
 }
 try{
  const at=new Date().toISOString();
  await runScraperHub(s,run);
  let scanned=[];
  let scannedFixtures=[];
  if(canScout(s)){
   if(!s.catalog||Date.now()-Date.parse(s.catalog.checkedAt)>86400000){
    const catalogResponse=await api(s,BASE+"/sports/","scout");s.catalog={checkedAt:new Date().toISOString(),sports:(catalogResponse.data||[]).filter(x=>x.active&&!x.has_outrights).map(x=>({key:x.key,title:x.title,group:x.group}))};run.catalogRefreshed=true;run.apiRemaining=catalogResponse.remaining;
   }
   if(!s.catalog.sports.length)throw Error("Нет активных рынков в каталоге.");
   const scannedSports=[];
    const scoutErrors=[];
    let totalUpcomingEvents=0;
    const maxScansPerRun=MAX_SCOUT_SPORTS_PER_RUN;
    for(let scan=0;scan<maxScansPerRun&&canScout(s);scan++){
     const chosen=chooseScoutSport(s.catalog.sports,s);
     s.cursor=chosen.state.cursor;
     s.priorityCursor=chosen.state.priorityCursor;
     s.priorityBurst=chosen.state.priorityBurst;
     const sport=chosen.sport;
     if(!sport)break;
     try{
      const q=await api(s,BASE+"/sports/"+encodeURIComponent(sport.key)+"/odds/?regions=eu,uk,us&markets=h2h&oddsFormat=decimal&dateFormat=iso","scout");
      run.apiRemaining=q.remaining;
      const upcoming=(q.data||[]).filter(e=>Date.parse(e.commence_time)>Date.now());
      scannedFixtures.push(...upcoming.map(e=>({
       eventId:String(e.id||""),providerEventId:String(e.id||""),provider:"the-odds-api",
       sportKey:sport.key,sportTitle:sport.title,home:e.home_team,away:e.away_team,
       commenceTime:e.commence_time,firstObservedAt:at
      })).filter(e=>e.eventId&&e.home&&e.away&&e.commenceTime));
      totalUpcomingEvents+=upcoming.length;
      scannedSports.push({key:sport.key,sport:sport.title,events:upcoming.length,checkedAt:new Date().toISOString()});
      scanned.push(...upcoming.flatMap(e=>analyse(e,at)));
     }catch(error){
      const message=String(error?.message||error);
      scoutErrors.push({sport:sport.title,error:message});
      // Provider quotas can be exhausted independently of the local daily counter.
      // Persist the pause so scheduled runs do not repeatedly hit an exhausted account.
      if(isQuotaLimitError(error))s.quotaStop=true;
      if(s.daily.calls>=8||s.daily.calls>=DAILY_CAP||s.quotaStop)break;
     }
    }
    run.scannedSports=scannedSports;
    run.scannedSport=scannedSports[0]?.sport||null;
    run.eventCount=totalUpcomingEvents;
    run.scoutRequestCount=scannedSports.length;
    run.scoutRotation={priorityCursor:s.priorityCursor,priorityScansSinceGeneral:s.priorityBurst,priorityGroup:"five QuantBet-supported football competitions",generalSportsRemainInRotation:true};
    run.agents.Scout={
     status:scoutErrors.length?(scannedSports.length?"partial":"error"):(scannedSports.length?"completed":"paused_quota"),
     sport:scannedSports[0]?.sport||null,
     sports:scannedSports,
     events:totalUpcomingEvents,
     requests:scannedSports.length,
     errors:scoutErrors,
     source:"The Odds API",
     checkedAt:at,
     note:"Один вид спорта проверяется за цикл; дневной лимит сканирования распределён по расписанию, четыре запроса зарезервированы для получения результатов."
    };
  }else{
   run.agents.Scout={status:"paused_quota",catalogCount:s.catalog?.sports?.length||0,note:"Scout остановлен на защитном пороге; ResultCollector продолжает использовать резерв запросов до общего лимита."};
  }
  if(!run.agents.Scout.status)run.agents.Scout={status:"paused_quota",note:"Сканирование временно приостановлено."};
  const matchFixtureMap=new Map((s.matchFixtures||[]).map(item=>[["the-odds-api",item.sportKey,item.eventId].join("|"),item]));
  for(const fixture of scannedFixtures)matchFixtureMap.set(["the-odds-api",fixture.sportKey,fixture.eventId].join("|"),fixture);
  s.matchFixtures=[...matchFixtureMap.values()].slice(-10000);
  s.learningEvents=mergeLearningEvents(s.learningEvents||[],scannedFixtures,scanned,at);
  run.matchFixturesDiscovered=scannedFixtures.length;
  run.learningEventsTotal=s.learningEvents.length;
  run.learningEventsWithOdds=s.learningEvents.filter(x=>(x.observations||[]).length>0).length;
  run.learningPartialMarkets=s.learningEvents.filter(x=>x.learningStatus==="market_observed_partial").length;
  const candidates=[];
  for(const item of scanned){
    const key=item.eventId+"|"+item.market+"|"+item.selection;
    const existing=(s.candidates||[]).find(x=>(x.candidateKey||[x.eventId,x.market,x.selection].join("|"))===key);
    if(existing){
      existing.lastOdds=item.bestOdds;existing.lastBookmaker=item.bookmaker;existing.lastQuoteUpdatedAt=item.quoteUpdatedAt;existing.lastCheckedAt=at;existing.lastConsensusProbability=item.consensusProbability;existing.lastCompleteMarket=item.completeMarket;
      existing.quoteHistory=[...(existing.quoteHistory||[{odds:existing.bestOdds,bookmaker:existing.bookmaker,checkedAt:existing.checkedAt,quoteUpdatedAt:existing.quoteUpdatedAt,consensusProbability:existing.consensusProbability,powerConsensusProbability:existing.powerConsensusProbability,edgeVsConsensus:existing.edgeVsConsensus,completeMarket:existing.completeMarket,quoteSet:existing.quoteSet}]),{odds:item.bestOdds,bookmaker:item.bookmaker,checkedAt:at,quoteUpdatedAt:item.quoteUpdatedAt,consensusProbability:item.consensusProbability,powerConsensusProbability:item.powerConsensusProbability,edgeVsConsensus:item.edgeVsConsensus,completeMarket:item.completeMarket,quoteSet:item.quoteSet}].slice(-30);
    }else{
      const freshCandidate={...item,candidateKey:key,firstOdds:item.bestOdds,firstBookmaker:item.bookmaker,firstCheckedAt:at,lastOdds:item.bestOdds,lastBookmaker:item.bookmaker,lastCheckedAt:at,quoteHistory:[{odds:item.bestOdds,bookmaker:item.bookmaker,checkedAt:at,quoteUpdatedAt:item.quoteUpdatedAt,consensusProbability:item.consensusProbability,powerConsensusProbability:item.powerConsensusProbability,edgeVsConsensus:item.edgeVsConsensus,completeMarket:item.completeMarket,quoteSet:item.quoteSet}]};
      candidates.push(freshCandidate);
    }
  }
  run.candidateCount=scanned.length;run.newUniqueCandidates=candidates.length;run.updatedExistingCandidates=scanned.length-candidates.length;
  run.agents.Analyst={status:"completed",candidates:candidates.length,note:"Анализирует все полученные котировки, включая неполные рынки; неполнота помечается, а не исключает матч. Консенсус не называется независимым прогнозом."};
  run.agents.Learning={status:"completed",fixtures:s.learningEvents.length,withOdds:run.learningEventsWithOdds,partialMarkets:run.learningPartialMarkets,withoutOdds:s.learningEvents.length-run.learningEventsWithOdds,note:"Все обнаруженные будущие матчи передаются в обучающий реестр. Неполные линии и отсутствие истории не блокируют наблюдение, накопление признаков и последующее обучение."};
  const rejected=[]; // Insufficient history or an incomplete market is a learning label, never an event rejection.
  run.approvedCount=0;run.rejectedCount=rejected.length;
  run.agents.Lab={...labReport(s),status:"data_collection",note:"Собираются исторические котировки и подтверждённые результаты. Прибыльность стратегии пока не подтверждена."};
  run.agents.Shield={status:"completed",mode:"paper_only",approved:0,rejected:rejected.length,note:"Shield допускает отдельный экспериментальный PAPER ONLY купон: шесть разных будущих событий, полная H2H-линия, свежие зафиксированные коэффициенты, источник и timestamp. Рыночный фаворит не считается независимым прогнозом; совместная вероятность и корреляции не валидированы. Реальные ставки и операции отключены."};
  const newKeys=new Set(candidates.map(c=>c.candidateKey));
  s.candidates=[...candidates.map(c=>({...c,decision:"learning",runId:run.id,learningLabel:c.completeMarket===true?"complete_market":"partial_market_or_limited_quotes",rejectionReasons:[]})),...(s.candidates||[])].slice(0,10000);
  s.rejected=(s.rejected||[]).slice(0,3000);
  run.agents.Journal={status:"completed",newUniqueCandidates:candidates.length,updatedQuoteSeries:run.updatedExistingCandidates,learningEvents:s.learningEvents.length,rejectedLogged:0,note:"Неполные данные хранятся как обучающие наблюдения; причина недостаточности не считается отказом матча."};
  await collectOneResultSet(s,run);
  const learnedSettled=(s.learningEvents||[]).filter(x=>s.results?.[x.eventId]?.completed).length;
  run.agents.Learning={...(run.agents.Learning||{}),settledFixtures:learnedSettled,awaitingResults:(s.learningEvents||[]).filter(x=>Date.parse(x.commenceTime)<=Date.now()&&!s.results?.[x.eventId]).length,note:"Все обнаруженные матчи остаются в обучающем реестре. Результаты подтягиваются по всем матчам, даже если у них не было полной линии или ставки."};
  // Settle previously registered experimental paper coupons only from verified final scores.
  for(const coupon of (s.paperCoupons||[]).filter(x=>x.status==="pending")){
    for(const leg of coupon.legs){
      const result=s.results?.[leg.eventId];
      if(leg.result!=="pending"||!result?.completed||!Array.isArray(result.scores))continue;
      const home=result.scores.find(x=>String(x.name||"").trim().toLowerCase()===String(result.home||"").trim().toLowerCase());
      const away=result.scores.find(x=>String(x.name||"").trim().toLowerCase()===String(result.away||"").trim().toLowerCase());
      if(!home||!away||!Number.isFinite(Number(home.score))||!Number.isFinite(Number(away.score)))continue;
      const actual=Number(home.score)===Number(away.score)?"Draw":Number(home.score)>Number(away.score)?result.home:result.away;
      const selected=String(leg.selection).trim().toLowerCase();
      const won=selected===String(actual).trim().toLowerCase()||(actual==="Draw"&&["draw","the draw","tie"].includes(selected));
      leg.result=won?"win":"loss";
      leg.finalScore=Number(home.score)+":"+Number(away.score);leg.resultCheckedAt=result.checkedAt;leg.resultSource=result.source;
    }
    const states=coupon.legs.map(x=>x.result);
    if(states.every(x=>x==="win"||x==="loss")){
      coupon.status=states.includes("loss")?"lost":"won";
      coupon.payout=coupon.status==="lost"?0:Number((coupon.stake*coupon.legs.reduce((n,x)=>n*x.odds,1)).toFixed(2));
      coupon.settledAt=new Date().toISOString();
    }
  }
  const hasPendingPaper=(s.paperCoupons||[]).some(x=>x.status==="pending");
  if(!hasPendingPaper){
    const pool=(s.candidates||[]).map(x=>({...x,bestOdds:x.lastOdds??x.bestOdds,bookmaker:x.lastBookmaker??x.bookmaker,
      checkedAt:x.lastCheckedAt??x.checkedAt,quoteUpdatedAt:x.lastQuoteUpdatedAt??x.quoteUpdatedAt,
      consensusProbability:x.lastConsensusProbability??x.consensusProbability,completeMarket:x.lastCompleteMarket??x.completeMarket}));
    const built=buildExperimentalSixLegCoupon(pool);
    const seen=new Set((s.paperCoupons||[]).map(x=>x.fingerprint));
    if(built.eligible&&!seen.has(built.fingerprint)){
      const coupon={...built,id:"QBA-PAPER-"+(s.paperCoupons||[]).length+"-"+built.fingerprint.slice(0,24),
        status:"pending",source:"The Odds API",createdAt:new Date().toISOString(),
        legs:built.legs.map(x=>({...x,result:"pending"}))};
      s.paperCoupons=[...(s.paperCoupons||[]),coupon].slice(-500);
      run.agents.Shield={status:"completed",mode:"paper_only",approved:1,rejected:rejected.length,
        couponId:coupon.id,classification:coupon.classification,
        note:"Автоматически создан экспериментальный бумажный купон из шести разных событий. Совместная вероятность и корреляции не валидированы; прибыльность не доказана. Реальные ставки запрещены."};
      run.paperCouponCreated=coupon.id;run.approvedCount=1;run.approvalType="experimental_paper_coupon";
    }else{
      run.paperCouponCreated=null;
      run.paperCouponReason=built.eligible?"Такой набор из шести событий уже зарегистрирован; повтор не создаётся.":built.reason;
      run.agents.Shield.note=built.eligible?"Повторный купон с теми же событиями запрещён.":built.reason+" Реальные ставки запрещены.";
    }
  }else{
    run.paperCouponCreated=null;
    run.paperCouponReason="Есть незавершённый экспериментальный купон; новый не создаётся до его расчёта.";
  }
  try{
   const journalAt=new Date().toISOString();
   const cached=buildCachedForecastInputs([...(s.candidates||[]),...(s.matchFixtures||[])],journalAt);
   const openMatchday=await loadOpenMatchdaySnapshot(s,run,journalAt);
   s.learningEvents=mergeLearningEvents(s.learningEvents||[],openMatchday?.events||[],[],journalAt);
   run.agents.Learning={status:"completed",fixtures:s.learningEvents.length,withOdds:s.learningEvents.filter(x=>(x.observations||[]).length>0).length,
    partialMarkets:s.learningEvents.filter(x=>x.learningStatus==="market_observed_partial").length,
    withoutOdds:s.learningEvents.filter(x=>(x.observations||[]).length===0).length,
    note:"Реестр включает старые матчи и котировки, новые наблюдения Scout и будущие матчи Open Matchday; неполные данные не исключаются."};
   const eventMerge=mergeForecastEvents(openMatchday?.events||[],cached.events);
  const forecastEvents=eventMerge.events;
  const fixtureSource=eventMerge.diagnostics.addedScoutEvents&&openMatchday?.events?.length?"open-matchday+cached-scout":openMatchday?.events?.length?"open-matchday":"cached-scout";
   const historicalResults={...(openMatchday?.historicalResults||{}),...(s.results||{})};
   const quoteLinks=linkCachedQuotesToForecastEvents(cached.quoteRows,forecastEvents);
   const journal=await registerIndependentForecasts({ storage:createQbaForecastStorage(),
    events:forecastEvents,candidates:s.candidates||[],historicalResults,
    scannedQuotes:quoteLinks.rows,now:journalAt
   });
   run.agents.ForecastRegistrar={
    ...journal,cacheDiagnostics:cached.diagnostics,eventMergeDiagnostics:eventMerge.diagnostics,quoteLinkDiagnostics:quoteLinks.diagnostics,
    fixtureSource,
    fixtureSourceCommit:openMatchday?.sourceCommit||null,
    status:journal.status==="blocked_model_identity"?"blocked_model_identity":journal.failed||journal.matchRegistry?.failed||journal.quotes.failed||journal.settlements.failed?"partial":"completed",
    mode:openMatchday?.events?.length?"open_matchday_and_cached_quotes":"current_and_cached_fixtures"
   };
   run.agents.MatchRegistry={...(journal.matchRegistry||{}),status:journal.matchRegistry?.status||"completed",note:"Каждый обнаруженный матч записывается независимо от допуска к прогнозу и временного окна T−26h."};
   s.forecastJournalSummary={checkedAt:journalAt,cacheDiagnostics:cached.diagnostics,eventMergeDiagnostics:eventMerge.diagnostics,quoteLinkDiagnostics:quoteLinks.diagnostics,fixtureSource,fixtureSourceCommit:openMatchday?.sourceCommit||null,...journal};
  }catch(error){
   run.agents.ForecastRegistrar={status:"error",error:String(error?.message||error)};
   run.agents.MatchRegistry={status:"error",error:String(error?.message||error)};
  }
  run.agents.Lab={...labReport(s),status:"data_collection",note:"Сбор и сверка результатов выполняются автоматически. Показатели описательные; решение о стратегии и допуске не принимается."};
  run.agents.Coordinator={status:"completed",sequence:["Scout","ScraperHub","MatchRegistry","Learning","Analyst","ResultCollector","ForecastRegistrar","Lab","Shield","Journal"],note:"Все обнаруженные матчи передаются в обучающий реестр независимо от полноты линии и готовности стратегии; Shield отдельно контролирует экспериментальные бумажные купоны; реальные ставки отключены."};
  run.status="completed";run.finishedAt=new Date().toISOString();s.lastRun=run;s.lastError=null;s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:true,run,state:pub(s)};
 }catch(e){run.status="error";run.error=String(e?.message||e);run.finishedAt=new Date().toISOString();run.agents.Coordinator={status:"error",note:"Остановлено безопасно; причина записана."};s.lastRun=run;s.lastError={message:run.error,at:run.finishedAt};s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:false,run,state:pub(s)}}
}
export default async function handler(req,res){
 res.setHeader("Cache-Control","no-store");
 try{
  if(req.method==="GET"&&req.query?.status==="1"){const [s,runner]=await Promise.all([read(),loadRunnerTelemetry()]);const state=pub(s);state.pythonRunnerAt=runner?.runAt||null;state.engineAgentTeam=runner?.engineAgentTeam||null;state.quantumMasterModel=runner?.quantumMasterModel||null;state.agentBus=runner?.agentBus||null;state.researchRegistry=runner?.researchRegistry||null;return res.status(200).json({ok:true,storageBackend:"supabase-postgres",state})}
  if(req.method==="GET"&&req.query?.backupState==="1"){const secret=process.env.CRON_SECRET;const authorizedBySecret=isAuthorizedLedgerExport(req,secret);const authorizedByGitHubOidc=authorizedBySecret?false:await isAuthorizedGitHubActionsOidc(req);if(!authorizedBySecret&&!authorizedByGitHubOidc)return res.status(401).json({ok:false,error:"Unauthorized"});const state=await read();return res.status(200).json({ok:true,storageBackend:"supabase-postgres",state})}
  if(req.method==="GET"&&req.query?.backupCache==="1"){const secret=process.env.CRON_SECRET;const authorizedBySecret=isAuthorizedLedgerExport(req,secret);const authorizedByGitHubOidc=authorizedBySecret?false:await isAuthorizedGitHubActionsOidc(req);if(!authorizedBySecret&&!authorizedByGitHubOidc)return res.status(401).json({ok:false,error:"Unauthorized"});const limit=Math.max(1,Math.min(2,Number(req.query.limit)||2));const offset=Math.max(0,Number(req.query.offset)||0);const page=await readQbaCachePage(limit,offset);return res.status(200).json({ok:true,storageBackend:"supabase-postgres",...page})}
  if(req.method==="GET"&&req.query?.ledgerKind){const secret=process.env.CRON_SECRET;const authorizedBySecret=isAuthorizedLedgerExport(req,secret);const authorizedByGitHubOidc=authorizedBySecret?false:await isAuthorizedGitHubActionsOidc(req);if(!authorizedBySecret&&!authorizedByGitHubOidc)return res.status(401).json({ok:false,error:"Unauthorized"});const page=await exportLedgerPage({kind:String(req.query.ledgerKind),cursor:typeof req.query.cursor==="string"?req.query.cursor:undefined,limit:req.query.limit,storage:createQbaForecastStorage()});return res.status(200).json({ok:true,...page})}
  const secret=process.env.CRON_SECRET;const cron=!!secret&&req.headers.authorization==="Bearer "+secret;
  const origin=req.headers.origin;const manual=req.method==="POST"&&(origin==="https://quantum-betting-analytics.vercel.app"||/^https?:\/\/localhost(?::\d+)?$/.test(origin||""));
  if(req.method==="GET"&&!cron)return res.status(401).json({ok:false,error:"Unauthorized"});
  if(req.method==="POST"&&!manual)return res.status(403).json({ok:false,error:"Manual run only from app origin"});
  if(req.method!=="GET"&&req.method!=="POST"){res.setHeader("Allow","GET, POST");return res.status(405).json({ok:false,error:"Method not allowed"})}
  const out=await execute(cron?"Vercel Schedule":"Dashboard");return res.status(out.ok?200:503).json(out);
 }catch(e){return res.status(500).json({ok:false,error:String(e?.message||e)})}
}
