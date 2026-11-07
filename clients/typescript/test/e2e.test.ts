// End to end: a real `python -m neurons.server` on an empty temporary brain, seeded through the admin API with the
// client itself (no Python seed script), then a visit driven through the client on what was declared.
import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import { BrainClient, BrainError, type Candidate, type KnowledgeEvent } from "../src/index.js";
import { ADMIN_SHAPES, SHAPES } from "./fixtures.js";

const here = dirname(fileURLToPath(import.meta.url)); // dist/test
const repo = resolve(here, "../../../..");
const python = process.env["PYTHON"] ?? "python3";
const TOKEN = "e2e-token-5d1b";
const ADMIN_TOKEN = "e2e-admin-token-7a2c";
const CONNECTOR_TOKEN = "e2e-connector-token-3e9f";
const VERIFIER_TOKEN = "e2e-verifier-token-6b1a";
const REPORT_KEY = "e2e-report-key-0123456789abcdef-0123456789";
const FACTS: Array<[string, string]> = [
  ["cafe:main", "cafe"], ["cake:carrot", "cake"], ["drink:flat_white", "drink"], ["drink:espresso", "drink"],
  ["drink:oat_latte", "drink"], ["ingredient:milk", "ingredient"], ["allergen:dairy", "allergen"],
];
const PRIORS: Array<[string, number]> = [["drink:flat_white", 1.0], ["drink:espresso", 0.7], ["drink:oat_latte", 0.6]];
const ON_FAIL = { suggest: "drop", act: "refuse_with_alternative", recheck: "cancel" } as const;

let dir = "";
let server: ChildProcess | undefined;
let baseUrl = "";
let serverLog = ""; // the tail of the server's stderr (one line per request), for failure messages
let DRINKS: Candidate[] = []; // built from the brain's own facts, not copied into the client

async function startServer() {
  const env = { ...process.env, PYTHONPATH: repo, NEURONS_BRAIN_TOKEN: TOKEN, NEURONS_ADMIN_TOKEN: ADMIN_TOKEN,
    NEURONS_CONNECTOR_TOKEN: CONNECTOR_TOKEN, NEURONS_VERIFIER_TOKEN: VERIFIER_TOKEN, NEURONS_REPORT_KEY: REPORT_KEY };
  const runner = "import sys, threading, signal\nfrom neurons.server import main\ndef stop():\n sys.stdin.readline()\n signal.raise_signal(signal.SIGTERM)\nthreading.Thread(target=stop, daemon=True).start()\nmain()";
  server = spawn(python, ["-u", "-c", runner, "--brain", dir, "--name", "cafe", "--port", "0"],
    { env, stdio: ["pipe", "pipe", "pipe"] });
  server.stderr?.on("data", (chunk: Buffer) => {
    serverLog = (serverLog + chunk.toString()).slice(-4000); // drained, so the server never blocks on logging
  });
  const stdout = server.stdout;
  assert.ok(stdout);
  const first = await new Promise<string>((ok, fail) => {
    const lines = createInterface({ input: stdout });
    lines.once("line", ok);
    server?.once("error", (err) => fail(new Error(`can't run ${python} (set PYTHON to a Python 3.10+ interpreter): ${err.message}`)));
    server?.once("exit", (code) => fail(new Error(`neurons.server exited with ${code}: ${serverLog}`)));
  });
  baseUrl = (JSON.parse(first) as { listening: string }).listening;
}

async function stopServer() {
  if (server && server.exitCode === null) {
    const exited = new Promise<number | null>((ok) => server?.once("exit", ok));
    server.stdin?.end("stop\n");
    assert.equal(await exited, 0, `the server stops cleanly through its SIGTERM handler: ${serverLog}`);
  }
}

before(async () => {
  dir = mkdtempSync(join(tmpdir(), "neurons-e2e-"));
  await startServer();
}, { timeout: 30_000 });

after(async () => {
  try {
    await stopServer();
  } finally {
    rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}, { timeout: 30_000 });

// Unsigned, as every existing client is: the brain token alone. Only the boundaries test adds a report key.
const brain = () => new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, adminToken: ADMIN_TOKEN, timeoutMs: 5000,
  connectorToken: CONNECTOR_TOKEN, verifierToken: VERIFIER_TOKEN });

