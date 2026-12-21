import { get, put } from "@vercel/blob";
const PATH="quantum-betting-analytics/agents-state.json";
const BASE="https://api.the-odds-api.com/v4";
const DAILY_CAP=12;
const day=()=>new Date().toISOString().slice(0,10);
const fresh=()=>({version:1,catalog:null,cursor:0,daily:{day:day(),calls:0},runs:[],candidates:[],rejected:[],lastRun:null,lastError:null});
const token=()=>process.env.BLOB_READ_WRITE_TOKEN;
async function read(){
  try{const b=await get(PATH,{access:"private",token:token()});if(!b)return fresh();const x=JSON.parse(await new Response(b.stream).text());return {...fresh(),...x,daily:x.daily||{day:day(),calls:0}}}
  catch(e){if(/not found|does not exist|404/i.test(String(e?.message||e)))return fresh();throw e}
}
async function write(s){s.updatedAt=new Date().toISOString();await put(PATH,JSON.stringify(s),{access:"private",token:token(),addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"})}
function reset(s){if(s.daily.day!==day()){s.daily={day:day(),calls:0};s.quotaStop=false}}
async function odds(s,url){
  reset(s);if(s.daily.calls>=DAILY_CAP)throw Error("Защитный лимит The Odds API: 12 запросов за UTC-день.");
  const key=process.env.ODDS_API_KEY;if(!key)throw Error("ODDS_API_KEY не настроен.");
  const u=new URL(url);u.searchParams.set("apiKey",key);
  const r=await fetch(u);s.daily.calls++;
  const remaining=r.headers.get("x-requests-remaining");const data=await r.json().catch(()=>({}));
  if(!r.ok)throw Error(data.message||("The Odds API HTTP "+r.status));
  if(remaining!==null&&Number(remaining)<=3)s.quotaStop=true;
  return {data,remaining:remaining===null?null:Number(remaining)};
}
function median(a){a=a.filter(Number.isFinite).sort((x,y)=>x-y);if(!a.length)return null;const m=Math.floor(a.length/2);return a.length%2?a[m]:(a[m-1]+a[m])/2}
function analyse(e,at){
  const books=(e.bookmakers||[]).map(b=>{const m=(b.markets||[]).find(x=>x.key==="h2h");const os=(m?.outcomes||[]).filter(o=>Number(o.price)>1);const sum=os.reduce((n,o)=>n+1/Number(o.price),0);return os.length>=2&&sum?{name:b.title,updatedAt:b.last_update||null,os:os.map(o=>({name:o.name,price:Number(o.price),p:(1/Number(o.price))/sum}))}:null}).filter(Boolean);
  const names=[...new Set(books.flatMap(b=>b.os.map(o=>o.name)))];
  return names.map(name=>{const prices=books.flatMap(b=>b.os.filter(o=>o.name===name).map(o=>({...o,book:b.name,updatedAt:b.updatedAt})));if(!prices.length)return null;
    const p=median(books.map(b=>b.os.find(o=>o.name===name)?.p));const best=prices.reduce((a,b)=>b.price>a.price?b:a);
    return {eventId:e.id,sportKey:e.sport_key,sportTitle:e.sport_title,event:e.home_team+" — "+e.away_team,home:e.home_team,away:e.away_team,commenceTime:e.commence_time,market:"h2h",selection:name,bestOdds:best.price,bookmaker:best.book,quoteUpdatedAt:best.updatedAt,consensusProbability:p,edgeVsConsensus:p?best.price*p-1:null,booksCompared:prices.length,checkedAt:at,interpretation:"Сравнение с консенсусом букмекеров, не независимый прогноз."};
  }).filter(Boolean)
}
function pub(s){return {updatedAt:s.updatedAt,lastRun:s.lastRun,lastError:s.lastError,daily:s.daily,catalogCount:s.catalog?.sports?.length||0,totalCandidates:s.candidates?.length||0,totalRejected:s.rejected?.length||0,recentRuns:(s.runs||[]).slice(0,10),recentCandidates:(s.candidates||[]).slice(0,30),recentRejected:(s.rejected||[]).slice(0,30)}}
async function execute(trigger){
 const s=await read();reset(s);const run={id:"run_"+Date.now(),trigger,startedAt:new Date().toISOString(),status:"running",agents:{},eventCount:0,candidateCount:0,approvedCount:0,rejectedCount:0};
 if(s.daily.calls>=DAILY_CAP||s.quotaStop){run.status="paused_quota";run.error="Защитная пауза: дневной лимит или остаток API-квоты достигнут.";run.finishedAt=new Date().toISOString();s.lastRun=run;s.runs=[run,...(s.runs||[])].slice(0,100);await write(s);return {ok:true,run,state:pub(s)}}
 try{
  if(!s.catalog||Date.now()-Date.parse(s.catalog.checkedAt)>86400000){
   const c=await odds(s,BASE+"/sports/");s.catalog={checkedAt:new Date().toISOString(),sports:(c.data||[]).filter(x=>x.active&&!x.has_outrights).map(x=>({key:x.key,title:x.title,group:x.group}))};run.catalogRefreshed=true;run.apiRemaining=c.remaining;
  }
  run.agents.Scout={status:"completed",catalogCount:s.catalog.sports.length};
  if(!s.catalog.sports.length)throw Error("Нет активных рынков в каталоге.");
  if(s.quotaStop)throw Error("Остаток квоты The Odds API достиг защитного порога (3 запроса).");
  const sport=s.catalog.sports[s.cursor%s.catalog.sports.length];s.cursor=(s.cursor+1)%s.catalog.sports.length;run.scannedSport=sport;
  const q=await odds(s,BASE+"/sports/"+encodeURIComponent(sport.key)+"/odds/?regions=eu,uk,us&markets=h2h&oddsFormat=decimal&dateFormat=iso");run.apiRemaining=q.remaining;
  const at=new Date().toISOString();const upcoming=(q.data||[]).filter(e=>Date.parse(e.commence_time)>Date.now());run.eventCount=upcoming.length;
  run.agents.Scout={status:"completed",sport:sport.title,events:upcoming.length,source:"The Odds API",checkedAt:at};
  const candidates=upcoming.flatMap(e=>analyse(e,at));run.candidateCount=candidates.length;
  run.agents.Analyst={status:"completed",candidates:candidates.length,note:"Лучшие цены сопоставлены с нормализованным консенсусом букмекеров; собственная вероятность не заявляется."};
  const lab={status:"insufficient_labeled_history",observations:0,note:"Истории с результатами и историческими ценами пока недостаточно для честного бэктеста."};run.agents.Lab=lab;
  const rejected=candidates.map(c=>({c,reasons:[...(Date.parse(c.commenceTime)<=Date.now()?["Событие уже началось."]:[]),...(!(c.bestOdds>1)?["Некорректный коэффициент."]:[]),...(!c.bookmaker||!c.checkedAt?["Нет источника/времени котировки."]:[]), "Lab не подтвердил стратегию на исторической выборке; автодопуск закрыт."]}));
  run.approvedCount=0;run.rejectedCount=rejected.length;
  run.agents.Shield={status:"blocked",approved:0,rejected:rejected.length,note:"Без пройденного бэктеста купоны не регистрируются. Реальные ставки отключены."};
  s.candidates=[...candidates.map(c=>({...c,decision:"rejected",runId:run.id,rejectionReasons:rejected.find(x=>x.c===c)?.reasons||[]})),...(s.candidates||[])].slice(0,500);
  s.rejected=[...rejected.map(x=>({event:x.c.event,selection:x.c.selection,reason:x.reasons.join(" "),checkedAt:at,runId:run.id})),...(s.rejected||[])].slice(0,1000);
  run.agents.Journal={status:"completed",candidatesLogged:candidates.length,rejectedLogged:rejected.length};
  run.agents.Coordinator={status:"completed",sequence:["Scout","Analyst","Lab","Shield","Journal"],note:"Все этапы цикла завершены; автодопуск купона закрыт до подтверждённого бэктеста."};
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
