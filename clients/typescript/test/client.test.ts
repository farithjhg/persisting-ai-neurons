// Unit tests with an injected fetch: the wire format, errors, timeouts, retries and idempotency keys.
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { test } from "node:test";

import { BrainClient, BrainError, type BrainClientOptions, type KnowledgeEvent } from "../src/index.js";

interface Call {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

type Reply = { status: number; body?: unknown; headers?: Record<string, string> } | Error | "hang";

/** A fetch that answers from a script, one reply per call, and records what it was asked. */
function scripted(...replies: Reply[]) {
  const calls: Call[] = [];
  const fetch = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const headers = Object.fromEntries(new Headers(init?.headers).entries());
    calls.push({
      url: String(input),
      method: init?.method ?? "GET",
      headers,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    });
    const reply = replies.shift();
    if (reply === undefined) throw new Error("no scripted reply left");
    if (reply === "hang") {
      return new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new Error("aborted")));
      });
    }
    if (reply instanceof Error) throw reply;
    return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
      status: reply.status,
      headers: { "content-type": "application/json", ...reply.headers },
    });
  };
  return { fetch, calls };
}

function client(fetch: BrainClientOptions["fetch"], extra: Partial<BrainClientOptions> = {}) {
  const delays: number[] = [];
  const c = new BrainClient({
    baseUrl: "http://brain.test:8000/",
    brain: "cafe",
    token: "t0k",
    ...(fetch ? { fetch } : {}),
    sleep: async (ms: number) => {
      delays.push(ms);
    },
    random: () => 0.5,
    ...extra,
  });
  return { c, delays };
}

const refused = (err: Error) => Object.assign(new TypeError("fetch failed"), { cause: err });

const knowledgeEvent: KnowledgeEvent = {
  event_id: "observation/1", source: { id: "policy", revision: "1" }, observed_at: 1000,
  claim: { key: "returns.policy", kind: "fact", value: { days: 30 } },
};

test("knowledge routes preserve bodies, credentials and event replay without header keys", async () => {
  const { fetch, calls } = scripted(...Array.from({ length: 5 }, () => ({ status: 200, body: {} })));
  const { c } = client(fetch, { brain: "tenant / one", adminToken: "admin" });
  await c.observeKnowledge(knowledgeEvent, { subject: "alice" });
  await c.resolveKnowledge({ key: "returns.policy", candidate_ids: ["id / ?"] }, { subject: "alice" });
  await c.knowledgeFeedback("feedback/1", "id / ?", "accepted", { subject: "alice" });
  await c.publishKnowledge("id / ?", { validUntil: 2000, scope: "tenant", supersedes: ["old"] });
  await c.revokeKnowledge("id / ?");
  const prefix = "http://brain.test:8000/v1/brains/tenant%20%2F%20one";
  assert.deepEqual(calls.map((call) => call.url), [
    `${prefix}/knowledge/observe`, `${prefix}/knowledge/resolve`, `${prefix}/knowledge/feedback`,
    `${prefix}/admin/knowledge/publish`, `${prefix}/admin/knowledge/revoke`,
  ]);
  assert.deepEqual(calls.map((call) => call.body), [
    { event: knowledgeEvent, subject: "alice" },
    { request: { key: "returns.policy", candidate_ids: ["id / ?"] }, subject: "alice" },
    { event_id: "feedback/1", id: "id / ?", outcome: "accepted", subject: "alice" },
    { id: "id / ?", valid_until: 2000, scope: "tenant", supersedes: ["old"] }, { id: "id / ?" },
  ]);
  assert.deepEqual(calls.map((call) => call.headers["authorization"]), ["Bearer t0k", "Bearer t0k", "Bearer t0k", "Bearer admin", "Bearer admin"]);
  assert.ok(calls.every((call) => call.method === "POST" && call.headers["idempotency-key"] === undefined));
});

test("knowledge calls retry lost replies with identical bodies and never retry conflicts", async () => {
  const operations = [
    (c: BrainClient) => c.observeKnowledge(knowledgeEvent, { subject: "alice" }),
    (c: BrainClient) => c.resolveKnowledge({ key: "returns.policy" }, { subject: "alice" }),
    (c: BrainClient) => c.knowledgeFeedback("feedback/1", "id", "accepted", { subject: "alice" }),
    (c: BrainClient) => c.publishKnowledge("id", { validUntil: 2000 }),
    (c: BrainClient) => c.revokeKnowledge("id"),
  ];
  for (const operation of operations) {
    const scriptedReply = scripted(new Error("lost reply"), { status: 200, body: {} });
    await operation(client(scriptedReply.fetch, { adminToken: "admin" }).c);
    assert.equal(scriptedReply.calls.length, 2);
    assert.deepEqual(scriptedReply.calls[0]?.body, scriptedReply.calls[1]?.body);
    const conflict = scripted({ status: 409, body: { code: "conflict", error: "conflict" } });
    await assert.rejects(operation(client(conflict.fetch, { adminToken: "admin" }).c), (error: unknown) => error instanceof BrainError && error.code === "conflict");
    assert.equal(conflict.calls.length, 1);
  }
});

