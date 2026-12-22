import test from "node:test";
import assert from "node:assert/strict";
import {
  MODEL_VERSION,
  MODEL_WEIGHTS_SHA256,
  buildQuantBetFeatures,
  parseTrainingCsv,
  inferQuantBetProbabilities,
  registerIndependentForecasts,
  _test,
} from "./forecast-journal.js";

class MemoryBlob {
  constructor() { this.rows = new Map(); }
  async put(path, body, options) {
    assert.equal(options.access, "private");
    assert.equal(options.addRandomSuffix, false);
    assert.equal(options.allowOverwrite, false);
    if (this.rows.has(path)) throw new Error("blob_already_exists");
    this.rows.set(path, JSON.parse(body));
  }
  async get(path) {
    return this.rows.has(path) ? { data: this.rows.get(path) } : null;
  }
}

function zeros(rows, columns) { return Array.from({ length: rows }, () => Array(columns).fill(0)); }
function fakeModel() {
  const maps = {
    teams: { Alpha: 0, Beta: 1 },
    leagues: { "39": 0 },
    scaler_mean: [0, 0, 0, 0],
    scaler_scale: [1, 1, 1, 1],
    temperature: 1,
  };
  const weights = {
    "team_embed.weight": zeros(2, 16),
    "league_embed.weight": zeros(1, 4),
    "lstm.weight_ih_l0": zeros(64, 4),
    "lstm.weight_hh_l0": zeros(64, 16),
    "lstm.bias_ih_l0": Array(64).fill(0),
    "lstm.bias_hh_l0": Array(64).fill(0),
    "fc_layers.0.weight": zeros(128, 58),
    "fc_layers.0.bias": Array(128).fill(0),
    "fc_layers.1.running_mean": Array(128).fill(0),
    "fc_layers.1.running_var": Array(128).fill(1),
    "fc_layers.1.weight": Array(128).fill(1),
    "fc_layers.1.bias": Array(128).fill(0),
    "fc_layers.4.weight": zeros(64, 128),
    "fc_layers.4.bias": Array(64).fill(0),
    "fc_layers.5.running_mean": Array(64).fill(0),
    "fc_layers.5.running_var": Array(64).fill(1),
    "fc_layers.5.weight": Array(64).fill(1),
    "fc_layers.5.bias": Array(64).fill(0),
    "fc_layers.8.weight": zeros(3, 64),
    "fc_layers.8.bias": Array(3).fill(0),
  };
  return {
    runtime: { maps, weights },
    trainingHistory: [],
