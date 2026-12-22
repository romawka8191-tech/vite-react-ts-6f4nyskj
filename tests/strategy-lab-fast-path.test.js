import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const root = new URL("../", import.meta.url);
const api = readFileSync(new URL("../api/strategy-lab.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");

test("Runner-only API branch returns before legacy historical data loads", () => {
  const fast = api.indexOf('if(req.query?.runnerOnly==="1")');
  const heavy = api.indexOf('const [s,historical,tipsAudit,olympusJournal,footInsights,pythonRunner');
  assert.ok(fast >= 0, "runnerOnly branch must exist");
  assert.ok(heavy > fast, "runnerOnly branch must execute before legacy Promise.all");
  const block = api.slice(fast, heavy);
  assert.match(block, /loadPythonRunner\(\)/);
  assert.match(block, /report:\{pythonRunner\}/);
  assert.doesNotMatch(block, /loadHistorical\(\)|loadTipsAudit\(|loadOlympusJournal\(|loadFootInsights\(/);
});


test("Runner loader bypasses stale raw GitHub CDN cache on every refresh", () => {
  assert.match(api, /PYTHON_RUNNER_URL\s*\+\s*["']\?qba_refresh=["']\s*\+\s*Date\.now\(\)/);
  assert.match(api, /cache:\s*["']no-store["']/);
  assert.match(api, /["']Cache-Control["']:\s*["']no-cache, no-store, max-age=0["']/);
  assert.match(api, /["']Pragma["']:\s*["']no-cache["']/);
});
\ntest("Strategy Lab displays Python Runner output before requesting the slow legacy report", () => {
  const fastFetch = html.indexOf('fetch("/api/strategy-lab?runnerOnly=1"');
  const fullFetch = html.indexOf('fetch("/api/strategy-lab?"+params.toString()');
  assert.ok(fastFetch >= 0, "fast Runner fetch must be present");
  assert.ok(fullFetch > fastFetch, "legacy report must be requested after the Runner-only fetch");
  assert.ok(html.includes("renderPythonRunner(root,fastJson.report.pythonRunner)"));
});

test("A legacy API timeout must leave the already rendered eight-engine report visible", () => {
  assert.match(html, /if\(runnerReportLoaded\)status\.textContent=/);
  assert.match(html, /Отчёт восьми движков и исследований загружен/);
  assert.match(html, /Обновить отчёт 8 движков/);
});