test("knowledge retries snapshot caller inputs and admin calls require an admin credential", async () => {
  const event = structuredClone(knowledgeEvent);
  const { fetch, calls } = scripted(new Error("lost reply"), { status: 200, body: {} });
  const { c } = client(fetch, { sleep: async () => { event.claim.value = { days: 999 }; } });
  await c.observeKnowledge(event, { subject: "alice" });
  assert.deepEqual(calls[0]?.body, calls[1]?.body);
  const empty = scripted();
  const withoutAdmin = client(empty.fetch).c;
  await assert.rejects(withoutAdmin.publishKnowledge("id", { validUntil: 2000 }), TypeError);
  await assert.rejects(withoutAdmin.revokeKnowledge("id"), TypeError);
  assert.equal(empty.calls.length, 0);
});

test("trust routes carry bodies, credentials and event ids without header keys", async () => {
  const { fetch, calls } = scripted(...Array.from({ length: 8 }, () => ({ status: 200, body: {} })));
  const { c } = client(fetch, { brain: "tenant / one", adminToken: "admin" });
  await c.declareTrustKey("shipping.days", { fields: ["country"], risk: "grants", connector: "orders", patterns: ["when"], ttlDays: 10 });
  await c.groundTrustDocument("faq / 1", { revision: "r1", text: "| x |", sourceOfRecord: true });
  await c.captureTrust("shipping.days", { conditions: { country: "ES" }, answer: 2, origin: "model", subject: "alice", eventId: "c/1", weight: 0.5 });
  await c.trustEvidence("trust:claim:1", { kind: "E4", outcome: "accept", weight: 0.5 }, { eventId: "e/1", subject: "bob" });
  await c.answerTrust({ subject: "zoe", question: "when", context: { country: "ES" } });
  await c.trustClaim("trust:claim:1", { subject: "zoe" });
  await c.trustStats();
  await c.adminTrustEvidence("trust:claim:1", { kind: "E5", decision: "approve" }, { eventId: "r/1", subject: "ops" });
  const prefix = "http://brain.test:8000/v1/brains/tenant%20%2F%20one";
  assert.deepEqual(calls.map((call) => `${call.method} ${call.url}`), [
    `POST ${prefix}/admin/trust/keys`, `POST ${prefix}/admin/trust/documents`, `POST ${prefix}/trust/capture`,
    `POST ${prefix}/trust/evidence`, `POST ${prefix}/trust/answer`, `POST ${prefix}/trust/claim`,
    `GET ${prefix}/trust/stats`, `POST ${prefix}/admin/trust/evidence`,
  ]);
  assert.deepEqual(calls.map((call) => call.body), [
    { key: "shipping.days", fields: ["country"], risk: "grants", connector: "orders", patterns: ["when"], ttl_days: 10 },
    { id: "faq / 1", revision: "r1", text: "| x |", source_of_record: true },
    { key: "shipping.days", conditions: { country: "ES" }, answer: 2, origin: "model", subject: "alice", event_id: "c/1", weight: 0.5 },
    { kind: "E4", outcome: "accept", weight: 0.5, id: "trust:claim:1", event_id: "e/1", subject: "bob" },
    { subject: "zoe", question: "when", context: { country: "ES" } },
    { id: "trust:claim:1", subject: "zoe" }, undefined,
    { kind: "E5", decision: "approve", id: "trust:claim:1", event_id: "r/1", subject: "ops" },
  ]);
  assert.deepEqual(calls.map((call) => call.headers["authorization"]),
    ["Bearer admin", "Bearer admin", "Bearer t0k", "Bearer t0k", "Bearer t0k", "Bearer t0k", "Bearer t0k", "Bearer admin"]);
  assert.ok(calls.every((call) => call.headers["idempotency-key"] === undefined));
});

test("trust writes retry lost replies with identical bodies, never retry refusals, and admin calls need the admin token", async () => {
  const operations = [
    (c: BrainClient) => c.captureTrust("k", { conditions: { a: "x" }, answer: 1, origin: "model", subject: "s", eventId: "e" }),
    (c: BrainClient) => c.trustEvidence("id", { kind: "E0", verdict: "pass" }, { eventId: "e", subject: "s" }),
    (c: BrainClient) => c.answerTrust({ subject: "s", key: "k", context: { a: "x" } }),
    (c: BrainClient) => c.trustClaim("id", { subject: "s" }),
    (c: BrainClient) => c.trustStats(),
    (c: BrainClient) => c.declareTrustKey("k", { fields: ["a"], risk: "low" }),
    (c: BrainClient) => c.groundTrustDocument("d", { revision: "1", text: "x" }),
    (c: BrainClient) => c.adminTrustEvidence("id", { kind: "E5", decision: "reject" }, { eventId: "e", subject: "s" }),
  ];
  for (const operation of operations) {
    const lost = scripted(new Error("lost reply"), { status: 200, body: {} });
    await operation(client(lost.fetch, { adminToken: "admin" }).c);
    assert.equal(lost.calls.length, 2);
    assert.deepEqual(lost.calls[0]?.body, lost.calls[1]?.body);
    const refused = scripted({ status: 422, body: { code: "personal_data", error: "Trust input contains personal data" } });
    await assert.rejects(operation(client(refused.fetch, { adminToken: "admin" }).c),
      (error: unknown) => error instanceof BrainError && error.status === 422 && error.code === "personal_data");
    assert.equal(refused.calls.length, 1);
  }
  const conditions = { country: "ES" };
  const snapshot = scripted(new Error("lost reply"), { status: 200, body: {} });
  const { c } = client(snapshot.fetch, { sleep: async () => { conditions.country = "FR"; } });
  await c.captureTrust("k", { conditions, answer: 1, origin: "model", subject: "s", eventId: "e" });
  assert.deepEqual(snapshot.calls[0]?.body, snapshot.calls[1]?.body);
  const extraction = { country: "ES" };
  const grounding = scripted(new Error("lost reply"), { status: 200, body: {} });
  const second = client(grounding.fetch, { sleep: async () => { extraction.country = "FR"; } }).c;
  await second.trustEvidence("id", { kind: "E1", document: "faq", quote: "| x | country=ES | 2 |", conditions: extraction, answer: 2 },
    { eventId: "g", subject: "extractor" });
  assert.deepEqual(grounding.calls[0]?.body, grounding.calls[1]?.body);
  const empty = scripted();
  const withoutAdmin = client(empty.fetch).c;
  await assert.rejects(withoutAdmin.declareTrustKey("k", { fields: [], risk: "low" }), TypeError);
  await assert.rejects(withoutAdmin.groundTrustDocument("d", { revision: "1", text: "x" }), TypeError);
  await assert.rejects(withoutAdmin.adminTrustEvidence("id", { kind: "E5", decision: "approve" }, { eventId: "e", subject: "s" }), TypeError);
  assert.equal(empty.calls.length, 0);
});