async function withTemporaryBrain(action: () => Promise<void>) {
  const previousDir = dir;
  await stopServer();
  dir = mkdtempSync(join(tmpdir(), "neurons-knowledge-e2e-"));
  try {
    await startServer();
    await action();
  } finally {
    await stopServer();
    rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
    dir = previousDir;
    await startServer();
  }
}

test("trust: a source read makes a high-risk claim trusted with no human, and the state survives a restart", async () => withTemporaryBrain(async () => {
  const client = brain();
  await client.declareTrustKey("refund.amount", { fields: ["order"], risk: "high", connector: "orders",
    patterns: ["how much is my refund"], template: "Your refund is {answer} EUR." });
  assert.equal((await client.declareTrustKey("refund.amount", { fields: ["order"], risk: "high", connector: "orders",
    patterns: ["how much is my refund"], template: "Your refund is {answer} EUR." })).replayed, true);
  const captured = await client.captureTrust("refund.amount", { conditions: { order: "20261025000123" }, answer: 42,
    origin: "model", subject: "customer-1", eventId: "capture-1" });
  assert.equal(captured.state, "review");
  assert.deepEqual(captured.next, ["E2"]);
  const ask = { subject: "customer-2", question: "How much is my refund?", context: { order: "20261025000123" } };
  assert.equal((await client.answerTrust(ask)).decision, "miss");
  await assert.rejects(client.trustEvidence(captured.id, { kind: "E5", decision: "approve" }, { eventId: "review-1", subject: "ops" }),
    (error: unknown) => error instanceof BrainError && error.status === 403 && error.code === "forbidden");
  await assert.rejects(client.captureTrust("refund.amount", { conditions: { order: "1" }, answer: "mail alice@example.test",
    origin: "model", subject: "customer-1", eventId: "capture-2" }),
  (error: unknown) => error instanceof BrainError && error.status === 422 && error.code === "personal_data");
  // A source read is the connector's to give: the brain token is refused, the connector token is not.
  await assert.rejects(client.trustEvidence(captured.id, { kind: "E2", connector: "orders", value: 42 }, { eventId: "read-0", subject: "connector" }),
    (error: unknown) => error instanceof BrainError && error.status === 403 && error.code === "forbidden");
  const read = await client.connectorEvidence(captured.id, { kind: "E2", connector: "orders", value: 42 }, { eventId: "read-1", subject: "connector" });
  assert.equal(read.state, "trusted");
  assert.equal((await client.connectorEvidence(captured.id, { kind: "E2", connector: "orders", value: 42 }, { eventId: "read-1", subject: "connector" })).replayed, true);
  const answered = await client.answerTrust(ask);
  assert.equal(answered.decision, "trusted");
  assert.equal(answered.text, "Your refund is 42 EUR.");
  const before = await client.trustClaim(captured.id, { subject: "customer-2" });
  assert.equal(before.basis, "E2");
  assert.equal(before.evidence["E5"], undefined);
  await stopServer();
  await startServer();
  const after = brain();
  assert.deepEqual(await after.trustClaim(captured.id, { subject: "customer-2" }), before);
  assert.equal((await after.answerTrust(ask)).decision, "trusted");
  const stats = await after.trustStats();
  assert.deepEqual(stats.claims, { trusted: 1 });
  assert.deepEqual(stats.promotions, { E2: 1 });
}));

