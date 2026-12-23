import test from "node:test";
import assert from "node:assert/strict";
import {
  MODEL_MAPPINGS_SHA256,
  MODEL_RUNTIME_SHA256,
  MODEL_SUPPORT_SHA256,
  MODEL_TRAINING_DATA_SHA256,
  MODEL_TRAINING_DATA_SOURCE_COMMIT,
  MODEL_VERSION,
  MODEL_WEIGHTS_SHA256,
  inferQuantBetProbabilities,
  loadFrozenQuantBetModel,
} from "../lib/forecast-journal.js";

test("production loader verifies and loads the exact restored PIT checkpoint", async () => {
  const model = await loadFrozenQuantBetModel();

  assert.equal(MODEL_VERSION, "quantbet-supersoccernet-pit-frozen-v2.1.0");
  assert.equal(MODEL_WEIGHTS_SHA256, "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2");
  assert.equal(MODEL_MAPPINGS_SHA256, "21586c513b1916b90718364fde86d8e88ba4f1c9f0dfb86c253302207c62650b");
  assert.equal(MODEL_RUNTIME_SHA256, "66670cc960762490171a2332cdd743bc941c739a5f286ed65e961144f76c3fcb");
  assert.equal(MODEL_SUPPORT_SHA256, "812733b49214b0a71ba43518db3a310e80c2f3d2aa7b4026a52829df2d1a2d0a");
  assert.equal(MODEL_TRAINING_DATA_SHA256, "946a85765810f8cb4ac0dbe312ff56ab793df9b0a9e3acaa5d161ed0bc3a5b11");
  assert.equal(MODEL_TRAINING_DATA_SOURCE_COMMIT, "e88528ccb39e273983158df9d2e8eeae228b6c61");

  assert.equal(model.runtime.weights_sha256, MODEL_WEIGHTS_SHA256);
  assert.equal(model.runtime.mappings_sha256, MODEL_MAPPINGS_SHA256);
  assert.equal(Object.keys(model.runtime.maps.teams).length, 223);
  // The canonical loader drops rows whose opponent is absent from the frozen team vocabulary.
  assert.ok(model.trainingHistory.length >= 4000 && model.trainingHistory.length < 4519);
  assert.ok(model.support.teams.Fulham.count >= 5);
  assert.ok(model.support.teams.Brighton.count >= 5);

  const features = {
    raw: [3, 8, -0.6, 0.8],
    sequence: [
      [1, 1, 0, 1],
      [1, 2, 0, 0],
      [1, 1, 0, 0],
      [2, 2, 2, 1],
      [0, 2, 4, 0],
    ],
    homeHistoryCount: 5,
    awayHistoryCount: 5,
  };
  const prediction = inferQuantBetProbabilities(model, "Fulham", "Brighton", "39", features);
  assert.equal(prediction.status, "predicted");
  assert.ok(Math.abs(prediction.probabilities.home - 0.27277418971061707) < 1e-6);
  assert.ok(Math.abs(prediction.probabilities.draw - 0.22312547266483307) < 1e-6);
  assert.ok(Math.abs(prediction.probabilities.away - 0.5041003227233887) < 1e-6);
});
