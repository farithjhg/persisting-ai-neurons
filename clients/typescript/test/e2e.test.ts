// End to end: a real `python -m neurons.server` on a seeded temporary brain, driven through the client.
import assert from "node:assert/strict";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import { BrainClient, BrainError } from "../src/index.js";
import { SHAPES } from "./fixtures.js";

const here = dirname(fileURLToPath(import.meta.url)); // dist/test
const repo = resolve(here, "../../../..");
const python = process.env["PYTHON"] ?? "python3";
const TOKEN = "e2e-token-5d1b";
const DRINKS = [
  { item: "drink:flat_white", prior: 1.0 },
  { item: "drink:espresso", prior: 0.7 },
  { item: "drink:oat_latte", prior: 0.6 },
];

let dir = "";
let server: ChildProcess | undefined;
let baseUrl = "";

before(async () => {
  dir = mkdtempSync(join(tmpdir(), "neurons-e2e-"));
  const env = { ...process.env, PYTHONPATH: repo, NEURONS_BRAIN_TOKEN: TOKEN };
  const seed = join(repo, "clients/typescript/test/seed_cafe.py");
  const seeded = spawnSync(python, [seed, dir], { env, encoding: "utf8" });
  assert.equal(seeded.status, 0, seeded.stderr);
  server = spawn(python, ["-m", "neurons.server", "--brain", dir, "--name", "cafe", "--port", "0"],
    { env, stdio: ["ignore", "pipe", "pipe"] });
  const stdout = server.stdout;
  assert.ok(stdout);
  const first = await new Promise<string>((ok, fail) => {
    const lines = createInterface({ input: stdout });
    lines.once("line", ok);
    server?.once("exit", (code) => fail(new Error(`neurons.server exited with ${code}`)));
  });
  baseUrl = (JSON.parse(first) as { listening: string }).listening;
});

after(async () => {
  if (server && server.exitCode === null) {
    const exited = new Promise<number | null>((ok) => server?.once("exit", ok));
    server.kill("SIGTERM");
    assert.equal(await exited, 0, "the server stops cleanly on SIGTERM");
  }
  rmSync(dir, { recursive: true, force: true });
});

const brain = () => new BrainClient({ baseUrl, brain: "cafe", token: TOKEN, timeoutMs: 5000 });

test("a visit end to end: a veto, a declined and a lapsed suggestion, a replayed commit, what it learned", async () => {
  const c = brain();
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

test("without the right token nothing is served", async () => {
  const stranger = new BrainClient({ baseUrl, brain: "cafe", token: "not-the-token", retries: 0 });
  for (const call of [() => stranger.health(), () => stranger.openEpisode("visit"), () => stranger.episodes()]) {
    await assert.rejects(call(), (err: unknown) => err instanceof BrainError && err.status === 401 &&
      err.code === "unauthorized");
  }
  const opened = (await brain().episodes()).length;
  assert.equal(opened, 1, "the stranger's open wrote nothing");
});

test("the package ships only the compiled client and its README", () => {
  const packed = spawnSync("npm", ["pack", "--dry-run", "--json", "--ignore-scripts"],
    { cwd: resolve(here, "../.."), encoding: "utf8" });
  assert.equal(packed.status, 0, packed.stderr);
  const files = (JSON.parse(packed.stdout) as { files: { path: string }[] }[])[0]?.files.map((f) => f.path) ?? [];
  assert.ok(files.includes("dist/src/index.js") && files.includes("dist/src/index.d.ts"), files.join(", "));
  assert.deepEqual(files.filter((f) => !f.startsWith("dist/src/") && f !== "package.json" && f !== "README.md"), []);
});