test("trust boundaries: grounding through the verifier, signed weight, and a hard constraint refuses an answer", async () => withTemporaryBrain(async () => {
  const client = brain();
  const signed = new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, timeoutMs: 5000, reportKey: REPORT_KEY });
  const unsigned = new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, timeoutMs: 5000 });
  await client.declareTrustKey("shipping.days", { fields: ["country"], risk: "low", connector: "carrier" });
  await client.groundTrustDocument("faq", { revision: "1", text: "| shipping.days | country=ES | 2 |" });
  await assert.rejects(client.captureTrust("shipping.days", { conditions: { country: "ES" }, answer: 2, origin: "model",
    subject: "customer-0", eventId: "c-0", weight: 1.0 }),
  (error: unknown) => error instanceof BrainError && error.status === 403 && error.code === "forbidden");
  const claim = await signed.captureTrust("shipping.days", { conditions: { country: "ES" }, answer: 2, origin: "model",
    subject: "customer-1", eventId: "c-1", weight: 1.0 });
  assert.equal((await client.trustEvidence(claim.id, { kind: "E4", outcome: "accept", weight: 0.25 },
    { eventId: "a-0", subject: "plain-1" })).accepted, true);
  const grounded = await client.verifierEvidence(claim.id, { kind: "E1", document: "faq", quote: "| shipping.days | country=ES | 2 |",
    conditions: { country: "ES" }, answer: 2 }, { eventId: "g-1", subject: "extractor" });
  assert.equal(grounded.accepted, true);
  const accept = { kind: "E4", outcome: "accept", weight: 1.0 } as const;
  assert.equal((await signed.trustEvidence(claim.id, accept, { eventId: "a-1", subject: "verified-1" })).accepted, true);
  await assert.rejects(unsigned.trustEvidence(claim.id, accept, { eventId: "a-2", subject: "verified-2" }),
    (error: unknown) => error instanceof BrainError && error.status === 403 && error.code === "forbidden");
  await assert.rejects(unsigned.connectorEvidence(claim.id, { kind: "E2", connector: "carrier", value: 2 }, { eventId: "r", subject: "c" }),
    TypeError);

  const cafe: Array<[string, string]> = [["drink:flat_white", "drink"], ["ingredient:milk", "ingredient"], ["allergen:dairy", "allergen"]];
  for (const [id, type] of cafe) {
    await client.declareFact(id, { type });
  }
  await client.declareSynapse("drink:flat_white", "contains", "ingredient:milk");
  await client.declareSynapse("ingredient:milk", "has_allergen", "allergen:dairy");
  await client.declareConstraint("constraint:allergens", { shape: "path", expect: "absent", paths: [["contains", "has_allergen"]],
    record: "declares_allergy", engine: "constraint/v1", owner: "usecase:cafe", on_fail: ON_FAIL });
  await client.declareTrustKey("drink.suggest", { fields: ["occasion"], risk: "high", connector: "menu",
    constraints: ["constraint:allergens"], item: "answer" });
  const drink = await client.captureTrust("drink.suggest", { conditions: { occasion: "cake" }, answer: "drink:flat_white",
    origin: "model", subject: "guest", eventId: "d-1" });
  assert.equal((await client.connectorEvidence(drink.id, { kind: "E2", connector: "menu", value: "drink:flat_white" },
    { eventId: "m-1", subject: "menu" })).state, "trusted");
  const visit = await client.openEpisode("visit", { subject: "guest" });
  await client.record(visit.id, "declares_allergy", { mentions: ["allergen:dairy"] });
  const refused = await client.answerTrust({ subject: "guest", key: "drink.suggest", context: { occasion: "cake" }, episode: visit.id });
  assert.equal(refused.decision, "refused");
  assert.equal(refused.claim, null);
  assert.deepEqual(refused.violations?.map((v) => v.constraint), ["constraint:allergens"]);
  const clarify = await client.answerTrust({ subject: "guest", key: "drink.suggest", context: { occasion: "cake" } });
  assert.deepEqual([clarify.decision, clarify.missing], ["clarify", ["episode"]]);
}));

