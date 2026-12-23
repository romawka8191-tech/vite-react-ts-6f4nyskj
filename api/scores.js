import { readQbaAgentState, writeQbaAgentState } from "../lib/qba-primary-storage.js";
const CAP=12;
const today=()=>new Date().toISOString().slice(0,10);

async function reserveDailyApiCall(){
  for(let attempt=0;attempt<8;attempt++){
    const stored=await readQbaAgentState();
    const current=stored?.state&&typeof stored.state==="object"
      ?stored.state
      :{version:2,candidates:[],rejected:[],results:{},scoreChecks:{},runs:[],scrapers:{}};
    const daily=current.daily?.day===today()
      ?{...current.daily}
      :{day:today(),calls:0};
    if(Number(daily.calls||0)>=CAP)return null;
    daily.calls=Number(daily.calls||0)+1;
    const next={...current,daily,updatedAt:new Date().toISOString()};
    const result=await writeQbaAgentState(next,Number(stored?.revision||0));
    if(result?.ok)return {calls:daily.calls,revision:Number(result.revision||0)};
  }
  throw new Error("Could not reserve an API call after repeated concurrent state changes");
}

export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  const key=process.env.ODDS_API_KEY,sport=String(req.query.sport||"");
  if(!key)return res.status(503).json({ok:false,error:"ODDS_API_KEY is not configured"});
  if(!/^[a-zA-Z0-9_]+$/.test(sport))return res.status(400).json({ok:false,error:"Invalid sport key"});
  try{
    const reservation=await reserveDailyApiCall();
    if(!reservation)return res.status(429).json({ok:false,error:"Daily API safety cap reached (12 requests)."});
    const u=new URL("https://api.the-odds-api.com/v4/sports/"+sport+"/scores/");
    u.searchParams.set("apiKey",key);u.searchParams.set("daysFrom","3");u.searchParams.set("dateFormat","iso");
    const upstream=await fetch(u);
    const data=await upstream.json().catch(()=>({}));
    if(!upstream.ok)return res.status(upstream.status).json({ok:false,error:data.message||"Odds API scores error",remaining:upstream.headers.get("x-requests-remaining")});
    return res.status(200).json({ok:true,source:"The Odds API Scores",checkedAt:new Date().toISOString(),remaining:upstream.headers.get("x-requests-remaining"),reservedCalls:reservation.calls,events:(data||[]).map(e=>({id:e.id,home:e.home_team,away:e.away_team,completed:e.completed,scores:e.scores||[],commenceTime:e.commence_time}))});
  }catch(e){return res.status(502).json({ok:false,error:String(e?.message||e)})}
}