test("connector and verifier evidence use their own routes and tokens and need their options", async () => {
  const { fetch, calls } = scripted({ status: 200, body: {} }, { status: 200, body: {} });
  const { c } = client(fetch, { connectorToken: "conn", verifierToken: "veri" });
  await c.connectorEvidence("id/1", { kind: "E2", connector: "orders", value: 7 }, { eventId: "r", subject: "s" });
  await c.verifierEvidence("id/1", { kind: "E1", document: "doc", quote: "q", conditions: { x: "a" }, answer: 7 },
    { eventId: "g", subject: "s" });
  assert.deepEqual(calls.map((call) => [call.url.replace("http://brain.test:8000/v1/brains/cafe", ""), call.headers["authorization"]]), [
    ["/trust/connector/evidence", "Bearer conn"], ["/trust/verifier/evidence", "Bearer veri"]]);
  assert.deepEqual(calls[0]?.body, { kind: "E2", connector: "orders", value: 7, id: "id/1", event_id: "r", subject: "s" });
  assert.ok(calls.every((call) => call.headers["x-neurons-signature"] === undefined));
  const empty = scripted();
  const bare = client(empty.fetch).c;
  await assert.rejects(bare.connectorEvidence("i", { kind: "E2", connector: "o", value: 1 }, { eventId: "e", subject: "s" }), TypeError);
  await assert.rejects(bare.verifierEvidence("i", { kind: "E3", verdict: "pass", generator: "a", verifier: "b" }, { eventId: "e", subject: "s" }), TypeError);
  assert.equal(empty.calls.length, 0);
});

test("with a report key, capture and evidence are signed reports; a retry is re-signed with a new request id", async () => {
  const key = "a-report-key-0123456789abcdef-0123456789";
  const { fetch, calls } = scripted(new Error("lost reply"), { status: 200, body: {} }, { status: 200, body: {} },
    { status: 200, body: {} });
  const { c } = client(fetch, { reportKey: key, now: () => 1_700_000_123_456 });
  await c.trustEvidence("id", { kind: "E4", outcome: "accept", weight: 1.0 }, { eventId: "a", subject: "v" });
  await c.captureTrust("k", { conditions: { x: "a" }, answer: 1, origin: "model", subject: "v", eventId: "c", weight: 1.0 });
  await c.answerTrust({ subject: "v", key: "k", context: { x: "a" }, episode: "visit:0001" });
  for (const call of calls.slice(0, 3)) {
    const stamp = call.headers["x-neurons-timestamp"], requestId = call.headers["x-neurons-request-id"];
    assert.equal(stamp, "1700000123");
    const path = new URL(call.url).pathname;
    const expected = createHmac("sha256", key).update(`POST\n${path}\n${stamp}\n${requestId}\n`)
      .update(JSON.stringify(call.body)).digest("hex");
    assert.equal(call.headers["x-neurons-signature"], `v1=${expected}`);
  }
  assert.notEqual(calls[0]?.headers["x-neurons-request-id"], calls[1]?.headers["x-neurons-request-id"]);
  assert.deepEqual(calls[0]?.body, calls[1]?.body);
  assert.equal(calls[3]?.headers["x-neurons-signature"], undefined, "answers are not reports");
  assert.deepEqual(calls[3]?.body, { subject: "v", key: "k", context: { x: "a" }, episode: "visit:0001" });
  const unsigned = scripted({ status: 200, body: {} });
  await client(unsigned.fetch).c.trustEvidence("id", { kind: "E0", verdict: "pass" }, { eventId: "e", subject: "s" });
  assert.equal(unsigned.calls[0]?.headers["x-neurons-signature"], undefined);
  assert.throws(() => client(undefined, { reportKey: "short" }), /reportKey/);
  assert.throws(() => client(undefined, { reportKey: "k".repeat(31) }), /reportKey/);
  assert.throws(() => client(undefined, { reportKey: new Uint8Array(31) }), /reportKey/);
  client(undefined, { reportKey: "k".repeat(32) });
  client(undefined, { reportKey: new Uint8Array(32) });
});

