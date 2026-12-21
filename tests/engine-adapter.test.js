import test from "node:test";
import assert from "node:assert/strict";
import { buildEngineAdapterRequest, validateEngineRequest, validateEngineResponse, adapterManifest } from "../lib/engine-adapter.js";

const candidates = [
  {eventId:"e1",sportKey:"soccer_epl",league:"EPL",home:"A",away:"B",commenceTime:"2026-01-02T18:00:00Z",market:"h2h",selection:"A",firstOdds:2.1,consensusProbability:.48,completeMarket:true,bookmaker:"Book",quoteHistory:[{odds:2.1,consensusProbability:.48,completeMarket:true,checkedAt:"2026-01-02T17:00:00Z"}]},
  {eventId:"e1",sportKey:"soccer_epl",league:"EPL",home:"A",away:"B",commenceTime:"2026-01-02T18:00:00Z",market:"h2h",selection:"Draw",firstOdds:3.2,consensusProbability:.3,completeMarket:true,bookmaker:"Book",quoteHistory:[{odds:3.2,consensusProbability:.3,completeMarket:true,checkedAt:"2026-01-02T17:00:00Z"}]},
  {eventId:"e2",sportKey:"soccer_epl",league:"EPL",home:"C",away:"D",commenceTime:"2026-01-03T18:00:00Z",selection:"C",firstOdds:1.9,consensusProbability:.55,completeMarket:false}
];
const results={e1:{completed:true,source:"official-feed",scores:[{name:"A",score:2},{name:"B",score:1}]}};

test("adapter builds one immutable event snapshot with multiple selections",()=>{
  const {request,summary}=buildEngineAdapterRequest({runId:"run-1",engineId:"quantbet",candidates,results});
  assert.equal(summary.eventCount,1);
  assert.equal(summary.selectionCount,2);
  assert.equal(summary.settledEventCount,1);
  assert.equal(request.dataset.events[0].selections.length,2);
  assert.match(request.dataset.snapshotId,/^sha256:[a-f0-9]{64}$/);
  assert.equal(validateEngineRequest(request).valid,true);
});

test("adapter snapshot is deterministic and changes when quote input changes",()=>{
  const a=buildEngineAdapterRequest({candidates,results}).request.dataset.snapshotId;
  const b=buildEngineAdapterRequest({candidates,results}).request.dataset.snapshotId;
  const changed=buildEngineAdapterRequest({candidates:[{...candidates[0],firstOdds:2.2}],results}).request.dataset.snapshotId;
  assert.equal(a,b);
  assert.notEqual(a,changed);
});

test("adapter rejects quotes timestamped after kickoff and live-money mode",()=>{
  const {request}=buildEngineAdapterRequest({candidates:[{...candidates[0],quoteHistory:[{odds:2.1,consensusProbability:.48,completeMarket:true,checkedAt:"2026-01-02T19:00:00Z"}]}]});
  assert.equal(validateEngineRequest(request).valid,false);
  const unsafe={...request,evaluation:{...request.evaluation,paperOnly:false}};
  assert.ok(validateEngineRequest(unsafe).errors.includes("paper_only_required"));
});

test("adapter validates engine response identity, dataset and provenance",()=>{
  const {request}=buildEngineAdapterRequest({runId:"run-2",engineId:"quantbet",candidates,results});
  const response={contractVersion:"1.0.0",runId:"run-2",engineId:"quantbet",datasetSnapshotId:request.dataset.snapshotId,status:"completed",metrics:{trainN:1,testN:1,wins:1,losses:0,hitRate:1,profitUnits:1,roi:1,maxDrawdownUnits:0,brier:0,logLoss:0,clvMean:null,confidenceInterval95:null},warnings:[],provenance:{sourceCommit:"abc123",license:"MIT",startedAt:"2026-01-04T00:00:00Z",finishedAt:"2026-01-04T00:00:01Z"}};
  assert.equal(validateEngineResponse(response,request).valid,true);
  assert.ok(validateEngineResponse({...response,datasetSnapshotId:"sha256:wrong"},request).errors.includes("dataset_snapshot_mismatch"));
  assert.ok(validateEngineResponse({...response,provenance:{...response.provenance,sourceCommit:""}},request).errors.includes("missing_source_commit"));
});

test("manifest lists engines as contract-ready but not executable",()=>{
  const manifest=adapterManifest([{id:"quantbet",repository:"aykan2004/quantbet",runtime:"Python",status:"awaiting_runner"}]);
  assert.equal(manifest.executionEnabled,false);
  assert.equal(manifest.engines[0].adapterStatus,"contract_ready_runner_not_connected");
  assert.equal(manifest.safety.realMoneyExecution,false);
});
