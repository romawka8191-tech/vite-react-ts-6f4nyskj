import { get, put } from "@vercel/blob";
const PATH="quantum-betting-analytics/agents-state.json";
const CAP=12;
const today=()=>new Date().toISOString().slice(0,10);
async function loadState(){
  try{const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});if(!b)return {daily:{day:today(),calls:0}};const s=JSON.parse(await new Response(b.stream).text());return {...s,daily:s.daily||{day:today(),calls:0}}}
  catch(e){if(/not found|does not exist|404/i.test(String(e?.message||e)))return {daily:{day:today(),calls:0}};throw e}
}
async function saveState(s){await put(PATH,JSON.stringify(s),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"})}
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  const key=process.env.ODDS_API_KEY,sport=String(req.query.sport||"");
  if(!key)return res.status(503).json({ok:false,error:"ODDS_API_KEY is not configured"});
  if(!/^[a-zA-Z0-9_]+$/.test(sport))return res.status(400).json({ok:false,error:"Invalid sport key"});
  try{
    const s=await loadState();
    if(s.daily.day!==today())s.daily={day:today(),calls:0};
    if(s.daily.calls>=CAP)return res.status(429).json({ok:false,error:"Daily API safety cap reached (12 requests)."});
    const u=new URL("https://api.the-odds-api.com/v4/sports/"+sport+"/scores/");
    u.searchParams.set("apiKey",key);u.searchParams.set("daysFrom","3");u.searchParams.set("dateFormat","iso");
    const r=await fetch(u);s.daily.calls++;
    const data=await r.json();await saveState(s);
    if(!r.ok)return res.status(r.status).json({ok:false,error:data.message||"Odds API scores error",remaining:r.headers.get("x-requests-remaining")});
    return res.status(200).json({ok:true,source:"The Odds API Scores",checkedAt:new Date().toISOString(),remaining:r.headers.get("x-requests-remaining"),events:(data||[]).map(e=>({id:e.id,home:e.home_team,away:e.away_team,completed:e.completed,scores:e.scores||[],commenceTime:e.commence_time}))});
  }catch(e){return res.status(502).json({ok:false,error:String(e?.message||e)})}
}
