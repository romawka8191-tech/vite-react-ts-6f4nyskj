import { engineRegistry, excludedSources } from "../lib/engine-registry.js";
export default async function handler(req,res){
  res.setHeader("Cache-Control","no-store");
  if(req.method!=="GET")return res.status(405).json({ok:false,error:"Method not allowed"});
  const configured=Boolean(process.env.QBA_PYTHON_RUNNER_URL&&process.env.QBA_PYTHON_RUNNER_SECRET);
  return res.status(200).json({
    ok:true,
    contractVersion:"1.0",
    runner:{configured,status:configured?"endpoint_configured_not_health_checked":"not_connected",executionEnabled:false,note:"До проверки изолированного Python runner запуск внешних движков отключён."},
    engines:engineRegistry.map(x=>({...x,executionStatus:"not_executable_yet"})),
    excludedSources,
    policy:{paperOnly:true,realBetting:false,externalResultsSeparated:true,shield:"blocked_until_validation"}
  });
}
