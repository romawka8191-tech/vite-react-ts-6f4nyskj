const norm=s=>String(s||"").toLowerCase().replace(/ı/g,"i").replace(/ß/g,"ss").replace(/æ/g,"ae").replace(/œ/g,"oe").normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/&/g," and ").replace(/[^a-z0-9]+/g," ").trim().replace(/\s+/g," ").replace(/\b([a-z])\s+([a-z])\b/g,"$1$2");
const pickKeys=new Set(["1","X","2","1X","12","X2"]);
const probs=r=>({home:Number(r.fair_prob_home),draw:Number(r.fair_prob_draw),away:Number(r.fair_prob_away)});
const pickProbability=(p,pick)=>[...pick].reduce((s,k)=>s+(p[k==="1"?"home":k==="X"?"draw":"away"]||0),0);
function actualResult(result,home,away,swapped){
  if(!result?.completed||!Array.isArray(result.scores))return null;
  const hName=swapped?away:home,aName=swapped?home:away;
  const h=result.scores.find(x=>norm(x.name)===norm(result.home));
  const a=result.scores.find(x=>norm(x.name)===norm(result.away));
  if(!h||!a)return null;
  const hs=Number(h.score),as=Number(a.score);
  if(!Number.isFinite(hs)||!Number.isFinite(as))return null;
  const resultHome=hs===as?"X":hs>as?(norm(result.home)===norm(hName)?"1":"2"):(norm(result.away)===norm(hName)?"1":"2");
  return resultHome;
}
export function compareTipsAuditPredictions(csvRows,qbaCandidates=[],qbaResults={}){
  const external=(csvRows||[]).filter(r=>pickKeys.has(r.prediction_pick)&&["1","X","2"].includes(r.result)&&Number(r.prediction_odds_taken)>1&&Number.isFinite(Date.parse(r.kickoff_utc))&&r.home&&r.away);
  const groups=new Map();
  for(const c of qbaCandidates||[]){
    if(!c.home||!c.away||!Number.isFinite(Date.parse(c.commenceTime)))continue;
    const k=norm(c.home)+"|"+norm(c.away)+"|"+Math.round(Date.parse(c.commenceTime)/3600000);
    if(!groups.has(k))groups.set(k,[]);
    groups.get(k).push(c);
  }
  const comparisons=[],used=new Set();
  for(const rows of groups.values()){
    const first=rows[0],time=Date.parse(first.commenceTime);
    const matches=external.filter((r,i)=>{
      if(used.has(i))return false;
      const rt=Date.parse(r.kickoff_utc),direct=norm(r.home)===norm(first.home)&&norm(r.away)===norm(first.away),swapped=norm(r.home)===norm(first.away)&&norm(r.away)===norm(first.home);
      return (direct||swapped)&&Math.abs(rt-time)<=6*3600000;
    });
    if(!matches.length)continue;
    const row=matches.sort((a,b)=>Date.parse(a.kickoff_utc)-Date.parse(b.kickoff_utc))[0],idx=external.indexOf(row);
    if(idx>=0)used.add(idx);
    const swapped=norm(row.home)===norm(first.away)&&norm(row.away)===norm(first.home);
    const qbaByOutcome={home:null,draw:null,away:null};
    for(const c of rows){
      const name=norm(c.selection),outcome=name===norm(first.home)?"home":name===norm(first.away)?"away":["draw","tie","the draw"].includes(name)?"draw":null;
      const p=Number(c.quoteHistory?.[0]?.consensusProbability??c.consensusProbability);
      if(outcome&&Number.isFinite(p))qbaByOutcome[outcome]=p;
    }
    const extP=probs(row);
    const extPick=row.prediction_pick;
    const extPickP=pickProbability(extP,extPick);
    const mapExtKey=k=>swapped?(k==="home"?"away":k==="away"?"home":k):k;
    const qbaP={home:qbaByOutcome.home,draw:qbaByOutcome.draw,away:qbaByOutcome.away};
    const extInQba={home:extP[mapExtKey("home")],draw:extP.draw,away:extP[mapExtKey("away")]};
    const qbaTop=Object.entries(qbaP).filter(([,p])=>Number.isFinite(p)).sort((a,b)=>b[1]-a[1])[0];
    const extTop=Object.entries(extInQba).filter(([,p])=>Number.isFinite(p)).sort((a,b)=>b[1]-a[1])[0];
    const qbaActual=actualResult(qbaResults[first.eventId],first.home,first.away,false);
    const extActual=row.result;
    const extActualInQba=swapped?(extActual==="1"?"2":extActual==="2"?"1":"X"):extActual;
    const qbaTopPick=qbaTop?.[0]==="home"?"1":qbaTop?.[0]==="draw"?"X":"2";
    const extTopPick=extTop?.[0]==="home"?"1":extTop?.[0]==="draw"?"X":"2";
    comparisons.push({
      event:first.event||first.home+" — "+first.away,home:first.home,away:first.away,
      kickoff:first.commenceTime,externalKickoff:row.kickoff_utc,
      externalPick:extPick,externalPickProbability:extPickP,
      qbaTopPick:qbaTopPick||null,qbaTopProbability:qbaTop?.[1]??null,
      sameTopPick:qbaTopPick===extTopPick,
      qbaProbabilityForExternalPick:extPick.split("").reduce((s,k)=>{const qk=swapped?(k==="1"?"2":k==="2"?"1":k):k;return s+(qbaP[qk==="1"?"home":qk==="X"?"draw":"away"]||0)},0),
      qbaResult:qbaActual,externalResult:extActual,
      externalPickCorrect:extPick.split("").includes(extActual),
      externalCorrect:extPick.split("").includes(extActual),
      resultAgreement:qbaActual? qbaActual===extActualInQba:null,
      orientation:swapped?"swapped":"same",
      source:"TipsAudit public track record"
    });
  }
  const settled=comparisons.filter(x=>x.qbaResult&&x.externalResult);
  const externalCorrect=comparisons.filter(x=>x.externalCorrect);
  const qbaCorrect=comparisons.filter(x=>x.qbaResult&&x.qbaTopPick===x.qbaResult);
  const agreements=comparisons.filter(x=>x.sameTopPick);
  return {
    source:"TipsAudit public track record",
    matchedFixtures:comparisons.length,
    unmatchedQbaFixtures:groups.size-comparisons.length,
    settledMatchedFixtures:settled.length,
    sameTopPickCount:agreements.length,
    sameTopPickRate:comparisons.length?agreements.length/comparisons.length:null,
    externalPickCorrectCount:externalCorrect.length,
    externalPickHitRate:comparisons.length?externalCorrect.length/comparisons.length:null,
    qbaTopPickCorrectCount:qbaCorrect.length,
    qbaTopPickHitRate:settled.length?qbaCorrect.length/settled.length:null,
    comparisons
  };
}
