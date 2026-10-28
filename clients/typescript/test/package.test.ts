// What `npm pack` ships: the compiled client, its types and its README; no sources, tests or fixtures.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url)); // dist/test

test("the package ships only the compiled client and its README", () => {
  const npmCli = process.env["npm_execpath"];
  assert.ok(npmCli, "run through npm test so npm_execpath identifies the npm CLI");
  const packed = spawnSync(process.execPath, [npmCli, "pack", "--dry-run", "--json", "--ignore-scripts"],
    { cwd: resolve(here, "../.."), encoding: "utf8" });
  assert.equal(packed.status, 0, packed.stderr);
  const files = (JSON.parse(packed.stdout) as { files: { path: string }[] }[])[0]?.files.map((f) => f.path) ?? [];
  assert.ok(files.includes("dist/src/index.js") && files.includes("dist/src/index.d.ts"), files.join(", "));
  assert.deepEqual(files.filter((f) => !f.startsWith("dist/src/") && f !== "package.json" && f !== "README.md"), []);
});
