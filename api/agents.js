import { get, put } from "@vercel/blob";
import { analyzeH2H } from "./quant.js";
const PATH="quantum-betting-analytics/agents-state.json";
const BASE="https://api.the-odds-api.com/v4";
const DAILY_CAP=12;
const day=()=>new Date().toISOString().slice(0,10);
const fresh=()=>({version:2,catalog:null,cursor:0,daily:{day:day(),calls:0},runs:[],candidates:[],rejected:[],results:{},scoreChecks:{},lastRun:null,lastError:null});
const token=()=>process.env.BLOB_READ_WRITE_TOKEN;
async function read(){
  try{const b=await get(PATH,{access:"private",token:token()});if(!b)return fresh();const x=JSON.parse(await new Response(b.stream).text());return {...fresh(),...x,daily:x.daily||{day:day(),calls:0},results:x.results||{},scoreChecks:x.scoreChecks||{}}}
  catch(e){if(/not found|does not exist|404/i.test(String(e?.message||e)))return fresh();throw e}
}
async function write(s){s.updatedAt=new Date().toISOString();await put(PATH,JSON.stringify(s),{access:"private",token:token(),addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"})}
function reset(s){if(s.daily.day!==day()){s.daily={day:day(),calls:0};s.quotaStop=false}}
async function api(s,url,kind="scout"){
  reset(s);
  if(s.daily.calls>=DAILY_CAP)throw Error("Защитный лимит The Odds API: 12 запросов за UTC-день.");
  if(kind==="scout"&&s.daily.calls>=8)throw Error("Дневной резерв сохранён для получения результатов: новые сканы приостановлены после 8 запросов.");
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
function pub(s){return {updatedAt:s.updatedAt,lastRun:s.lastRun,lastError:s.lastError,daily:s.daily,catalogCount:s.catalog?.sports?.length||0,totalCandidates:s.candidates?.length||0,totalRejected:s.rejected?.length||0,lab:labReport(s),resultEvents:Object.keys(s.results||{}).length,recentRuns:(s.runs||[]).slice(0,10),recentCandidates:(s.candidates||[]).slice(0,30).map(c=>attachOutcome(c,s.results?.[c.eventId])),recentRejected:(s.rejected||[]).slice(0,30)}}
async function collectOneResultSet(s,run){
  const now=Date.now(),graceMs=3*60*60*1000;
  const unresolved=(s.candidates||[]).filter(c=>Number.isFinite(Date.parse(c.commenceTime))&&Date.parse(c.commenceTime)<=now&&!s.results?.[c.eventId]);
  const ready=unresolved.filter(c=>now-Date.parse(c.commenceTime)>=graceMs);
  const recent=unresolved.filter(c=>now-Date.parse(c.commenceTime)<graceMs);
  const sports=[...new Set(ready.map(c=>c.sportKey).filter(Boolean))].sort((a,b)=>(Date.parse(s.scoreChecks?.[a]||"1970-01-01")-Date.parse(s.scoreChecks?.[b]||"1970-01-01")));
  const dueSports=sports.filter(k=>!s.scoreChecks?.[k]||now-Date.parse(s.scoreChecks[k])>=2*60*60*1000);
  const sport=dueSports[0];
  const pendingEvents=new Set(unresolved.map(c=>c.eventId)).size;
  if(!sport){
    const future=(s.candidates||[]).filter(c=>Number.isFinite(Date.parse(c.commenceTime))&&Date.parse(c.commenceTime)>now);
    const nextKickoff=future.length?new Date(Math.min(...future.map(c=>Date.parse(c.commenceTime)))).toISOString():null;
    const nextCheckAt=sports.length?new Date(Math.min(...sports.map(k=>Date.parse(s.scoreChecks[k])+2*60*60*1000))).toISOString():null;
    const status=dueSports.length===0&&sports.length>0?"waiting_cooldown":recent.length?"waiting_completion_window":"waiting_events";
    run.agents.ResultCollector={status,pendingEvents,recentlyStartedEvents:new Set(recent.map(c=>c.eventId)).size,upcomingEvents:new Set(future.map(c=>c.eventId)).size,nextKickoff,nextCheckAt,note:status==="waiting_cooldown"?"Результаты уже запрашивались; следующая проверка после защитного интервала.":status==="waiting_completion_window"?"Матчи начались недавно; сборщик ждёт вероятного завершения, чтобы не тратить запросы впустую.":"Нет матчей, готовых к проверке результата."};
    return;
  }
  if(s.daily.calls>=DAILY_CAP||s.quotaStop){run.agents.ResultCollector={status:"waiting_quota",pendingEvents,note:"Ожидает свободной API-квоты."};return}
  const q=await api(s,BASE+"/sports/"+encodeURIComponent(sport)+"/scores/?daysFrom=3&dateFormat=iso","results");
  const checkedAt=new Date().toISOString();s.scoreChecks[sport]=checkedAt;
  let saved=0;
  for(const e of q.data||[]){
    if(e.completed&&Array.isArray(e.scores)&&e.id){const vals=e.scores.map(x=>({name:String(x.name||"").trim(),score:Number(x.score)}));const h=vals.find(x=>x.name.toLowerCase()===String(e.home_team||"").trim().toLowerCase());const a=vals.find(x=>x.name.toLowerCase()===String(e.away_team||"").trim().toLowerCase());if(h&&a&&Number.isFinite(h.score)&&Number.isFinite(a.score)){s.results[e.id]={eventId:e.id,sportKey:sport,home:e.home_team,away:e.away_team,commenceTime:e.commence_time,completed:true,scores:e.scores,homeScore:h.score,awayScore:a.score,source:"The Odds API Scores",checkedAt};saved++}}
  }
  run.apiRemainingAfterScores=q.remaining;
  run.agents.ResultCollector={status:"completed",sport,eventsReturned:(q.data||[]).length,finalResultsSaved:saved,pendingEvents,checkedAt,source:"The Odds API Scores",nextCheckAt:new Date(Date.parse(checkedAt)+2*60*60*1000).toISOString()};
}
async function execute(trigger){
 const s=await read();reset(s);const run={id:"run_"+Date.now(),trigger,startedAt:new Date().toISOString(),status:"running",agents:{},eventCount:0,candidateCount:0,approvedCount:0,rejectedCount:0};
 if(s.daily.calls>=DAILY_CAP||s.quotaStop){run.status="paused_quota";run.error="Защитная пауза: дневной лимит или остаток API-квоты достигнут.";run.finishedAt=new Date().toISOString();s.lastRun=run;s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:true,run,state:pub(s)}}
 try{
  const at=new Date().toISOString();
  let scanned=[];
  if(s.daily.calls<8&&!s.quotaStop){
   if(!s.catalog||Date.now()-Date.parse(s.catalog.checkedAt)>86400000){
    const catalogResponse=await api(s,BASE+"/sports/","scout");s.catalog={checkedAt:new Date().toISOString(),sports:(catalogResponse.data||[]).filter(x=>x.active&&!x.has_outrights).map(x=>({key:x.key,title:x.title,group:x.group}))};run.catalogRefreshed=true;run.apiRemaining=catalogResponse.remaining;
   }
   if(!s.catalog.sports.length)throw Error("Нет активных рынков в каталоге.");
   if(s.daily.calls<5){
    const sport=s.catalog.sports[s.cursor%s.catalog.sports.length];s.cursor=(s.cursor+1)%s.catalog.sports.length;run.scannedSport=sport;
    const q=await api(s,BASE+"/sports/"+encodeURIComponent(sport.key)+"/odds/?regions=eu,uk,us&markets=h2h&oddsFormat=decimal&dateFormat=iso","scout");run.apiRemaining=q.remaining;
    const upcoming=(q.data||[]).filter(e=>Date.parse(e.commence_time)>Date.now());run.eventCount=upcoming.length;
    run.agents.Scout={status:"completed",sport:sport.title,events:upcoming.length,source:"The Odds API",checkedAt:at};
    scanned=upcoming.flatMap(e=>analyse(e,at));
   }else{
    run.agents.Scout={status:"paused_quota",catalogCount:s.catalog.sports.length,note:"Лимит сканирования на сегодня достигнут; запросы зарезервированы для получения результатов."};
   }
  }else{
   run.agents.Scout={status:"paused_quota",catalogCount:s.catalog?.sports?.length||0,note:"Сканирование приостановлено, чтобы сохранить дневной резерв для получения результатов."};
  }
  if(!run.agents.Scout.status)run.agents.Scout={status:"paused_quota",note:"Сканирование временно приостановлено."};
  const candidates=[];
  for(const item of scanned){
    const key=item.eventId+"|"+item.market+"|"+item.selection;
    const existing=(s.candidates||[]).find(x=>(x.candidateKey||[x.eventId,x.market,x.selection].join("|"))===key);
    if(existing){
      existing.lastOdds=item.bestOdds;existing.lastBookmaker=item.bookmaker;existing.lastQuoteUpdatedAt=item.quoteUpdatedAt;existing.lastCheckedAt=at;
      existing.quoteHistory=[...(existing.quoteHistory||[{odds:existing.bestOdds,bookmaker:existing.bookmaker,checkedAt:existing.checkedAt,quoteUpdatedAt:existing.quoteUpdatedAt,consensusProbability:existing.consensusProbability,powerConsensusProbability:existing.powerConsensusProbability,edgeVsConsensus:existing.edgeVsConsensus,completeMarket:existing.completeMarket,quoteSet:existing.quoteSet}]),{odds:item.bestOdds,bookmaker:item.bookmaker,checkedAt:at,quoteUpdatedAt:item.quoteUpdatedAt,consensusProbability:item.consensusProbability,powerConsensusProbability:item.powerConsensusProbability,edgeVsConsensus:item.edgeVsConsensus,completeMarket:item.completeMarket,quoteSet:item.quoteSet}].slice(-30);
    }else{
      const freshCandidate={...item,candidateKey:key,firstOdds:item.bestOdds,firstBookmaker:item.bookmaker,firstCheckedAt:at,lastOdds:item.bestOdds,lastBookmaker:item.bookmaker,lastCheckedAt:at,quoteHistory:[{odds:item.bestOdds,bookmaker:item.bookmaker,checkedAt:at,quoteUpdatedAt:item.quoteUpdatedAt,consensusProbability:item.consensusProbability,powerConsensusProbability:item.powerConsensusProbability,edgeVsConsensus:item.edgeVsConsensus,completeMarket:item.completeMarket,quoteSet:item.quoteSet}]};
      candidates.push(freshCandidate);
    }
  }
  run.candidateCount=scanned.length;run.newUniqueCandidates=candidates.length;run.updatedExistingCandidates=scanned.length-candidates.length;
  run.agents.Analyst={status:"completed",candidates:candidates.length,note:"Лучшие цены сопоставлены с нормализованным консенсусом букмекеров; собственная вероятность не заявляется."};
  const rejected=candidates.map(c=>({c,reasons:[...(Date.parse(c.commenceTime)<=Date.now()?["Событие уже началось."]:[]),...(!(c.bestOdds>1)?["Некорректный коэффициент."]:[]),...(!c.bookmaker||!c.checkedAt?["Нет источника/времени котировки."]:[]),"Lab собирает историю; стратегия ещё не подтверждена."]}));
  run.approvedCount=0;run.rejectedCount=rejected.length;
  run.agents.Lab={...labReport(s),status:"data_collection",note:"Собираются исторические котировки и подтверждённые результаты. Прибыльность стратегии пока не подтверждена."};
  run.agents.Shield={status:"blocked",approved:0,rejected:rejected.length,note:"Без пройденного бэктеста купоны не регистрируются. Реальные ставки отключены."};
  const newKeys=new Set(candidates.map(c=>c.candidateKey));
  s.candidates=[...candidates.map(c=>({...c,decision:"watching",runId:run.id,rejectionReasons:["Lab собирает историю; Shield закрыт до проверки стратегии."]})),...(s.candidates||[])].slice(0,3000);
  s.rejected=[...rejected.map(x=>({event:x.c.event,selection:x.c.selection,reason:x.reasons.join(" "),checkedAt:at,runId:run.id})),...(s.rejected||[])].slice(0,3000);
  run.agents.Journal={status:"completed",newUniqueCandidates:candidates.length,updatedQuoteSeries:run.updatedExistingCandidates,rejectedLogged:rejected.length};
  await collectOneResultSet(s,run);
  run.agents.Lab={...labReport(s),status:"data_collection",note:"Сбор и сверка результатов выполняются автоматически. Показатели описательные; решение о стратегии и допуске не принимается."};
  run.agents.Coordinator={status:"completed",sequence:["Scout","Analyst","ResultCollector","Lab","Shield","Journal"],note:"Уникальные исходы дедуплицированы, котировки накапливаются во временном ряду; Shield остаётся заблокированным."};
  run.status="completed";run.finishedAt=new Date().toISOString();s.lastRun=run;s.lastError=null;s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:true,run,state:pub(s)};
 }catch(e){run.status="error";run.error=String(e?.message||e);run.finishedAt=new Date().toISOString();run.agents.Coordinator={status:"error",note:"Остановлено безопасно; причина записана."};s.lastRun=run;s.lastError={message:run.error,at:run.finishedAt};s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:false,run,state:pub(s)}}
}
export default async function handler(req,res){
 res.setHeader("Cache-Control","no-store");
 try{
  if(req.method==="GET"&&req.query?.status==="1"){const s=await read();return res.status(200).json({ok:true,state:pub(s)})}
  const secret=process.env.CRON_SECRET;const cron=!!secret&&req.headers.authorization==="Bearer "+secret;
  const origin=req.headers.origin;const manual=req.method==="POST"&&(origin==="https://quantum-betting-analytics.vercel.app"||/^https?:\/\/localhost(?::\d+)?$/.test(origin||""));
  if(req.method==="GET"&&!cron)return res.status(401).json({ok:false,error:"Unauthorized"});
  if(req.method==="POST"&&!manual)return res.status(403).json({ok:false,error:"Manual run only from app origin"});
  if(req.method!=="GET"&&req.method!=="POST"){res.setHeader("Allow","GET, POST");return res.status(405).json({ok:false,error:"Method not allowed"})}
  const out=await execute(cron?"Vercel Schedule":"Dashboard");return res.status(out.ok?200:503).json(out);
 }catch(e){return res.status(500).json({ok:false,error:String(e?.message||e)})}
}
