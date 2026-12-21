import test from "node:test";
import assert from "node:assert/strict";
import { engineRegistry, excludedSources } from "../lib/engine-registry.js";

test("external engine registry contains only explicitly licensed vendoring candidates",()=>{
  assert.equal(engineRegistry.length,8);
  assert.ok(engineRegistry.every(x=>x.repository&&x.license&&x.status));
  assert.ok(engineRegistry.filter(x=>x.license==="MIT").length>=7);
  assert.ok(engineRegistry.every(x=>x.status!=="ready"));
});

test("unlicensed repositories remain excluded",()=>{
  assert.deepEqual(excludedSources.map(x=>x.repository).sort(),[
    "kshreyan/nfl-predict",
    "thewongdirection/soccer-betting-strategy"
  ]);
});

test("restricted scraping and separate data rights are explicit",()=>{
  const harvester=engineRegistry.find(x=>x.id==="odds_harvester");
  const data=engineRegistry.find(x=>x.id==="multi_sport_odds");
  assert.match(harvester.restrictions.join(" "),/disabled/i);
  assert.match(data.restrictions.join(" "),/separate/i);
});
