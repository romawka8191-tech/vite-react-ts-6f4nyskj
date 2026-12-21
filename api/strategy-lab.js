import { get } from "@vercel/blob";
import { runStrategyLab } from "./quant.js";
const PATH="quantum-betting-analytics/agents-state.json";
async function read(){
  const b=await get(PATH,{access:"private",token:process.env.BLOB_READ_WRITE_TOKEN});
  if(!b)return {candidates:[],results:{}};
  return JSON.parse(await new Response(b.stream).text());
}
const number=(v,d,min,max)=>{const n=Number(v);return Number.isFinite(n)?Math.max(min,Math.min(max,n)):d};
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  try{
    const s=await read(),options={
      stake:number(req.query?.stake,1,.01,1000),
      commissionPct:number(req.query?.commission,2,0,20),
      slippageBps:number(req.query?.slippage,50,0,500),
      startingBank:number(req.query?.bank,100,1,1000000)
    };
    return res.status(200).json({ok:true,report:runStrategyLab(s.candidates||[],s.results||{},options)});
  }catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}