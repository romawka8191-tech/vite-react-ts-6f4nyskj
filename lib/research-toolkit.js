// Research utilities adapted from open-source sports-betting research patterns.
// QBA keeps provider ingestion, settlement validation and execution gates in its own code.
export function calibrationSummary(rows,bins=10){
  const valid=(rows||[]).filter(x=>Number.isFinite(x.probability)&&x.probability>0&&x.probability<1&&typeof x.won==="boolean");
  if(!valid.length)return {n:0,ece:null,mce:null,bins:[]};
  const groups=Array.from({length:Math.max(2,Math.min(20,bins))},()=>[]);
  for(const row of valid){const i=Math.min(groups.length-1,Math.floor(row.probability*groups.length));groups[i].push(row)}
  let ece=0,mce=0;
  const detail=groups.map((g,i)=>{
    if(!g.length)return {from:i/groups.length,to:(i+1)/groups.length,n:0,meanProbability:null,observedRate:null,gap:null};
    const p=g.reduce((s,x)=>s+x.probability,0)/g.length,rate=g.filter(x=>x.won).length/g.length,gap=Math.abs(p-rate);
    ece+=g.length/valid.length*gap;mce=Math.max(mce,gap);
    return {from:i/groups.length,to:(i+1)/groups.length,n:g.length,meanProbability:p,observedRate:rate,gap};
  });
  return {n:valid.length,ece,mce,bins:detail,method:"fixed-width reliability bins; market-derived probabilities remain market-derived"};
}
export function sequentialRiskMetrics(rows,{stake=1,commissionPct=2,slippageBps=50,startingBank=100,maxStakePct=1,maxDailyLossPct=5}={}){
  const commission=Math.max(0,Math.min(20,Number(commissionPct)||0))/100;
  const slippage=Math.max(0,Math.min(500,Number(slippageBps)||0))/10000;
  const cap=Math.max(0.01,Math.min(100,Number(maxStakePct)||1))/100;
  const dailyStop=Math.max(0.1,Math.min(100,Number(maxDailyLossPct)||5))/100;
  let bank=Number(startingBank)||100,peak=bank,maxDD=0,stopped=0,lossStreak=0,maxLossStreak=0;
  const dailyPnL=new Map(),curve=[];
  const sorted=[...(rows||[])].sort((a,b)=>Date.parse(a.commenceTime)-Date.parse(b.commenceTime));
  let profit=0,totalStake=0,wins=0;
  for(const row of sorted){
    const day=String(row.commenceTime||"").slice(0,10),dayLossLimit=bank*dailyStop;
    const requested=Math.max(0,Number(stake)||0),actual=Math.min(requested,Math.max(0,bank*cap));
    if(actual<=0||((dailyPnL.get(day)||0)<=-dayLossLimit)){stopped++;continue}
    const odds=Number(row.odds)*(1-slippage);
    if(!(odds>1))continue;
    const pnl=row.won?actual*(odds-1)*(1-commission):-actual;
    bank+=pnl;profit+=pnl;totalStake+=actual;dailyPnL.set(day,(dailyPnL.get(day)||0)+pnl);
    if(row.won){wins++;lossStreak=0}else{lossStreak++;maxLossStreak=Math.max(maxLossStreak,lossStreak)}
    peak=Math.max(peak,bank);maxDD=Math.max(maxDD,peak-bank);
    curve.push({eventId:row.eventId,bank,pnl,stake:actual});
  }
  const returns=curve.map(x=>x.pnl/(x.stake||1)),mean=returns.length?returns.reduce((a,b)=>a+b,0)/returns.length:0;
  const variance=returns.length>1?returns.reduce((s,x)=>s+(x-mean)**2,0)/(returns.length-1):0;
  const downside=returns.filter(x=>x<0),downsideDev=downside.length?Math.sqrt(downside.reduce((s,x)=>s+x*x,0)/downside.length):0;
  return {n:curve.length,skippedByRiskControls:stopped,wins,losses:curve.length-wins,profitUnits:profit,roi:totalStake?profit/totalStake:null,endingBank:bank,maxDrawdownUnits:maxDD,maxDrawdownPct:startingBank?maxDD/startingBank:null,maxLosingStreak:maxLossStreak,sharpeLike:variance>0?mean/Math.sqrt(variance):null,sortinoLike:downsideDev>0?mean/downsideDev:null,totalStake,curve,controls:{maxStakePct,maxDailyLossPct},note:"Sequential fixed-stake simulation with stake cap and daily-loss pause; ratios are descriptive, not annualized investment Sharpe/Sortino."};
}
export function oddsStressTest(rows,{stake=1,commissionPct=2,slippageBps=50}={}){
  const commission=Math.max(0,Math.min(20,Number(commissionPct)||0))/100,baseSlip=Math.max(0,Math.min(500,Number(slippageBps)||0))/10000;
  return [0,1,2,3].map(extraPct=>{
    let pnl=0,staked=0;
    for(const x of rows||[]){
      const effective=Number(x.odds)*(1-baseSlip)*(1-extraPct/100);
      if(!(effective>1))continue;
      pnl+=x.won?stake*(effective-1)*(1-commission):-stake;staked+=stake;
    }
    return {worseOddsPct:extraPct,n:rows?.length||0,profitUnits:pnl,roi:staked?pnl/staked:null};
  });
}
export function closingValueSummary(rows){
  const vals=(rows||[]).map(x=>Number(x.closingOdds)>1&&Number(x.odds)>1?Number(x.odds)/Number(x.closingOdds)-1:null).filter(Number.isFinite);
  return {n:vals.length,mean:vals.length?vals.reduce((a,b)=>a+b,0)/vals.length:null,positiveRate:vals.length?vals.filter(x=>x>0).length/vals.length:null,available:vals.length>0,warning:vals.length?"Computed only from explicitly supplied, timestamp-verified closing prices.":"No verified closing-price observations; CLV is not estimated."};
}
