const REPORT_URL="https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/runner-results/latest.json";
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  try{
    const response=await fetch(REPORT_URL,{headers:{"User-Agent":"Quantum-Betting-Analytics/1.0","Cache-Control":"no-cache"}});
    if(!response.ok)return res.status(503).json({ok:false,error:"Python Runner report is not published yet.",status:"waiting_for_runner"});
    const report=await response.json();
    if(report.schemaVersion!=="1.0"||report.mode!=="paper_research_only"||report.executionEnabled!==false||report.realMoneyExecution!==false)
      return res.status(502).json({ok:false,error:"Runner report failed paper-only contract validation."});
    return res.status(200).json({ok:true,runAt:report.runAt,engineAgentTeam:report.engineAgentTeam||null,
      quantumMasterModel:report.quantumMasterModel||null,
      sources:(report.sources||[]).map(x=>({id:x.id,name:x.name,status:x.status,testStatus:x.testStatus,integrationStatus:x.integrationStatus,commit:x.commit})),
      paperOnly:true,realMoneyExecution:false});
  }catch(e){return res.status(503).json({ok:false,error:String(e?.message||e)});}
}
