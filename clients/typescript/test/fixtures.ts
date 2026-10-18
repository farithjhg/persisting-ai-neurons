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
