import { test } from 'node:test';
import assert from 'node:assert/strict';
import { validateSeed, previewSeed, importSeed } from '../seed.mjs';

const document = () => ({ schema_version: '1.0', facts: [{ id: 'topic:one', type: 'topic' }, { id: 'answer:one', type: 'answer' }], synapses: [{ src: 'topic:one', rel: 'answers', dst: 'answer:one', weight: 1 }], constraints: [], signals: [] });
const missing = async () => { throw Object.assign(new Error('missing'), { status: 404 }); };
const client = () => ({ fact: missing, constraint: missing, signals: async () => [], declareFact: async () => ({}), declareSynapse: async () => ({}) });

test('validates the entire document before reading or writing', async () => {
  let calls = 0;
  const api = { fact: () => { calls++; } };
  await assert.rejects(previewSeed(api, { ...document(), token: 'never-allowed' }), /additional properties/);
  assert.equal(calls, 0);
  assert.throws(() => validateSeed({ ...document(), facts: [...document().facts, document().facts[0]] }), /Duplicate/);
  assert.throws(() => validateSeed({ ...document(), signals: [{ id: 'learn', on: 'committed', relation: 'answers', delta: 1 }] }), /src/);
});

test('previews without writes, imports facts before edges, and reports partial failure', async () => {
  const api = client();
  const writes = [];
  api.declareFact = async id => { writes.push(id); return { id }; };
  api.declareSynapse = async () => { throw Object.assign(new Error('offline'), { status: 0, code: 'unreachable' }); };
  const preview = await previewSeed(api, document());
  assert.deepEqual(writes, []);
  assert.equal(preview.replacements, 0);
  const result = await importSeed(api, preview);
  assert.deepEqual(writes, ['topic:one', 'answer:one']);
  assert.equal(result.status, 'partial');
  assert.equal(result.completed.length, 2);
  assert.equal(result.failed.effect, 'unknown');
});

test('rejects dangling references and replacement without consent', async () => {
  await assert.rejects(previewSeed(client(), { ...document(), facts: [] }), /Missing ordinary fact/);
  const api = client();
  api.fact = async id => ({ id, type: id.split(':')[0], out: [] });
  const plan = await previewSeed(api, document());
  assert.equal(plan.replacements, 2);
  await assert.rejects(importSeed(api, plan), /approval/);
  assert.equal((await importSeed(api, plan, true)).status, 'complete');
});

test('normalizes rule IDs, rejects collisions, and warns on unenforced rules', async () => {
  const seed = { ...document(), constraints: [{ id: 'test', shape: 'required', owner: 'usecase:test' }] };
  assert.equal((await previewSeed(client(), seed)).warnings.length, 1);
  seed.constraints.push({ ...seed.constraints[0], id: 'constraint:test' });
  assert.throws(() => validateSeed(seed), /Duplicate/);
});

test('rejects per-request size, nesting and unsafe numeric values before any import', () => {
  const seed = document();
  seed.facts[0].props = { text: 'a'.repeat(65536) };
  assert.throws(() => validateSeed(seed), /64 KB/);
  seed.facts[0].props = { value: Infinity };
  assert.throws(() => validateSeed(seed), /unsafe number/);
  seed.facts[0].props = { value: Array.from({ length: 35 }).reduce(value => ({ nested: value }), {}) };
  assert.throws(() => validateSeed(seed), /nesting/);
});