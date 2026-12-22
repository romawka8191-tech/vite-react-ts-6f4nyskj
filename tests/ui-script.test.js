import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Script } from "node:vm";

test("index.html browser script parses before any UI handlers are attached", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const match = html.match(/<script>([\s\S]*?)<\/script>/);
  assert.ok(match, "index.html must contain the application script");
  assert.doesNotThrow(() => new Script(match[1], { filename: "index.html" }));
});

test("Strategy Lab renders the pinned research registry and replication queue", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /runner\.researchRegistry/);
  assert.match(html, /research\.experimentQueue/);
  assert.match(html, /Новые исследования и очередь репликации/);
  assert.match(html, /Live2Sport/);
  assert.match(html, /docs\/examples only/);
});

test("engine agent tiles show native specialist execution evidence", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /agentSpecsLoaded/);
  assert.match(html, /bookmakerRowsParsed/);
  assert.match(html, /eligibleRows/);
});

test("engine result table distinguishes event bootstrap from league-day cluster CI", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /Event bootstrap 95%/);
  assert.match(html, /Cluster CI 95%/);
  assert.match(html, /m\.clusterBootstrap95/);
  assert.match(html, /именно он используется для решения о продвижении движка/);
});