test("knowledge acquisition, follow-up, refresh and restart preserve scoped evidence and replay", async () => withTemporaryBrain(async () => {
  let client = brain();
  const observedAt = Date.now() / 1000;
  const event: KnowledgeEvent = {
    event_id: "policy-1", source: { id: "returns-policy", revision: "1" }, observed_at: observedAt,
    claim: { key: "returns.policy", kind: "fact", value: { days: 30 }, match: { country: "ES" } },
  };
  let attempts = 0;
  const lossy = new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, sleep: async () => {}, fetch: async (url, init) => {
    const response = await fetch(url, init);
    if (++attempts === 1) { await response.text(); throw new Error("reply lost after server write"); }
    return response;
  } });
  const candidate = await lossy.observeKnowledge(event, { subject: "alice" });
  assert.equal(attempts, 2);
  assert.equal(candidate.state, "candidate");
  assert.equal(candidate.replayed, true);
  assert.equal((await client.resolveKnowledge({ key: "returns.policy", context: { country: "ES" } }, { subject: "alice" })).decision, "reason");
  await client.publishKnowledge(candidate.id, { validUntil: observedAt + 3600, scope: "tenant" });
  assert.equal((await client.publishKnowledge(candidate.id, { validUntil: observedAt + 3600, scope: "tenant" })).replayed, true);
  assert.equal((await client.resolveKnowledge({ key: "returns.policy" }, { subject: "alice" })).decision, "clarify");
  const episode = await client.openEpisode("support", { subject: "alice" });
  await client.record(episode.id, "knowledge_context", { data: { fields: { country: "ES", order_id: "order-alice" } } });
  const request = { key: "returns.policy", episode: episode.id };
  const initial = await client.resolveKnowledge(request, { subject: "alice" });
  assert.equal(initial.decision, "answer");
  assert.deepEqual(initial.answer, { days: 30 });
  assert.equal(initial.evidence[0]?.id, candidate.id);
  await assert.rejects(client.resolveKnowledge(request, { subject: "bob" }), (error: unknown) => error instanceof BrainError && error.code === "forbidden");
  const changed = structuredClone(event);
  changed.claim.value = { days: 999 };
  await assert.rejects(client.observeKnowledge(changed, { subject: "alice" }), (error: unknown) => error instanceof BrainError && error.code === "conflict");
  const procedure = await client.observeKnowledge({
    event_id: "order-procedure", source: { id: "connector-policy", revision: "1" }, observed_at: observedAt,
    claim: { key: "returns.order", kind: "procedure", value: null, refresh: { connector: "authorized_order", fields: ["order_id"] } },
  }, { subject: "curator" });
  await client.publishKnowledge(procedure.id, { validUntil: observedAt + 3600, scope: "tenant" });
  const orderRequest = { key: "returns.order", episode: episode.id };
  assert.equal((await client.resolveKnowledge(orderRequest, { subject: "alice" })).decision, "refresh");
  const order = await client.observeKnowledge({
    event_id: "order-result", source: { id: "orders", revision: "1" }, observed_at: observedAt,
    claim: { key: "returns.order", kind: "fact", match: { order_id: "order-alice" }, value: { delivered_at: observedAt - 864000 } },
  }, { subject: "alice" });
  await client.publishKnowledge(order.id, { validUntil: observedAt + 60 });
  assert.equal((await client.resolveKnowledge(orderRequest, { subject: "alice" })).decision, "answer");
  const hidden = await client.resolveKnowledge({ key: "returns.order", context: { order_id: "order-alice" }, candidate_ids: [order.id] }, { subject: "bob" });
  assert.equal(hidden.decision, "refresh");
  assert.deepEqual(hidden.evidence, []);
  await client.knowledgeFeedback("feedback-1", candidate.id, "accepted", { subject: "alice" });
  await stopServer();
  await startServer();
  client = brain();
  assert.deepEqual(await client.resolveKnowledge(request, { subject: "alice" }), initial);
  assert.equal((await client.resolveKnowledge(orderRequest, { subject: "alice" })).decision, "answer");
  assert.equal((await client.observeKnowledge(event, { subject: "alice" })).replayed, true);
  assert.equal((await client.knowledgeFeedback("feedback-1", candidate.id, "accepted", { subject: "alice" })).replayed, true);
  await client.revokeKnowledge(candidate.id);
  assert.equal((await client.revokeKnowledge(candidate.id)).replayed, true);
  assert.equal((await client.resolveKnowledge(request, { subject: "alice" })).decision, "reason");
  await client.revokeKnowledge(order.id);
  assert.equal((await client.resolveKnowledge(orderRequest, { subject: "alice" })).decision, "refresh");
  assert.ok(!serverLog.includes("order-alice"));
}));

