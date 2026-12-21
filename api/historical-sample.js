// Licensed historical pilot data adapter.
// Source: SharpAPI Sports Betting Odds Sample Dataset, CC BY 4.0.
// Attribution: Odds data from SharpAPI (sharpapi.io), Sports Betting Odds Sample Dataset, 2026.
const EVENTS={
  "fifa_-_world_cup_france_spain_2026-07-14_b3":{
    home:"France",away:"Spain",homeScore:0,awayScore:2,
    resultSource:"FIFA official match report",
    resultSourceUrl:"https://www.fifa.com/en/tournaments/mens/worldcup/canadamexicousa2026/articles/france-spain-match-report-highlights"
  },
  "fifa_-_world_cup_argentina_england_2026-07-15_b3":{
    home:"England",away:"Argentina",homeScore:1,awayScore:2,
    resultSource:"DFB official match centre / FIFA tournament results",
    resultSourceUrl:"https://datencenter.dfb.de/en/data-center/fifa-world-cup/2026-in-usa%2Fmexico%2Fcanada/semi-final/2415678"
  }
};
const median=values=>{
  const a=values.filter(Number.isFinite).sort((x,y)=>x-y);
  if(!a.length)return null;
  const m=Math.floor(a.length/2);
  return a.length%2?a[m]:(a[m-1]+a[m])/2;
};
export function parseCSV(text){
  const input=String(text||"").replace(/^\uFEFF/,"");
  const rows=[];let row=[],value="",quoted=false;
  for(let i=0;i<input.length;i++){
    const c=input[i];
    if(c==='"'&&quoted&&input[i+1]==='"'){value+='"';i++;}
    else if(c==='"')quoted=!quoted;
    else if(c===","&&!quoted){row.push(value);value="";}
    else if((c==="\n"||c==="\r")&&!quoted){
      if(c==="\r"&&input[i+1]==="\n")i++;
      row.push(value);value="";
      if(row.some(x=>x!==""))rows.push(row);
      row=[];
    }else value+=c;
  }
  if(value!==""||row.length){row.push(value);if(row.some(x=>x!==""))rows.push(row);}
  if(!rows.length)return [];
  const headers=rows.shift().map(x=>x.trim());
  return rows.map(values=>Object.fromEntries(headers.map((h,i)=>[h,values[i]??""])));
}
const outcomeKey=row=>{
  const type=String(row.selection_type||"").trim().toLowerCase();
  if(["home","away","draw"].includes(type))return type;
  const name=String(row.selection||"").trim().toLowerCase();
  if(["draw","tie","reg time: tie","x"].includes(name))return "draw";
  if(name===String(row.home_team||"").trim().toLowerCase())return "home";
  if(name===String(row.away_team||"").trim().toLowerCase())return "away";
  return null;
};
export function buildHistoricalSample(csvText){
  const rows=parseCSV(csvText);
  const selected=rows.filter(r=>EVENTS[r.event_id]&&r.market_type==="moneyline"&&String(r.is_live).toLowerCase()!=="true"&&!["kalshi","polymarket"].includes(String(r.sportsbook).toLowerCase()));
  const groups=new Map();
  for(const row of selected){
    const key=row.event_id+"|"+String(row.sportsbook).toLowerCase();
    if(!groups.has(key))groups.set(key,{eventId:row.event_id,bookmaker:row.sportsbook,odds:{},rows:[]});
    const group=groups.get(key),outcome=outcomeKey(row),odds=Number(row.odds_decimal);
    if(outcome&&odds>1&&Number.isFinite(odds))group.odds[outcome]=odds;
    group.rows.push(row);
  }
  const byEvent=new Map();
  for(const book of groups.values()){
    if(!["home","draw","away"].every(k=>book.odds[k]>1))continue;
    if(!byEvent.has(book.eventId))byEvent.set(book.eventId,[]);
    const raw=["home","draw","away"].map(k=>1/book.odds[k]),sum=raw.reduce((a,b)=>a+b,0);
    byEvent.get(book.eventId).push({...book,probabilities:raw.map(x=>x/sum)});
  }
  const candidates=[],results={},eventStats=[];
  for(const [eventId,books] of byEvent){
    if(books.length<3)continue;
    const meta=EVENTS[eventId],eventRows=selected.filter(r=>r.event_id===eventId);
    const starts=new Map(),times=[];
    for(const r of eventRows){
      const t=Date.parse(r.event_start_time||"");
      if(Number.isFinite(t)){starts.set(t,(starts.get(t)||0)+1);times.push(t);}
    }
    const start=[...starts.entries()].sort((a,b)=>b[1]-a[1])[0]?.[0];
    const stamps=eventRows.map(r=>Date.parse(r.timestamp||"")).filter(Number.isFinite);
    const checkedAt=stamps.length?new Date(median(stamps)).toISOString():null;
    if(!Number.isFinite(start)||!checkedAt)continue;
    const selections=[meta.home,"Draw",meta.away],keys=["home","draw","away"];
    const medianProbabilities=keys.map((_,i)=>median(books.map(b=>b.probabilities[i]))),probabilitySum=medianProbabilities.reduce((a,b)=>a+b,0);\n    const consensus=probabilitySum>0?medianProbabilities.map(p=>p/probabilitySum):medianProbabilities;
    const best=keys.map(k=>books.reduce((acc,b)=>b.odds[k]>acc.odds?{odds:b.odds[k],bookmaker:b.bookmaker}:acc,{odds:0,bookmaker:null}));
    const event=eventId.replace(/_/g," ");
    for(let i=0;i<3;i++){
      const edge=consensus[i]*best[i].odds-1;
      const snapshot={odds:best[i].odds,consensusProbability:consensus[i],edgeVsConsensus:edge,completeMarket:true,checkedAt,source:"SharpAPI CC BY 4.0 sample"};
      candidates.push({
        eventId,sportKey:"soccer_fifa_world_cup",sportTitle:"FIFA World Cup 2026",event:meta.home+" — "+meta.away,
        home:meta.home,away:meta.away,commenceTime:new Date(start).toISOString(),market:"h2h",selection:selections[i],
        bestOdds:best[i].odds,firstOdds:best[i].odds,bookmaker:best[i].bookmaker,firstBookmaker:best[i].bookmaker,
        consensusProbability:consensus[i],edgeVsConsensus:edge,completeMarket:true,booksCompared:books.length,
        checkedAt,firstCheckedAt:checkedAt,source:"SharpAPI Sports Betting Odds Sample Dataset (CC BY 4.0)",
        sourceUrl:"https://github.com/Sharp-API/SharpAPI-Sample-Data",
        quoteHistory:[snapshot]
      });
    }
    results[eventId]={
      eventId,sportKey:"soccer_fifa_world_cup",home:meta.home,away:meta.away,commenceTime:new Date(start).toISOString(),
      completed:true,scores:[{name:meta.home,score:meta.homeScore},{name:meta.away,score:meta.awayScore}],
      homeScore:meta.homeScore,awayScore:meta.awayScore,source:meta.resultSource,sourceUrl:meta.resultSourceUrl
    };
    eventStats.push({eventId,event:meta.home+" — "+meta.away,completeBookmakers:books.length,quoteRows:eventRows.length,checkedAt,commenceTime:new Date(start).toISOString()});
  }
  return {
    version:1,source:"SharpAPI Sports Betting Odds Sample Dataset (2026 FIFA World Cup)",sourceUrl:"https://github.com/Sharp-API/SharpAPI-Sample-Data",
    license:"CC BY 4.0",attribution:"Odds data from SharpAPI (sharpapi.io), Sports Betting Odds Sample Dataset, 2026.",
    importedAt:new Date().toISOString(),sourceRows:rows.length,eligibleRows:selected.length,events:eventStats,candidates,results
  };
}
