import test from "node:test";
import assert from "node:assert/strict";
import { parseCSV, buildHistoricalSample } from "../api/historical-sample.js";

const eventId="fifa_-_world_cup_france_spain_2026-07-14_b3";
function fixtureCSV(){
  const rows=["id,sportsbook,event_id,sport,league,home_team,away_team,market_type,selection,selection_type,odds_decimal,event_start_time,is_live,timestamp"];
  const books={book_a:[2.2,3.3,3.4],book_b:[2.3,3.2,3.5],book_c:[2.25,3.25,3.3]};
  for(const [book,odds] of Object.entries(books)){
    for(const [i,[selection,type]] of [["France","home"],["Draw","draw"],["Spain","away"]].entries()){
      rows.push([i,book,eventId,"soccer","fifa_world_cup","France","Spain","moneyline",selection,type,odds[i],"2026-07-14T19:00:00Z","False","2026-07-13T01:45:00Z"].join(","));
    }
  }
  return rows.join("\n");
}

test("CSV parser preserves commas inside quoted fields",()=>{
  const rows=parseCSV('name,selection\nBook,"France, Spain"');
  assert.equal(rows[0].selection,"France, Spain");
});

test("licensed historical adapter requires complete 3-way markets and matches verified results",()=>{
  const data=buildHistoricalSample(fixtureCSV());
  assert.equal(data.license,"CC BY 4.0");
  assert.equal(data.sourceRows,9);
  assert.equal(data.events.length,1);
  assert.equal(data.events[0].completeBookmakers,3);
  assert.equal(data.candidates.length,3);
  assert.equal(data.results[eventId].homeScore,0);
  assert.equal(data.results[eventId].awayScore,2);
  assert.ok(Math.abs(data.candidates.reduce((s,x)=>s+x.consensusProbability,0)-1)<1e-9);
  assert.ok(data.candidates.every(x=>x.completeMarket&&x.quoteHistory[0].completeMarket));
});

test("historical adapter rejects incomplete bookmaker coverage",()=>{
  const csv=[
    "id,sportsbook,event_id,sport,league,home_team,away_team,market_type,selection,selection_type,odds_decimal,event_start_time,is_live,timestamp",
    "1,book_a,"+eventId+",soccer,fifa,France,Spain,moneyline,France,home,2.2,2026-07-14T19:00:00Z,False,2026-07-13T01:45:00Z",
    "2,book_a,"+eventId+",soccer,fifa,France,Spain,moneyline,Spain,away,3.4,2026-07-14T19:00:00Z,False,2026-07-13T01:45:00Z"
  ].join("\n");
  const data=buildHistoricalSample(csv);
  assert.equal(data.candidates.length,0);
  assert.equal(data.events.length,0);
});