test("the café is declared over HTTP: facts, synapses, the allergen rule and the signals", async () => {
  const c = brain();
  assert.deepEqual(await c.facts(), { facts: [], total: 0 }, "an empty brain");
  for (const [id, type] of FACTS) {
    const fact = await c.declareFact(id, { type, props: { name: id.split(":")[1] } });
    assert.deepEqual(Object.keys(fact).sort(), ADMIN_SHAPES.fact);
    assert.equal(fact.layer, "fact");
  }
  await c.declareSynapse("drink:flat_white", "contains", "ingredient:milk");
  await c.declareSynapse("ingredient:milk", "has_allergen", "allergen:dairy");
  for (const [drink, prior] of PRIORS) {
    const synapse = await c.declareSynapse("cake:carrot", "pairs_with", drink, { weight: prior, props: { by: "sommelier" } });
    assert.deepEqual(Object.keys(synapse).sort(), ADMIN_SHAPES.synapse);
    assert.equal(synapse.weight, prior);
  }
  const rule = await c.declareConstraint("constraint:allergens", {
    shape: "path", expect: "absent", paths: [["contains", "has_allergen"]], record: "declares_allergy",
    engine: "constraint/v1", owner: "usecase:cafe", on_fail: ON_FAIL,
  });
  assert.equal(rule.enforced, true);
  assert.deepEqual(rule.on_fail, ON_FAIL);
  assert.deepEqual(Object.keys(rule).sort(), ADMIN_SHAPES.constraint);
  assert.equal(rule.engine, "constraint/v1");
  await c.declareSignal("signal:pairs", { on: "accepted", relation: "pairs_with", delta: 0.5 });
  await c.declareSignal("signal:declined", { on: "rejected", relation: "pairs_with", delta: -0.3 });
  const ordered = await c.declareSignal("signal:ordered", { on: "committed", relation: "popular", delta: 0.1, src: "cafe:main" });
  assert.deepEqual(Object.keys(ordered).sort(), ADMIN_SHAPES.signal);

  const drinks = await c.facts({ type: "drink" });
  assert.deepEqual(drinks.facts.map((f) => f.id), ["drink:espresso", "drink:flat_white", "drink:oat_latte"]);
  assert.equal(drinks.total, 3);
  const carrot = await c.fact("cake:carrot");
  assert.deepEqual(Object.keys(carrot).sort(), ADMIN_SHAPES.factWithSynapses);
  assert.deepEqual(Object.keys(carrot.out[0] ?? {}).sort(), ADMIN_SHAPES.synapseOut);
  const milk = await c.fact("ingredient:milk");
  assert.deepEqual(milk.in.map((s) => s.src), ["drink:flat_white"]);
  assert.deepEqual(Object.keys(milk.in[0] ?? {}).sort(), ADMIN_SHAPES.synapseIn);
  // The candidates and their priors come from the brain's sommelier synapses: nothing is copied into the client.
  DRINKS = carrot.out.filter((s) => s.rel === "pairs_with").map((s) => ({ item: s.dst, prior: s.weight }));
  assert.deepEqual(DRINKS.map((d) => [d.item, d.prior]), PRIORS.map(([d, p]) => [d, p]).sort());
  assert.deepEqual((await c.constraints()).map((x) => [x.id, x.enforced]), [["constraint:allergens", true]]);
  assert.deepEqual((await c.signals()).map((x) => x.id), ["signal:declined", "signal:ordered", "signal:pairs"]);
});

test("membership is enforced; a tenant can't remove the use case's rule", async () => {
  const c = brain();
  const categories = await c.declareConstraint("constraint:categories", {
    shape: "membership", values: "subject.category", allowed: ["drink", "cake"], expect: "in", owner: "tenant:r1",
    on_fail: "drop",
  });
  assert.equal(categories.enforced, true);
  assert.deepEqual(categories["allowed"], ["drink", "cake"]);
  assert.deepEqual(Object.keys(categories).sort(), ADMIN_SHAPES.unenforced);
  const replaced = await c.declareConstraint("constraint:categories", {
    shape: "membership", values: "subject.category", allowed: ["drink"], expect: "in", owner: "tenant:r1",
  });
  assert.deepEqual(replaced["allowed"], ["drink"], "a tenant may replace its own rule");
  assert.equal("on_fail" in replaced, false, "a replacement drops what it doesn't carry");
  await assert.rejects(c.deleteConstraint("constraint:allergens", { owner: "tenant:r1" }), (err: unknown) =>
    err instanceof BrainError && err.status === 403 && err.code === "not_owner");
  const gone = await c.deleteConstraint("constraint:categories", { owner: "tenant:r1" });
  assert.deepEqual(Object.keys(gone).sort(), ADMIN_SHAPES.deleted);
  assert.equal(gone.existed, true);
  assert.equal((await c.deleteConstraint("constraint:categories", { owner: "tenant:r1" })).existed, false);
  assert.deepEqual((await c.constraints()).map((x) => x.id), ["constraint:allergens"]);
});

