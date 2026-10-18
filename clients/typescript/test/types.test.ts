// The published types against what the server sends: test/fixtures.ts holds the typed fixtures, so a wrong type
// fails the build before this test runs.
import assert from "node:assert/strict";
import { test } from "node:test";

import { SHAPES, episode, results } from "./fixtures.js";

test("the published types accept what the server sends", () => {
  assert.equal(episode.suggestions[0]?.settled_at, null);
  assert.equal(Object.keys(results).length, 6);
  assert.deepEqual(SHAPES.suggestion, ["at", "for", "id", "item", "need", "outcome", "score", "settled_at"]);
});
