import { readQbaCacheJson, writeQbaCache } from "../lib/qba-primary-storage.js";
const PATH="quantum-betting-analytics/journal.json";
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method==="GET"){
    try{
      const journal=await readQbaCacheJson(PATH);
      if(!journal)return res.status(200).json({ok:true,exists:false});
      return res.status(200).json({ok:true,exists:true,journal});
    }catch(e){
      return res.status(502).json({ok:false,error:"Private journal read failed"});
    }
  }
  if(req.method==="PUT"){
    const body=req.body;
    if(!body||!Array.isArray(body.history)||!Array.isArray(body.gaps))return res.status(400).json({ok:false,error:"Invalid journal format"});
    if(body.history.length>1000)return res.status(413).json({ok:false,error:"Journal is too large"});
    try{
      await writeQbaCache(PATH,body);
      return res.status(200).json({ok:true,pathname:PATH,savedAt:new Date().toISOString(),storageBackend:"supabase-postgres"});
    }catch(e){return res.status(502).json({ok:false,error:"Private journal write failed"});}
  }
  res.setHeader("Allow","GET, PUT");return res.status(405).json({ok:false,error:"Method not allowed"});
}