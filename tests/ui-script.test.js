import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Script } from "node:vm";

test("index.html browser script parses before any UI handlers are attached", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const match = html.match(/<script>([\\s\\S]*?)<\\/script>/);
  assert.ok(match, "index.html must contain the application script");
  assert.doesNotThrow(() => new Script(match[1], { filename: "index.html" }));
});