test("the signed path is the path sent, a base URL prefix included", async () => {
  const key = "a-report-key-0123456789abcdef-0123456789";
  const { fetch, calls } = scripted({ status: 200, body: {} });
  const { c } = client(fetch, { baseUrl: "http://brain.test:8000/edge/brains", reportKey: key, now: () => 1_700_000_000_000 });
  await c.trustEvidence("id", { kind: "E0", verdict: "pass" }, { eventId: "e", subject: "s" });
  const call = calls[0]!;
  assert.equal(new URL(call.url).pathname, "/edge/brains/v1/brains/cafe/trust/evidence");
  const expected = createHmac("sha256", key)
    .update(`POST\n/edge/brains/v1/brains/cafe/trust/evidence\n1700000000\n${call.headers["x-neurons-request-id"]}\n`)
    .update(JSON.stringify(call.body)).digest("hex");
  assert.equal(call.headers["x-neurons-signature"], `v1=${expected}`);
});

test("a byte report key is copied, so changing the caller's array later changes nothing", async () => {
  const bytes = new TextEncoder().encode("a-report-key-0123456789abcdef-0123456789");
  const { fetch, calls } = scripted({ status: 200, body: {} });
  const { c } = client(fetch, { reportKey: bytes, now: () => 1_700_000_000_000 });
  bytes.fill(0);
  await c.trustEvidence("id", { kind: "E0", verdict: "pass" }, { eventId: "e", subject: "s" });
  const call = calls[0]!;
  const expected = createHmac("sha256", "a-report-key-0123456789abcdef-0123456789")
    .update(`POST\n${new URL(call.url).pathname}\n1700000000\n${call.headers["x-neurons-request-id"]}\n`)
    .update(JSON.stringify(call.body)).digest("hex");
  assert.equal(call.headers["x-neurons-signature"], `v1=${expected}`);
});

test("secrets stay out of the client's public state", () => {
  const { c } = client(undefined, { connectorToken: "conn-secret", verifierToken: "veri-secret",
    reportKey: "report-secret-0123456789abcdef-01234567" });
  const shown = JSON.stringify(c) + JSON.stringify(c.options);
  for (const secret of ["conn-secret", "veri-secret", "report-secret"]) assert.ok(!shown.includes(secret), secret);
});

test("a refused answer carries its violations", async () => {
  const { fetch } = scripted({ status: 200, body: { decision: "refused", key: "k", claim: null, text: null, missing: [],
    reason: null, violations: [{ constraint: "constraint:allergens", reason: "dairy" }] } });
  const answer = await client(fetch).c.answerTrust({ subject: "s", key: "k", episode: "visit:0001" });
  assert.equal(answer.decision, "refused");
  assert.deepEqual(answer.violations, [{ constraint: "constraint:allergens", reason: "dairy" }]);
});

test("requests carry the token, JSON and encoded ids", async () => {
  const { fetch, calls } = scripted({ status: 200, body: { record: "visit:0001:r001", conflicts: [] } });
  const { c } = client(fetch);
  const r = await c.record("visit:0001", "said", { data: { text: "hi" }, mentions: ["item:x"], idempotencyKey: "k1" });
  assert.deepEqual(r, { record: "visit:0001:r001", conflicts: [] });
  const call = calls[0]!;
  assert.equal(call.url, "http://brain.test:8000/v1/brains/cafe/episodes/visit%3A0001/record");
  assert.equal(call.method, "POST");
  assert.equal(call.headers["authorization"], "Bearer t0k");
  assert.equal(call.headers["content-type"], "application/json");
  assert.equal(call.headers["idempotency-key"], "k1");
  assert.deepEqual(call.body, { kind: "said", data: { text: "hi" }, mentions: ["item:x"] });
});

test("every operation goes to its route with its body", async () => {
  const ok = { status: 200, body: {} };
  const { fetch, calls } = scripted({ status: 200, body: { ok: true } }, ok,
    { status: 201, body: { id: "visit:0001" } }, ok, ok, ok, ok, ok, ok, ok);
  const { c } = client(fetch);
  await c.health();
  await c.brainInfo();
  await c.openEpisode("visit", { context: { table: "4" }, subject: "guest:ana" });
  await c.episode("visit:0001");
  await c.episodes({ status: "open", kind: "visit", props: { table: "4" } });
  await c.suggest("visit:0001", "drink", [{ item: "drink:espresso", prior: 0.7 }], { for: "cake:carrot" });
  await c.commit("visit:0001", "drink:espresso", { qty: 2 });
  await c.withdraw("visit:0001", "visit:0001:c001");
  await c.settle("visit:0001", "visit:0001:s001", "lapsed");
  await c.closeEpisode("visit:0001", "paid");
  const routes = calls.map((x) => `${x.method} ${x.url.replace("http://brain.test:8000", "")}`);
  assert.deepEqual(routes, [
    "GET /v1/health",
    "GET /v1/brains/cafe",
    "POST /v1/brains/cafe/episodes",
    "GET /v1/brains/cafe/episodes/visit%3A0001",
    "GET /v1/brains/cafe/episodes?status=open&kind=visit&props.table=4",
    "POST /v1/brains/cafe/episodes/visit%3A0001/suggest",
    "POST /v1/brains/cafe/episodes/visit%3A0001/commit",
    "POST /v1/brains/cafe/episodes/visit%3A0001/commitments/visit%3A0001%3Ac001/withdraw",
    "POST /v1/brains/cafe/episodes/visit%3A0001/suggestions/visit%3A0001%3As001",
    "POST /v1/brains/cafe/episodes/visit%3A0001/close",
  ]);
  assert.deepEqual(calls.map((x) => x.body), [
    undefined, undefined, { kind: "visit", context: { table: "4" }, subject: "guest:ana" }, undefined, undefined,
    { need: "drink", candidates: [{ item: "drink:espresso", prior: 0.7 }], for: "cake:carrot" },
    { item: "drink:espresso", qty: 2 }, {}, { outcome: "lapsed" }, { outcome: "paid" },
  ]);
});

