import { get, put } from "@vercel/blob";
const PATH="quantum-betting-analytics/journal.json";
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  const token=process.env.BLOB_READ_WRITE_TOKEN;
  if(!token)return res.status(503).json({ok:false,error:"Private journal storage is not configured"});
  if(req.method==="GET"){
    try{
      const blob=await get(PATH,{access:"private",token});
      if(!blob)return res.status(200).json({ok:true,exists:false});
      const raw=await new Response(blob.stream).text();
      return res.status(200).json({ok:true,exists:true,journal:JSON.parse(raw)});
    }catch(e){
      if(/not found|does not exist|404/i.test(String(e.message||e)))return res.status(200).json({ok:true,exists:false});
      return res.status(502).json({ok:false,error:"Private journal read failed"});
    }
  }
  if(req.method==="PUT"){
    const body=req.body;
    if(!body||!Array.isArray(body.history)||!Array.isArray(body.gaps))return res.status(400).json({ok:false,error:"Invalid journal format"});
    if(body.history.length>1000)return res.status(413).json({ok:false,error:"Journal is too large"});
    try{
      const saved=await put(PATH,JSON.stringify(body),{access:"private",token,addRandomSuffix:false,allowOverwrite:true,contentType:"application/json"});
      return res.status(200).json({ok:true,pathname:saved.pathname,savedAt:new Date().toISOString()});
    }catch(e){return res.status(502).json({ok:false,error:"Private journal write failed"});}
  }
  res.setHeader("Allow","GET, PUT");return res.status(405).json({ok:false,error:"Method not allowed"});
}