import { evaluateSixLegCoupon } from "./quant.js";
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="POST"){res.setHeader("Allow","POST");return res.status(405).json({ok:false,error:"Method not allowed"});}
  const origin=req.headers.origin;
  if(origin!=="https://quantum-betting-analytics.vercel.app"&&!/^https?:\/\/localhost(?::\d+)?$/.test(origin||""))return res.status(403).json({ok:false,error:"App origin required"});
  try{
    const body=typeof req.body==="string"?JSON.parse(req.body||"{}"):(req.body||{});
    const result=evaluateSixLegCoupon(body.legs);
    return res.status(200).json({ok:true,mode:"paper_only",shield:result.eligible?"experimental_paper_only":"blocked",...result});
  }catch(e){return res.status(400).json({ok:false,error:String(e?.message||e)});}
}