test("an error answer becomes a BrainError with status, code, reason and item", async () => {
  const veto = { error: "drink:flat_white is vetoed", code: "vetoed", item: "drink:flat_white", reason: "dairy" };
  const { fetch, calls } = scripted({ status: 409, body: veto });
  const { c } = client(fetch);
  await assert.rejects(c.commit("visit:0001", "drink:flat_white"), (err: unknown) => {
    assert.ok(err instanceof BrainError);
    assert.equal(err.status, 409);
    assert.equal(err.code, "vetoed");
    assert.equal(err.reason, "dairy");
    assert.equal(err.item, "drink:flat_white");
    assert.deepEqual(err.body, veto);
    return true;
  });
  assert.equal(calls.length, 1, "a 409 is an answer, not a failure: no retry");
});

test("an error answer that isn't JSON still becomes a BrainError", async () => {
  const fetch = async () => new Response("<html>bad gateway</html>", { status: 502 });
  const { c } = client(fetch, { retries: 0 });
  await assert.rejects(c.health(), (err: unknown) => err instanceof BrainError && err.status === 502 &&
    err.code === "http_502");
});

test("503 is retried after Retry-After, then succeeds", async () => {
  const busy = { status: 503, body: { error: "busy", code: "busy" }, headers: { "retry-after": "2" } };
  const { fetch, calls } = scripted(busy, busy, { status: 200, body: { suggestion: null } });
  const { c, delays } = client(fetch);
  await c.suggest("visit:0001", "drink", []);
  assert.equal(calls.length, 3);
  assert.deepEqual(delays, [2000, 2000]);
});

test("backoff is exponential with full jitter and a ceiling", async () => {
  const { fetch } = scripted(refused(new Error("ECONNREFUSED")), refused(new Error("x")), refused(new Error("x")),
    refused(new Error("x")), refused(new Error("x")), { status: 200, body: { ok: true } });
  const { c, delays } = client(fetch, { retries: 5, backoffMs: 100, maxBackoffMs: 500, random: () => 1 });
  await c.health();
  assert.deepEqual(delays, [100, 200, 400, 500, 500]);
  const half = client(scripted(refused(new Error("x")), { status: 200, body: {} }).fetch, { random: () => 0.5 });
  await half.c.health();
  assert.deepEqual(half.delays, [50], "half of the first ceiling");
});

test("a retried write sends the same Idempotency-Key, generated when the caller gives none", async () => {
  const { fetch, calls } = scripted(refused(new Error("reset")), { status: 503, body: { code: "busy" } },
    { status: 200, body: { commitment: {} } });
  const { c } = client(fetch);
  await c.commit("visit:0001", "drink:espresso");
  const keys = calls.map((x) => x.headers["idempotency-key"]);
  assert.equal(keys.length, 3);
  assert.ok(keys[0] && keys[0].length >= 16 && keys[0].length <= 128, String(keys[0]));
  assert.ok(keys.every((k) => k === keys[0]));
  const two = scripted({ status: 200, body: {} }, { status: 200, body: {} });
  const second = client(two.fetch);
  await second.c.record("visit:0001", "said");
  await second.c.record("visit:0001", "said");
  assert.notEqual(two.calls[0]!.headers["idempotency-key"], two.calls[1]!.headers["idempotency-key"],
    "each call is its own logical action");
});

test("every keyed operation sends a key; the others never do", async () => {
  const replies = Array.from({ length: 9 }, () => ({ status: 200, body: {} }));
  const { fetch, calls } = scripted(...replies);
  const { c } = client(fetch);
  await c.record("e", "said");
  await c.commit("e", "i");
  await c.settle("e", "s", "lapsed");
  await c.closeEpisode("e", "paid");
  await c.openEpisode("visit");
  await c.suggest("e", "n", []);
  await c.withdraw("e", "c");
  await c.episode("e");
  await c.episodes();
  assert.deepEqual(calls.map((x) => "idempotency-key" in x.headers), [true, true, true, true, false, false, false,
    false, false]);
});

test("open is retried on 503 only: a lost answer might mean the episode exists", async () => {
  const busy = scripted({ status: 503, body: { code: "busy" } }, { status: 201, body: { id: "visit:0001" } });
  assert.deepEqual(await client(busy.fetch).c.openEpisode("visit"), { id: "visit:0001" });
  const lost = scripted(refused(new Error("reset")), { status: 201, body: { id: "visit:0002" } });
  await assert.rejects(client(lost.fetch).c.openEpisode("visit"), (err: unknown) =>
    err instanceof BrainError && err.code === "unreachable" && err.status === 0);
  assert.equal(lost.calls.length, 1);
});

