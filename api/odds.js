export default async function handler(req,res){
  const key=process.env.ODDS_API_KEY, sport=String(req.query.sport||"");
  if(!key)return res.status(503).json({ok:false,error:"ODDS_API_KEY is not configured"});
  if(!/^[a-zA-Z0-9_]+$/.test(sport))return res.status(400).json({ok:false,error:"Invalid sport key"});
  try{
    const u=new URL("https://api.the-odds-api.com/v4/sports/"+sport+"/odds/");
    u.searchParams.set("apiKey",key);u.searchParams.set("regions","eu,uk,us");u.searchParams.set("markets","h2h");u.searchParams.set("oddsFormat","decimal");u.searchParams.set("dateFormat","iso");
    const r=await fetch(u);const data=await r.json();
    if(!r.ok)return res.status(r.status).json({ok:false,error:data.message||"Odds API error",remaining:r.headers.get("x-requests-remaining")});
    const events=(data||[]).map(e=>({id:e.id,sportKey:e.sport_key,sportTitle:e.sport_title,commenceTime:e.commence_time,home:e.home_team,away:e.away_team,bookmakers:(e.bookmakers||[]).map(b=>({name:b.title,updatedAt:b.last_update,outcomes:(b.markets||[]).filter(m=>m.key==="h2h").flatMap(m=>m.outcomes||[])}))}));
    return res.status(200).json({ok:true,source:"The Odds API",checkedAt:new Date().toISOString(),remaining:r.headers.get("x-requests-remaining"),events});
  }catch(e){return res.status(502).json({ok:false,error:String(e.message||e)});}
}