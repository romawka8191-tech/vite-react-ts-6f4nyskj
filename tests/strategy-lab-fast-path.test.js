import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Script } from "node:vm";

const api = readFileSync(new URL("../api/strategy-lab.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const workflow = readFileSync(new URL("../.github/workflows/historical-reconciliation.yml", import.meta.url), "utf8");
const oidc = readFileSync(new URL("../lib/github-actions-oidc.js", import.meta.url), "utf8");
const { default: strategyLabHandler } = await import("../api/strategy-lab.js");

test("Runner-only API branch remains isolated from every historical import", () => {
  const fast = api.indexOf('if(req.query?.runnerOnly==="1")');
  const job = api.indexOf('if(req.query?.historicalJob==="1")');
  assert.ok(fast >= 0 && job > fast);
  const block = api.slice(fast, job);
  assert.match(block, /loadPythonRunner\(\)/);
  assert.doesNotMatch(block, /loadHistorical\(\)|loadTipsAudit\(|loadOlympusJournal\(|loadFootInsights\(/);
});

test("Historical work is split into five persisted, ordered stages", () => {
  assert.match(api, /HIST_STAGES=\["historical","tipsAudit","olympus","footInsights","final"\]/);
  assert.match(api, /job\.stageIndex\+=1/);
  assert.match(api, /await saveHistoricalJob\(job\)/);
  assert.match(api, /job\.status="failed"/);
  assert.match(api, /job\.status==="completed"/);
  assert.match(api, /HIST_REPORT_PATH/);
});

test("Historical write operations require the dedicated GitHub OIDC audience", () => {
  assert.match(api, /audience:"qba-historical-reconciliation"/);
  assert.match(oidc, /historical-reconciliation\.yml@\$\{EXPECTED_REF\}/);
  assert.match(oidc, /audience = GITHUB_OIDC_AUDIENCE/);
  assert.match(oidc, /tokenAudience === audience/);
});

test("GitHub Actions runs historical reconciliation separately with bounded HTTP calls", () => {
  assert.match(workflow, /workflow_dispatch/);
  assert.match(workflow, /schedule:/);
  assert.match(workflow, /concurrency:/);
  assert.match(workflow, /--max-time 12/);
  assert.match(workflow, /stage=historical/);
  assert.match(workflow, /stage=tipsAudit/);
  assert.match(workflow, /stage=olympus/);
  assert.match(workflow, /stage=footInsights/);
  assert.match(workflow, /stage=final/);
  assert.match(workflow, /realMoneyExecution/);
});

test("Strategy Lab reads only job status and a published report; it never invokes heavy computation", () => {
  assert.match(html, /historicalJob=1&action=status/);
  assert.match(html, /historicalJob=1&action=report/);
  assert.doesNotMatch(html, /fetch\("\/api\/strategy-lab\?"\+params\.toString\(\)/);
  assert.match(html, /actions\/workflows\/historical-reconciliation\.yml/);
});

test("index.html browser script parses after the separated-job UI change", () => {
  const match = html.match(/<script>([\s\S]*?)<\/script>/);
  assert.ok(match);
  assert.doesNotThrow(() => new Script(match[1], { filename: "index.html" }));
});

test("Strategy Lab still loads the independent Runner report on application startup", () => {
  assert.match(html, /render\(\);loadCloud\(\);runStrategyLabUI\(\);/);
  assert.match(html, /fetch\("\/api\/strategy-lab\?runnerOnly=1"/);
});

test("Unauthenticated clients cannot start or advance historical reconciliation", async () => {
  const response = {
    code: 200,
    payload: null,
    setHeader() {},
    status(code) { this.code = code; return this; },
    json(payload) { this.payload = payload; return this; },
  };
  await strategyLabHandler({
    method: "GET",
    query: { historicalJob: "1", action: "start", jobId: "123456789" },
    headers: {},
  }, response);
  assert.equal(response.code, 401);
  assert.equal(response.payload?.ok, false);
});