test("reads, suggest and withdraw are retried on connection errors", async () => {
  for (const call of [
    (c: BrainClient) => c.episode("e"),
    (c: BrainClient) => c.episodes(),
    (c: BrainClient) => c.suggest("e", "n", []),
    (c: BrainClient) => c.withdraw("e", "c"),
  ]) {
    const { fetch, calls } = scripted(refused(new Error("ECONNRESET")), { status: 200, body: {} });
    await call(client(fetch).c);
    assert.equal(calls.length, 2);
  }
});

test("a request that takes too long is aborted, retried, and reported as a timeout", async () => {
  const { fetch, calls } = scripted("hang", "hang", "hang");
  const { c } = client(fetch, { timeoutMs: 20, retries: 2 });
  await assert.rejects(c.episode("e"), (err: unknown) => {
    assert.ok(err instanceof BrainError);
    assert.equal(err.code, "timeout");
    assert.equal(err.status, 0);
    return true;
  });
  assert.equal(calls.length, 3);
});

test("retries stop after the limit and the last failure is thrown", async () => {
  const busy = { status: 503, body: { error: "busy", code: "busy" } };
  const { fetch, calls } = scripted(busy, busy, busy, busy);
  const { c } = client(fetch, { retries: 3 });
  await assert.rejects(c.health(), (err: unknown) => err instanceof BrainError && err.status === 503 &&
    err.code === "busy");
  assert.equal(calls.length, 4);
});

test("client errors are never retried", async () => {
  for (const status of [400, 401, 403, 404, 409, 413, 422, 500]) {
    const { fetch, calls } = scripted({ status, body: { error: "no", code: "x" } }, { status: 200, body: {} });
    await assert.rejects(client(fetch).c.episode("e"));
    assert.equal(calls.length, 1, `status ${status}`);
  }
});

test("the token stays out of the client's public state", async () => {
  const { inspect } = await import("node:util");
  const c = new BrainClient({ baseUrl: "http://127.0.0.1:8000", brain: "cafe", token: "secret-token-xyz" });
  assert.equal("token" in c.options, false);
  assert.doesNotMatch(JSON.stringify(c), /secret-token-xyz/);
  assert.doesNotMatch(inspect(c, { depth: 5 }), /secret-token-xyz/);
});

test("a baseUrl that isn't an absolute http(s) URL is refused at once, not retried", () => {
  for (const baseUrl of ["127.0.0.1:8000", "/v1", "ftp://brain.test", "not a url", "http://brain.test/?x=1",
    "http://brain.test/#top"]) {
    assert.throws(() => new BrainClient({ baseUrl, brain: "cafe", token: "t" }), /baseUrl/, baseUrl);
  }
});

test("a server's Retry-After is honoured up to a cap", async () => {
  const slow = { status: 503, body: { code: "busy" }, headers: { "retry-after": "3600" } };
  const { fetch } = scripted(slow, { status: 200, body: { ok: true } });
  const { c, delays } = client(fetch, { maxRetryAfterMs: 1500 });
  await c.health();
  assert.deepEqual(delays, [1500]);
});

test("408 (the body didn't all arrive) is retried where a retry is safe, open excepted", async () => {
  const late = { status: 408, body: { code: "timeout" } };
  const keyed = scripted(late, { status: 200, body: { commitment: {} } });
  await client(keyed.fetch).c.commit("e", "i");
  assert.equal(keyed.calls.length, 2);
  assert.equal(keyed.calls[0]!.headers["idempotency-key"], keyed.calls[1]!.headers["idempotency-key"]);
  const open = scripted(late, { status: 201, body: {} });
  await assert.rejects(client(open.fetch).c.openEpisode("visit"), (err: unknown) =>
    err instanceof BrainError && err.status === 408);
  assert.equal(open.calls.length, 1);
});

test("numeric options that make no sense are refused at construction", () => {
  const base = { baseUrl: "http://127.0.0.1:8000", brain: "cafe", token: "t" };
  for (const bad of [{ timeoutMs: 0 }, { timeoutMs: Number.NaN }, { retries: -1 }, { retries: 1.5 },
    { backoffMs: -5 }, { maxBackoffMs: Number.POSITIVE_INFINITY }, { maxRetryAfterMs: -1 }]) {
    assert.throws(() => new BrainClient({ ...base, ...bad }), /BrainClient: /, JSON.stringify(bad));
  }
  assert.doesNotThrow(() => new BrainClient({ ...base, retries: 0, backoffMs: 0, maxRetryAfterMs: 0 }));
});

test("the defaults: 10 s timeout, 3 retries, the platform fetch", () => {
  const c = new BrainClient({ baseUrl: "http://127.0.0.1:8000", brain: "cafe", token: "t" });
  assert.equal(c.options.timeoutMs, 10_000);
  assert.equal(c.options.retries, 3);
  assert.equal(typeof c.options.fetch, "function");
  assert.throws(() => new BrainClient({ baseUrl: "", brain: "cafe", token: "t" }), /baseUrl/);
  assert.throws(() => new BrainClient({ baseUrl: "http://x", brain: "", token: "t" }), /brain/);
  assert.throws(() => new BrainClient({ baseUrl: "http://x", brain: "b", token: "" }), /token/);
});

// ------------------------------------------------------------------------------------------- the admin methods

const ADMIN = { adminToken: "adm1n-t0k" };
const RULE = {
  shape: "path" as const, expect: "absent" as const, paths: [["contains", "has_allergen"]], record: "declares_allergy",
  engine: "constraint/v1", owner: "usecase:cafe" as const,
  on_fail: { suggest: "drop" as const, act: "refuse_with_alternative" as const, recheck: "cancel" as const },
};

