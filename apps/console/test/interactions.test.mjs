import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, appendFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readJournal, readLearned } from '../interactions.mjs';
import { createApp, listen } from '../server.mjs';

const veto = { ts: 2, tool: 'brain_commit', episode: 'harness_task:0001', ok: false, ms: 0.1, args: { episode: 'harness_task:0001', item: 'area:infra' }, error: { code: 'vetoed', item: 'area:infra', reason: 'constraint:task-scope: ...' } };
const open = { ts: 1, tool: 'brain_open_episode', episode: 'harness_task:0001', ok: true, ms: 1, args: { kind: 'harness_task' }, result: { id: 'harness_task:0001' } };
const line = value => `${JSON.stringify(value)}\n`;

function brain() {
  const directory = mkdtempSync(join(tmpdir(), 'console-interactions-'));
  return { directory, done: () => rmSync(directory, { recursive: true, force: true }) };
}

test('the journal is read incrementally, holding back a partly written line', () => {
  const { directory, done } = brain();
  try {
    assert.deepEqual(readJournal(directory), { exists: false, entries: [], next: 0, reset: false, size: 0 });
    writeFileSync(join(directory, 'interactions.jsonl'), line(open) + JSON.stringify(veto).slice(0, 20));
    const first = readJournal(directory);
    assert.deepEqual(first.entries, [open]);
    appendFileSync(join(directory, 'interactions.jsonl'), JSON.stringify(veto).slice(20) + '\n');
    const second = readJournal(directory, first.next);
    assert.deepEqual(second.entries, [veto]);
    assert.equal(readJournal(directory, second.next).entries.length, 0);
    writeFileSync(join(directory, 'interactions.jsonl'), line(open)); // replaced by a shorter file
    const restarted = readJournal(directory, second.next);
    assert.equal(restarted.reset, true);
    assert.deepEqual(restarted.entries, [open]);
  } finally { done(); }
});

test('learned weights are read by the brain itself, read-only, with the weight it ranks with now', async () => {
  const { directory, done } = brain();
  try {
    const root = fileURLToPath(new URL('../../..', import.meta.url));
    const made = spawnSync('python3', ['-c', [
      'import sys', 'from neurons import open_brain, FACT', 'g = open_brain(sys.argv[1])',
      'g.add_node("area:apps", "area", FACT)', 'g.add_node("check:console-tests", "check", FACT)',
      'g.reinforce("area:apps", "verified_by", "check:console-tests", 0.5, episode="ep:1")'].join('\n'), directory],
      { cwd: root, encoding: 'utf8' });
    assert.equal(made.status, 0, made.stderr);
    const { learned, error } = await readLearned(directory);
    assert.equal(error, null);
    assert.deepEqual(learned.map(edge => [edge.src, edge.dst, edge.weight, edge.evidence]), [['area:apps', 'check:console-tests', 0.5, { '+': 1, '-': 0 }]]);
    assert.ok(edge(learned).effective > 0 && edge(learned).effective <= 0.5);
    const missing = await readLearned(directory, { python: 'no-such-python-for-this-test' });
    assert.deepEqual(missing.learned, []);
    assert.match(missing.error, /Learned weights unavailable/);
  } finally { done(); }
});
const edge = learned => learned[0];

test('the endpoint needs the console session and serves journal and weights read-only', async () => {
  const { directory, done } = brain();
  const server = await listen(createApp([], { interactionsBrain: directory }), 0);
  try {
    writeFileSync(join(directory, 'interactions.jsonl'), line(open) + line(veto));
    const base = `http://127.0.0.1:${server.address().port}`;
    assert.equal((await fetch(`${base}/api/interactions`)).status, 403);
    const { session } = await (await fetch(`${base}/api/bootstrap`)).json();
    const body = await (await fetch(`${base}/api/interactions?after=0`, { headers: { 'X-Console-Session': session } })).json();
    assert.equal(body.configured, true);
    assert.deepEqual(body.entries.map(entry => entry.error?.code ?? 'ok'), ['ok', 'vetoed']);
    assert.ok(body.next > 0);
    assert.deepEqual(body.learned, []);
    assert.equal(body.learned_error, null);
    assert.equal(body.hygiene.ok, true, 'the brain health report comes with the weights');
    assert.equal(body.hygiene.learning.settled, 0);
    const none = await listen(createApp([], {}), 0);
    try {
      const other = await (await fetch(`http://127.0.0.1:${none.address().port}/api/bootstrap`)).json();
      const off = await (await fetch(`http://127.0.0.1:${none.address().port}/api/interactions`, { headers: { 'X-Console-Session': other.session } })).json();
      assert.equal(off.configured, false);
    } finally { none.close(); }
  } finally { server.close(); done(); }
});
