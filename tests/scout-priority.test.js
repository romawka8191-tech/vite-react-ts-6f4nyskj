import test from "node:test";
import assert from "node:assert/strict";
import { chooseScoutSport } from "../lib/scout-priority.js";

const priority = [
  "soccer_epl",
  "soccer_uefa_champs_league",
  "soccer_uefa_europa_league",
  "soccer_brazil_campeonato",
  "soccer_turkey_super_league",
].map((key) => ({ key }));

const general = [
  { key: "basketball_nba" },
  { key: "cricket_big_bash" },
  { key: "icehockey_nhl" },
];

test("three supported football scans are followed by one rotating general sport", () => {
  const sports = [...priority, ...general];
  let state = {};
  const picked = [];
  for (let i = 0; i < 8; i++) {
    const choice = chooseScoutSport(sports, state);
    picked.push(choice.sport.key);
    state = choice.state;
  }
  assert.deepEqual(picked.slice(0, 4), [
    "soccer_epl",
    "soccer_uefa_champs_league",
    "soccer_uefa_europa_league",
    "basketball_nba",
  ]);
  assert.deepEqual(picked.slice(4, 8), [
    "soccer_brazil_campeonato",
    "soccer_turkey_super_league",
    "soccer_epl",
    "cricket_big_bash",
  ]);
});

test("all other sports remain in a deterministic round-robin rotation", () => {
  const sports = [...priority, ...general];
  let state = { priorityBurst: 3, cursor: 0, priorityCursor: 0 };
  const picked = [];
  for (let i = 0; i < 9; i++) {
    const choice = chooseScoutSport(sports, state);
    picked.push(choice.sport.key);
    state = choice.state;
  }
  assert.deepEqual(picked, [
    "basketball_nba",
    "soccer_epl",
    "soccer_uefa_champs_league",
    "soccer_uefa_europa_league",
    "cricket_big_bash",
    "soccer_brazil_campeonato",
    "soccer_turkey_super_league",
    "soccer_epl",
    "icehockey_nhl",
  ]);
  assert.deepEqual(picked.filter((key) => general.some((item) => item.key === key)), [
    "basketball_nba",
    "cricket_big_bash",
    "icehockey_nhl",
  ]);
});

test("when no supported football league is active, all available sports are scanned", () => {
  let state = {};
  const sports = general;
  const first = chooseScoutSport(sports, state);
  state = first.state;
  const second = chooseScoutSport(sports, state);
  assert.equal(first.sport.key, "basketball_nba");
  assert.equal(second.sport.key, "cricket_big_bash");
});

test("empty catalog safely returns no sport", () => {
  assert.equal(chooseScoutSport([], {}).sport, null);
});

test("single active supported league works when no general sports are listed", () => {
  let state = {};
  const sports = [priority[0]];
  const picked = [];
  for (let i = 0; i < 4; i++) {
    const result = chooseScoutSport(sports, state);
    picked.push(result.sport.key);
    state = result.state;
  }
  assert.deepEqual(picked, Array(4).fill("soccer_epl"));
});
