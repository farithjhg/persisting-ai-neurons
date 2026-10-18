// What the server really sends, copied from the library's output (EpisodeBrain in neurons/episodes.py, 0.1.0) and
// typed with the published interfaces: a type that requires a field the server doesn't send fails the build. The
// end-to-end test compares a live server's objects with SHAPES.
import type {
  CloseResult, CommitResult, Commitment, Episode, EpisodeRecord, Ranked, RecordResult, SettleResult, SuggestResult,
  Suggestion,
} from "../src/index.js";

export const suggestion: Suggestion = {
  id: "visit:0001:s001", item: "drink:espresso", for: "cake:carrot", need: "drink", score: 0.7, outcome: null,
  at: 1760000000.0, settled_at: null,
};
export const commitment: Commitment = {
  id: "visit:0001:c001", item: "drink:espresso", qty: 1, status: "committed", suggestion: "visit:0001:s001",
  at: 1760000001.0,
};
export const record: EpisodeRecord = {
  id: "visit:0001:r001", kind: "said", data: { text: "hi" }, mentions: ["cafe:main"], at: 1760000000.0,
};
export const episode: Episode = {
  id: "visit:0001", kind: "visit", status: "open", outcome: null, opened_at: 1760000000.0, closed_at: null,
  subject: null, props: { table: "4" }, pending_suggestion: null, suggestions: [suggestion],
  commitments: [commitment], records: [record],
};
export const ranked: Ranked = { item: "drink:espresso", prior: 0.7, learned: 0, score: 0.7 };
export const results = {
  record: { record: "visit:0001:r001", conflicts: [] } satisfies RecordResult,
  suggest: {
    suggestion: "visit:0001:s001", winner: ranked, ranked: [ranked],
    vetoed: [{ item: "drink:flat_white", reason: "constraint:allergens: ..." }],
  } satisfies SuggestResult,
  emptySuggest: { suggestion: null, winner: null, ranked: [], vetoed: [] } satisfies SuggestResult,
  commit: { commitment } satisfies CommitResult,
  settle: { suggestion: "visit:0001:s001", outcome: "lapsed" } satisfies SettleResult,
  close: {
    episode: "visit:0001",
    learned: [
      { signal: "signal:pairs", src: "cake:carrot", relation: "pairs_with", dst: "drink:espresso", delta: 0.5 },
    ],
  } satisfies CloseResult,
};

/** The fields each kind of object carries, for the end-to-end test to compare with a live server. */
export const SHAPES = {
  episode: Object.keys(episode).sort(),
  suggestion: Object.keys(suggestion).sort(),
  commitment: Object.keys(commitment).sort(),
  record: Object.keys(record).sort(),
  ranked: Object.keys(ranked).sort(),
};

// ------------------------------------------------------------------------------------ the admin API's objects (0.3.0)
import type {
  Constraint, Deleted, Fact, FactWithSynapses, Signal, Synapse, SynapseIn, SynapseOut,
} from "../src/index.js";

export const fact: Fact = { id: "drink:espresso", type: "drink", layer: "fact", props: { price: 2 } };
export const synapseOut: SynapseOut = { rel: "pairs_with", dst: "drink:espresso", weight: 0.7, props: {} };
export const synapseIn: SynapseIn = { src: "cake:carrot", rel: "pairs_with", weight: 0.7, props: {} };
export const factWithSynapses: FactWithSynapses = {
  id: "cake:carrot", type: "cake", layer: "fact", props: {}, out: [synapseOut], in: [],
};
export const synapse: Synapse = {
  src: "cake:carrot", rel: "pairs_with", dst: "drink:espresso", layer: "fact", weight: 0.7, props: { by: "sommelier" },
};
export const constraint: Constraint = {
  id: "constraint:allergens", shape: "path", expect: "absent", paths: [["contains", "has_allergen"]],
  record: "declares_allergy", engine: "constraint/v1", owner: "usecase:cafe",
  on_fail: { suggest: "drop", act: "refuse_with_alternative", recheck: "cancel" }, enforced: true,
};
export const unenforced: Constraint = {
  id: "constraint:categories", shape: "membership", values: "subject.category", allowed: ["drink", "cake"],
  expect: "in", owner: "tenant:r1", on_fail: "drop", enforced: false,
};
/** A rule declared with the Python 0.2.0 library: no owner, engine or on_fail; the server still says `enforced`. */
export const pythonRule: Constraint = {
  id: "constraint:house", shape: "path_hits_record", paths: [["contains"]], record: "said", enforced: true,
};
export const signal: Signal = { id: "signal:pairs", on: "accepted", relation: "pairs_with", delta: 0.5, src: null };
export const deleted: Deleted = { deleted: "drink:tea", existed: true };

/** The fields each admin object carries, for the end-to-end test to compare with a live server. */
export const ADMIN_SHAPES = {
  fact: Object.keys(fact).sort(),
  factWithSynapses: Object.keys(factWithSynapses).sort(),
  synapseOut: Object.keys(synapseOut).sort(),
  synapseIn: Object.keys(synapseIn).sort(),
  synapse: Object.keys(synapse).sort(),
  constraint: Object.keys(constraint).sort(),
  unenforced: Object.keys(unenforced).sort(),
  signal: Object.keys(signal).sort(),
  deleted: Object.keys(deleted).sort(),
};