test("a visit end to end: a veto, a declined and a lapsed suggestion, a replayed commit, what it learned", async () => {
  const c = brain();
  assert.equal(DRINKS.length, 3, "the candidates were read from the brain");
  assert.deepEqual(await c.health(), { ok: true });
  const ep = await c.openEpisode("visit", { context: { table: "4" } });
  assert.equal(ep.status, "open");
  assert.deepEqual(ep.props, { table: "4" });

  await c.record(ep.id, "declares_allergy", { data: { text: "no dairy, please" }, mentions: ["allergen:dairy"] });
  const first = await c.suggest(ep.id, "drink", DRINKS, { for: "cake:carrot" });
  assert.equal(first.winner?.item, "drink:espresso");
  assert.equal(first.vetoed[0]?.item, "drink:flat_white");
  assert.match(first.vetoed[0]?.reason ?? "", /constraint:allergens/);

  await assert.rejects(c.commit(ep.id, "drink:flat_white"), (err: unknown) => {
    assert.ok(err instanceof BrainError);
    assert.equal(err.status, 409);
    assert.equal(err.code, "vetoed");
    assert.equal(err.item, "drink:flat_white");
    assert.match(err.reason ?? "", /allergen:dairy/);
    return true;
  });

  await c.record(ep.id, "declined"); // the guest doesn't want the espresso
  const second = await c.suggest(ep.id, "drink", DRINKS, { for: "cake:carrot" });
  assert.equal(second.winner?.item, "drink:oat_latte");
  const lapsed = await c.settle(ep.id, second.suggestion ?? "", "lapsed");
  assert.equal(lapsed.outcome, "lapsed");

  const ordered = await c.commit(ep.id, "drink:oat_latte", { idempotencyKey: "table-4-oat-latte" });
  const again = await c.commit(ep.id, "drink:oat_latte", { idempotencyKey: "table-4-oat-latte" });
  assert.equal(again.replayed, true);
  assert.deepEqual(again.commitment, ordered.commitment);
  const read = await c.episode(ep.id);
  assert.equal(read.commitments.length, 1, "the retried commit ordered once");
  // The live objects have exactly the fields the published types were checked against (test/fixtures.ts).
  assert.deepEqual(Object.keys(read).sort(), SHAPES.episode);
  assert.deepEqual(Object.keys(read.suggestions[0] ?? {}).sort(), SHAPES.suggestion);
  assert.deepEqual(Object.keys(read.commitments[0] ?? {}).sort(), SHAPES.commitment);
  assert.deepEqual(Object.keys(read.records[0] ?? {}).sort(), SHAPES.record);
  assert.deepEqual(Object.keys(second.ranked[0] ?? {}).sort(), SHAPES.ranked);
  assert.equal(typeof read.suggestions[0]?.score, "number");
  assert.equal(typeof read.suggestions[0]?.at, "number");

  const closed = await c.closeEpisode(ep.id, "paid");
  const taught = closed.learned.map((x) => `${x.src} -${x.relation}-> ${x.dst} ${x.delta}`).sort();
  assert.deepEqual(taught, [
    "cafe:main -popular-> drink:oat_latte 0.1",
    "cake:carrot -pairs_with-> drink:espresso -0.3",
  ]);
  assert.equal((await c.episode(ep.id)).status, "closed");

  const listed = await c.episodes({ status: "closed", props: { table: "4" } });
  assert.deepEqual(listed.map((e) => e.id), [ep.id]);
  const info = await c.brainInfo();
  assert.equal(info.brain, "cafe");
  assert.equal(info.open_episodes, 0);
});

test("without the right token nothing but health is served, and the brain token opens no admin route", async () => {
  const stranger = new BrainClient({ baseUrl, brain: "cafe", token: "not-the-token", adminToken: "nor-this", retries: 0 });
  assert.deepEqual(await stranger.health(), { ok: true });  // liveness needs no token
  for (const call of [() => stranger.brainInfo(), () => stranger.openEpisode("visit"), () => stranger.episodes(),
    () => stranger.facts(), () => stranger.declareFact("drink:tea", { type: "drink" })]) {
    await assert.rejects(call(), (err: unknown) => err instanceof BrainError && err.status === 401 &&
      err.code === "unauthorized");
  }
  const crossed = new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, adminToken: TOKEN, retries: 0 });
  await assert.rejects(crossed.facts(), (err: unknown) => err instanceof BrainError && err.status === 401);
  const bare = new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, retries: 0 });
  await assert.rejects(bare.facts(), (err: unknown) => err instanceof TypeError);
  const opened = (await brain().episodes()).length;
  assert.equal(opened, 1, "the stranger's open wrote nothing");
  assert.equal((await brain().facts({ type: "drink" })).total, 3, "the stranger's declare wrote nothing");
});
