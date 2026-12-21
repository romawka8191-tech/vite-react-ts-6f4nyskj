import { get, put } from "@vercel/blob";
import { runOlympusJournal } from "../lib/olympus-journal.js";
const PATH="quantum-betting-analytics/olympus-track-record-cache.json";
const URL="https://app.olympus-bets.com/track_record.csv";
async function load(refresh=false){
 let cache=null;
 if(!refresh){
  try{const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});if(b)cache=JSON.parse(await new Response(b.stream).text());}catch(e){if(!/not found|does not exist|404/i.test(String(e?.message||e)))throw e;}
 }
 const fresh=cache?.csv&&Date.now()-Date.parse(cache.fetchedAt||"")<12*60*60*1000;
 let csv=fresh?cache.csv:"";
 if(!csv){
  const response=await fetch(URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
  if(!response.ok){if(cache?.csv)csv=cache.csv;else throw Error("Не удалось получить Olympus track_record.csv: HTTP "+response.status);}
  else{
   csv=await response.text();
   const required=["date","league","market","matchup","model_prob","result","units_won"];
   const header=csv.split(/\r?\n/,1)[0]||"";
   if(required.some(k=>!header.split(",").includes(k)))throw Error("Формат Olympus CSV не совпал с опубликованной схемой; импорт остановлен.");
   await put(PATH,JSON.stringify({fetchedAt:new Date().toISOString(),csv}),{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
  }
 }
 return runOlympusJournal(csv);
}
export default async function handler(req,res){
 res.setHeader("Cache-Control","no-store");
 if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
 try{const report=await load(req.query?.refresh==="1");return res.status(200).json({ok:true,report});}
 catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}
