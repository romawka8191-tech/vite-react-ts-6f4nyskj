import { get, put } from "@vercel/blob";
import { runOlympusJournal } from "../lib/olympus-journal.js";
const PATH="quantum-betting-analytics/olympus-track-record.csv";
const URL="https://app.olympus-bets.com/track_record.csv";
async function load(refresh=false){
 let csv="";
 if(!refresh){
  try{const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});if(b)csv=await new Response(b.stream).text();}catch(e){if(!/not found|does not exist|404/i.test(String(e?.message||e)))throw e;}
 }
 if(!csv||refresh){
  const response=await fetch(URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0"}});
  if(!response.ok)throw Error("Не удалось получить Olympus track_record.csv: HTTP "+response.status);
  csv=await response.text();
  if(!csv.includes("model_prob")||!csv.includes("units_won"))throw Error("Формат Olympus CSV не совпал с опубликованной схемой; импорт остановлен.");
  await put(PATH,csv,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN,addRandomSuffix:false,allowOverwrite:true,contentType:"text/csv"});
 }
 return runOlympusJournal(csv);
}
export default async function handler(req,res){
 res.setHeader("Cache-Control","no-store");
 if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
 try{const report=await load(req.query?.refresh==="1");return res.status(200).json({ok:true,report});}
 catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}
