export default async function handler(req,res){
  res.setHeader("Cache-Control","s-maxage=300, stale-while-revalidate=600");
  const key=process.env.ODDS_API_KEY;
  if(!key)return res.status(503).json({ok:false,error:"ODDS_API_KEY is not configured"});
  try{
    const r=await fetch("https://api.the-odds-api.com/v4/sports/?apiKey="+encodeURIComponent(key));
    const data=await r.json();
    if(!r.ok)return res.status(r.status).json({ok:false,error:data.message||"Odds API error"});
    return res.status(200).json({ok:true,source:"The Odds API",checkedAt:new Date().toISOString(),remaining:r.headers.get("x-requests-remaining"),sports:data.filter(x=>x.active).map(x=>({key:x.key,title:x.title,group:x.group,hasOutrights:x.has_outrights}))});
  }catch(e){return res.status(502).json({ok:false,error:String(e.message||e)});}
}