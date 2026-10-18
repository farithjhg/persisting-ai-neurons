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

import { BrainClient, BrainError, type Candidate } from "../src/index.js";
import { ADMIN_SHAPES, SHAPES } from "./fixtures.js";

const here = dirname(fileURLToPath(import.meta.url)); // dist/test
const repo = resolve(here, "../../../..");
const python = process.env["PYTHON"] ?? "python3";
const TOKEN = "e2e-token-5d1b";
const ADMIN_TOKEN = "e2e-admin-token-7a2c";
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

before(async () => {
  dir = mkdtempSync(join(tmpdir(), "neurons-e2e-"));
  const env = { ...process.env, PYTHONPATH: repo, NEURONS_BRAIN_TOKEN: TOKEN, NEURONS_ADMIN_TOKEN: ADMIN_TOKEN };
  server = spawn(python, ["-m", "neurons.server", "--brain", dir, "--name", "cafe", "--port", "0"],
    { env, stdio: ["ignore", "pipe", "pipe"] });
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
}, { timeout: 30_000 });

after(async () => {
  try {
    if (server && server.exitCode === null) {
      const exited = new Promise<number | null>((ok) => server?.once("exit", ok));
      server.kill("SIGTERM");
      assert.equal(await exited, 0, `the server stops cleanly on SIGTERM: ${serverLog}`);
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}, { timeout: 30_000 });

const brain = () => new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, adminToken: ADMIN_TOKEN, timeoutMs: 5000 });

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

test("an unenforced kind is stored and says so; a tenant can't remove the use case's rule", async () => {
  const c = brain();
  const categories = await c.declareConstraint("constraint:categories", {
    shape: "membership", values: "subject.category", allowed: ["drink", "cake"], expect: "in", owner: "tenant:r1",
    on_fail: "drop",
  });
  assert.equal(categories.enforced, false);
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

test("without the right token nothing is served, and the brain token opens no admin route", async () => {
  const stranger = new BrainClient({ baseUrl, brain: "cafe", token: "not-the-token", adminToken: "nor-this", retries: 0 });
  for (const call of [() => stranger.health(), () => stranger.openEpisode("visit"), () => stranger.episodes(),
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
