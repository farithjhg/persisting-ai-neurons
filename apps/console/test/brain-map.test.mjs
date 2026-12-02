import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readBrainMap } from '../brain-map.mjs';
import { createApp, listen } from '../server.mjs';

const root = fileURLToPath(new URL('../../..', import.meta.url));
function brain() {
  const directory = mkdtempSync(join(tmpdir(), 'console-brain-map-'));
  const made = spawnSync('python3', ['-c', [
    'import sys', 'from neurons import open_brain, FACT', 'g = open_brain(sys.argv[1])',
    'g.add_node("area:apps", "area", FACT)', 'g.add_node("check:console-tests", "check", FACT)',
    'g.add_edge("area:apps", "verified_by", "check:console-tests", FACT, weight=0.3)',
    'g.reinforce("area:apps", "verified_by", "check:console-tests", 0.5, episode="ep:1")'].join('\n'), directory], { cwd: root, encoding: 'utf8' });
  assert.equal(made.status, 0, made.stderr);
  return { directory, done: () => rmSync(directory, { recursive: true, force: true }) };
}

test('the map is read by the brain itself: neurons, prior and learned synapses', async () => {
  const { directory, done } = brain();
  try {
    const { map, error } = await readBrainMap(directory);
    assert.equal(error, null);
    assert.deepEqual(map.nodes.map(node => node.id).sort(), ['area:apps', 'check:console-tests']);
    assert.deepEqual(map.edges.map(edge => edge.layer).sort(), ['fact', 'learned']);
    assert.ok(map.edges.find(edge => edge.layer === 'learned').effective > 0);
    const missing = await readBrainMap(directory, { python: 'no-such-python-for-this-test' });
    assert.equal(missing.map, null);
    assert.match(missing.error, /Brain map unavailable/);
  } finally { done(); }
});

test('the brain map endpoint needs the console session and is off without a local brain', async () => {
  const { directory, done } = brain();
  const server = await listen(createApp([], { interactionsBrain: directory }), 0);
  const none = await listen(createApp([], {}), 0);
  try {
    const base = `http://127.0.0.1:${server.address().port}`;
    assert.equal((await fetch(`${base}/api/brain-map`)).status, 403);
    const { session } = await (await fetch(`${base}/api/bootstrap`)).json();
    const body = await (await fetch(`${base}/api/brain-map`, { headers: { 'X-Console-Session': session } })).json();
    assert.equal(body.configured, true);
    assert.equal(body.map.stats.neurons, 2);
    const other = `http://127.0.0.1:${none.address().port}`;
    const { session: second } = await (await fetch(`${other}/api/bootstrap`)).json();
    assert.deepEqual(await (await fetch(`${other}/api/brain-map`, { headers: { 'X-Console-Session': second } })).json(), { configured: false, map: null });
  } finally { server.close(); none.close(); done(); }
});