test("every admin method goes to its route with its body, the admin token and no key", async () => {
  const ok = (body: unknown) => ({ status: 200, body });
  const { fetch, calls } = scripted(ok({ facts: [], total: 0 }), ok({}), ok({}), ok({}), ok({}), ok({}),
    ok({ constraints: [] }), ok({}), ok({}), ok({}), ok({ signals: [] }), ok({}), ok({}));
  const { c } = client(fetch, ADMIN);
  await c.facts({ type: "drink", limit: 2 });
  await c.fact("cake:carrot");
  await c.declareFact("drink:tea", { type: "drink", props: { name: "Tea" } });
  await c.deleteFact("drink:tea", { cascade: true });
  await c.declareSynapse("cake:carrot", "pairs_with", "drink:tea", { weight: 0.8, props: { by: "sommelier" } });
  await c.deleteSynapse("cake:carrot", "pairs_with", "drink:tea");
  await c.constraints();
  await c.constraint("constraint:allergens");
  await c.declareConstraint("constraint:allergens", RULE);
  await c.deleteConstraint("constraint:allergens", { owner: "tenant:r1" });
  await c.signals();
  await c.declareSignal("signal:pairs", { on: "accepted", relation: "pairs_with", delta: 0.5 });
  await c.deleteSignal("signal:pairs");
  const A = "/v1/brains/cafe/admin";
  assert.deepEqual(calls.map((x) => `${x.method} ${x.url.replace("http://brain.test:8000", "")}`), [
    `GET ${A}/facts?type=drink&limit=2`,
    `GET ${A}/facts/cake%3Acarrot`,
    `PUT ${A}/facts/drink%3Atea`,
    `DELETE ${A}/facts/drink%3Atea?cascade=true`,
    `PUT ${A}/facts/cake%3Acarrot/synapses/pairs_with/drink%3Atea`,
    `DELETE ${A}/facts/cake%3Acarrot/synapses/pairs_with/drink%3Atea`,
    `GET ${A}/constraints`,
    `GET ${A}/constraints/constraint%3Aallergens`,
    `PUT ${A}/constraints/constraint%3Aallergens`,
    `DELETE ${A}/constraints/constraint%3Aallergens?owner=tenant%3Ar1`,
    `GET ${A}/signals`,
    `PUT ${A}/signals/signal%3Apairs`,
    `DELETE ${A}/signals/signal%3Apairs`,
  ]);
  assert.deepEqual(calls.map((x) => x.body), [
    undefined, undefined, { type: "drink", props: { name: "Tea" } }, undefined,
    { weight: 0.8, props: { by: "sommelier" } }, undefined, undefined, undefined, RULE, undefined, undefined,
    { on: "accepted", relation: "pairs_with", delta: 0.5 }, undefined,
  ]);
  for (const call of calls) {
    assert.equal(call.headers["authorization"], "Bearer adm1n-t0k", call.url);
    assert.equal("idempotency-key" in call.headers, false, call.url);
    assert.equal("content-type" in call.headers, call.body !== undefined, `${call.method} ${call.url}`);
  }
});

test("facts keeps the total; constraints and signals unwrap their lists", async () => {
  const facts = { facts: [{ id: "drink:tea", type: "drink", layer: "fact", props: {} }], total: 3 };
  const constraints = { constraints: [{ ...RULE, id: "constraint:allergens", enforced: true }] };
  const signals = { signals: [{ id: "signal:pairs", on: "accepted", relation: "pairs_with", delta: 0.5, src: null }] };
  const { fetch } = scripted({ status: 200, body: facts }, { status: 200, body: constraints },
    { status: 200, body: signals });
  const { c } = client(fetch, ADMIN);
  assert.deepEqual(await c.facts(), facts);
  assert.deepEqual(await c.constraints(), constraints.constraints);
  assert.deepEqual(await c.signals(), signals.signals);
});

test("optional parts are absent on the wire when not given", async () => {
  const ok = { status: 200, body: {} };
  const { fetch, calls } = scripted(ok, ok, ok, ok);
  const { c } = client(fetch, ADMIN);
  await c.facts();
  await c.declareFact("drink:tea", { type: "drink" });
  await c.deleteFact("drink:tea");
  await c.declareSynapse("a", "r", "b");
  assert.equal(calls[0]!.url, "http://brain.test:8000/v1/brains/cafe/admin/facts");
  assert.deepEqual(calls[1]!.body, { type: "drink" });
  assert.equal(calls[2]!.url, "http://brain.test:8000/v1/brains/cafe/admin/facts/drink%3Atea");
  assert.deepEqual(calls[3]!.body, {});
});

test("without adminToken every admin method rejects with a TypeError and sends nothing", async () => {
  const { fetch, calls } = scripted();
  const { c } = client(fetch);
  const methods: Array<(x: BrainClient) => Promise<unknown>> = [
    (x) => x.facts(), (x) => x.fact("a"), (x) => x.declareFact("a", { type: "t" }), (x) => x.deleteFact("a"),
    (x) => x.declareSynapse("a", "r", "b"), (x) => x.deleteSynapse("a", "r", "b"), (x) => x.constraints(),
    (x) => x.constraint("a"), (x) => x.declareConstraint("a", RULE), (x) => x.deleteConstraint("a", { owner: "tenant:r1" }),
    (x) => x.signals(), (x) => x.declareSignal("a", { on: "accepted", relation: "r", delta: 1 }), (x) => x.deleteSignal("a"),
  ];
  for (const call of methods) {
    await assert.rejects(call(c), (err: unknown) => err instanceof TypeError && /adminToken/.test(String(err)));
  }
  assert.equal(calls.length, 0);
  assert.throws(() => new BrainClient({ baseUrl: "http://x", brain: "b", token: "t", adminToken: "" }), /adminToken/);
});

