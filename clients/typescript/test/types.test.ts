// The published types against what the server sends: test/fixtures.ts holds the typed fixtures, so a wrong type
// fails the build before this test runs.
import assert from "node:assert/strict";
import { test } from "node:test";

import { SHAPES, episode, results } from "./fixtures.js";
import type { KnowledgeResolution, TrustAnswer, TrustKeyDeclaration } from "../src/index.js";

test("knowledge decisions narrow all four payloads without casts", () => {
  const resolutions: KnowledgeResolution[] = [
    { decision: "answer", answer: { days: 30 }, evidence: [], missing: [], refresh: null, usage: { core_resolutions: 1, llm_calls: 0 } },
    { decision: "refresh", answer: null, evidence: [], missing: [], refresh: { connector: "orders", fields: ["order_id"] }, usage: { core_resolutions: 1, llm_calls: 0 } },
    { decision: "clarify", answer: null, evidence: [], missing: ["country"], refresh: null, usage: { core_resolutions: 1, llm_calls: 0 } },
    { decision: "reason", answer: null, evidence: [], missing: [], refresh: null, usage: { core_resolutions: 1, llm_calls: 0 } },
  ];
  for (const result of resolutions) {
    switch (result.decision) {
      case "answer": assert.equal(result.answer["days"], 30); break;
      case "refresh": assert.equal(result.refresh.connector, "orders"); break;
      case "clarify": assert.deepEqual(result.missing, ["country"]); break;
      case "reason": assert.equal(result.answer, null); break;
      default: { const exhaustive: never = result; assert.fail(String(exhaustive)); }
    }
  }
});

test("a refused trust answer types its violations and keys type their constraints", () => {
  const refused: TrustAnswer = { decision: "refused", key: "k", claim: null, text: null, missing: [], reason: null,
    violations: [{ constraint: "constraint:allergens", reason: "dairy" }] };
  const violations: Array<{ constraint: string; reason: string }> | undefined = refused.violations;
  assert.equal(violations?.[0]?.constraint, "constraint:allergens");
  const declaration: TrustKeyDeclaration = { fields: ["occasion"], risk: "high", constraints: ["constraint:allergens"], item: "answer" };
  const listed: string[] | undefined = declaration.constraints;
  assert.deepEqual([listed, declaration.item], [["constraint:allergens"], "answer"]);
});

test("the published types accept what the server sends", () => {
  assert.equal(episode.suggestions[0]?.settled_at, null);
  assert.equal(Object.keys(results).length, 6);
  assert.deepEqual(SHAPES.suggestion, ["at", "for", "id", "item", "need", "outcome", "score", "settled_at"]);
});

test("the admin types accept what the server sends", async () => {
  const { ADMIN_SHAPES, constraint, unenforced } = await import("./fixtures.js");
  assert.deepEqual(ADMIN_SHAPES.signal, ["delta", "id", "on", "relation", "src"]);
  assert.deepEqual(ADMIN_SHAPES.synapse, ["dst", "layer", "props", "rel", "src", "weight"]);
  assert.equal(constraint.enforced, true);
  assert.equal(unenforced.enforced, false);
  assert.equal(unenforced["allowed"] instanceof Array, true); // a shape's own fields ride along, typed as unknown
});