test("the episode routes keep the brain token when an admin token is set, and never the other way round", async () => {
  const ok = { status: 200, body: {} };
  const { fetch, calls } = scripted(ok, ok, ok);
  const { c } = client(fetch, ADMIN);
  await c.health();
  await c.record("visit:0001", "said");
  await c.facts();
  assert.deepEqual(calls.map((x) => x.headers["authorization"]), ["Bearer t0k", "Bearer t0k", "Bearer adm1n-t0k"]);
});

test("admin calls retry on 503 with Retry-After, on connection errors, timeouts and 408, like reads", async () => {
  const busy = { status: 503, body: { code: "busy" }, headers: { "retry-after": "1" } };
  for (const first of [busy, refused(new Error("ECONNRESET")), "hang" as const, { status: 408, body: { code: "timeout" } }]) {
    const { fetch, calls } = scripted(first, { status: 200, body: {} });
    const { c } = client(fetch, { ...ADMIN, timeoutMs: 20 });
    await c.declareFact("drink:tea", { type: "drink" });
    assert.equal(calls.length, 2, JSON.stringify(first));
    assert.deepEqual(calls[0]!.body, calls[1]!.body, "a retried declaration sends the same body");
    assert.equal("idempotency-key" in calls[1]!.headers, false);
  }
});

test("an admin error answer is a BrainError, not retried", async () => {
  for (const [status, code] of [[403, "not_owner"], [409, "conflict"], [409, "referenced"], [422, "unknown_neuron"],
    [401, "unauthorized"], [403, "forbidden"], [400, "bad_request"]] as const) {
    const { fetch, calls } = scripted({ status, body: { error: "no", code } }, { status: 200, body: {} });
    const { c } = client(fetch, ADMIN);
    await assert.rejects(c.deleteConstraint("constraint:allergens", { owner: "tenant:r1" }), (err: unknown) =>
      err instanceof BrainError && err.status === status && err.code === code);
    assert.equal(calls.length, 1, code);
  }
});

test("the admin token stays out of the client's public state", async () => {
  const { inspect } = await import("node:util");
  const c = new BrainClient({ baseUrl: "http://127.0.0.1:8000", brain: "cafe", token: "t", adminToken: "secret-admin-xyz" });
  assert.equal("adminToken" in c.options, false);
  assert.doesNotMatch(JSON.stringify(c), /secret-admin-xyz/);
  assert.doesNotMatch(inspect(c, { depth: 5 }), /secret-admin-xyz/);
});

test("ids and owners in admin paths are encoded", async () => {
  const ok = { status: 200, body: {} };
  const { fetch, calls } = scripted(ok, ok);
  const { c } = client(fetch, ADMIN);
  await c.declareSynapse("a/b", "has part", "c?d", {});
  await c.deleteConstraint("x y", { owner: "usecase:café" });
  assert.equal(calls[0]!.url, "http://brain.test:8000/v1/brains/cafe/admin/facts/a%2Fb/synapses/has%20part/c%3Fd");
  assert.equal(calls[1]!.url, "http://brain.test:8000/v1/brains/cafe/admin/constraints/x%20y?owner=usecase%3Acaf%C3%A9");
});

test("query and suggest-by-query use the brain token and send the structured query spec", async () => {
  const ok = { status: 200, body: { select: "count", count: 2, total: 2 } };
  const sug = { status: 200, body: { suggestion: "visit:0001:s001", winner: null, ranked: [], vetoed: [] } };
  const adv = { status: 200, body: { id: "visit:0001", task: "task:mains" } };
  const { fetch, calls } = scripted(ok, sug, adv);
  const { c } = client(fetch, ADMIN);
  const spec = { start: { ids: ["brand:brunchit"] }, traverse: [{ rel: "belongs_to", direction: "in" as const, type: "branch" }], select: "count" as const };
  assert.deepEqual(await c.query(spec), ok.body);
  await c.suggest("visit:0001", "drink", { start: { ids: ["cake:carrot"] }, traverse: [{ rel: "pairs_with", type: "drink" }] }, { for: "cake:carrot" });
  await c.advance("visit:0001", { toTask: "task:mains" });
  assert.equal(calls[0]!.url, "http://brain.test:8000/v1/brains/cafe/query");
  assert.equal(calls[0]!.headers["authorization"], "Bearer t0k");
  assert.deepEqual(calls[0]!.body, spec);
  assert.equal(calls[1]!.url, "http://brain.test:8000/v1/brains/cafe/episodes/visit%3A0001/suggest");
  assert.deepEqual(calls[1]!.body, {
    need: "drink",
    query: { start: { ids: ["cake:carrot"] }, traverse: [{ rel: "pairs_with", type: "drink" }] },
    for: "cake:carrot",
  });
  assert.equal(calls[2]!.url, "http://brain.test:8000/v1/brains/cafe/episodes/visit%3A0001/advance");
  assert.deepEqual(calls[2]!.body, { to_task: "task:mains" });
});
