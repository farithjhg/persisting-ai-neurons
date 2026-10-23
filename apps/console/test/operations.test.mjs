import { test } from 'node:test';
import assert from 'node:assert/strict';
import { operations, prepareOperation, executeOperation } from '../operations.mjs';
import { assertSchema } from '../contracts.mjs';
import { fixture } from './support.mjs';

const base = '/v1/brains/{brain}';
export const operationId = (method, path) => operations.find(operation => operation.method === method && operation.path === path).id;
const connection = { id: 'test', brain: 'test', base_url: 'http://127.0.0.1:8001', token: 'private-brain', adminToken: 'private-admin' };

test('catalog matches all native operations and guards all writes, parameters and targets', () => {
  assert.equal(operations.length, 29);
  assert.equal(new Set(operations.map(item => item.id)).size, 29);
  for (const operation of operations.filter(item => item.method !== 'GET')) {
    const input = { operation_id: operation.id, path: Object.fromEntries(operation.parameters.filter(parameter => parameter.in === 'path' && parameter.name !== 'brain').map(parameter => [parameter.name, 'example'])) };
    assert.throws(() => prepareOperation(connection, input), /confirmation/);
    const ready = prepareOperation(connection, { ...input, confirm_write: true, confirm_replace: true, confirm_delete: true });
    assert.equal(ready.auth, operation.auth);
  }
  const read = operationId('GET', `${base}/admin/facts/{id}`);
  assert.throws(() => prepareOperation(connection, { operation_id: read, path: { id: '..' } }), /non-traversing/);
  assert.throws(() => prepareOperation(connection, { operation_id: read, path: { id: 'x', brain: 'other' } }), /Unknown path/);
  assert.throws(() => prepareOperation(connection, { operation_id: read, path: { id: 'x' }, query: { url: 'https://other' } }), /Unknown query/);
  assert.throws(() => prepareOperation(connection, { operation_id: 'https://other' }), /Unknown operation/);
});

test('executor preserves native error bodies, uses one attempt and never returns auth headers', async () => {
  let attempts = 0;
  const result = await executeOperation(connection, { operation_id: operationId('POST', `${base}/episodes`), body: {}, confirm_write: true }, async (url, options) => {
    attempts++;
    assert.equal(options.headers.Authorization, 'Bearer private-brain');
    return new Response(JSON.stringify({ code: 'bad_request', error: 'missing kind' }), { status: 400 });
  });
  assert.equal(attempts, 1);
  assert.equal(result.response.status, 400);
  assert.equal(result.response.body.code, 'bad_request');
  assert.equal(result.effect, 'rejected');
  assert.ok(!JSON.stringify(result).includes('private-brain'));
  assertSchema('Execution', result);
  const unknown = await executeOperation(connection, { operation_id: operationId('POST', `${base}/episodes`), body: { kind: 'test' }, confirm_write: true }, async () => { throw new Error('private-admin'); });
  assert.equal(unknown.response.status, 0);
  assert.equal(unknown.effect, 'unknown');
  assert.ok(!JSON.stringify(unknown).includes('private-admin'));
});

test('all 29 operations execute against a temporary Brain including replay, veto, CRUD and errors', { timeout: 60000 }, async () => {
  const lab = await fixture();
  const covered = new Set();
  try {
    const catalog = await lab.request('/api/operations');
    assertSchema('OperationCatalog', catalog.body);
    const execute = async (method, path, options = {}, expected = 200) => {
      const id = operationId(method, path);
      const result = await lab.request('/api/brains/test/execute', { operation_id: id, confirm_write: true, confirm_replace: true, confirm_delete: true, ...options });
      assert.equal(result.status, 200, JSON.stringify(result.body));
      assertSchema('Execution', result.body);
      assert.equal(result.body.response.status, expected, JSON.stringify(result.body));
      covered.add(id);
      return result.body.response.body;
    };
    await execute('GET', '/v1/health');
    await execute('GET', '/v1/health', { auth: 'none' }, 401);
    await execute('GET', base);
    const factPath = `${base}/admin/facts/{id}`;
    for (const id of ['source:one', 'choice:one', 'context:blocked', 'disposable:one']) await execute('PUT', factPath, { path: { id }, body: { type: id.split(':')[0], props: { name: id } } }, 201);
    await execute('PUT', factPath, { path: { id: 'disposable:one' }, body: { type: 'disposable', props: { name: 'Replaced' } } });
    await execute('GET', `${base}/admin/facts`, { query: { type: 'source', limit: 10 } });
    await execute('GET', factPath, { path: { id: 'source:one' } });
    const edgePath = `${base}/admin/facts/{src}/synapses/{rel}/{dst}`;
    await execute('PUT', edgePath, { path: { src: 'source:one', rel: 'recommends', dst: 'choice:one' }, body: { weight: 0.5 } }, 201);
    await execute('PUT', edgePath, { path: { src: 'choice:one', rel: 'blocked_by', dst: 'context:blocked' }, body: {} }, 201);
    const constraintPath = `${base}/admin/constraints/{id}`;
    await execute('PUT', constraintPath, { path: { id: 'constraint:test' }, body: { shape: 'path', expect: 'absent', paths: [['blocked_by']], record: 'context', owner: 'usecase:test' } }, 201);
    await execute('GET', `${base}/admin/constraints`);
    await execute('GET', constraintPath, { path: { id: 'constraint:test' } });
    const signalPath = `${base}/admin/signals/{id}`;
    await execute('PUT', signalPath, { path: { id: 'signal:test' }, body: { on: 'accepted', relation: 'recommends', delta: 0.2 } }, 201);
    await execute('GET', `${base}/admin/signals`);
    const opened = await execute('POST', `${base}/episodes`, { body: { kind: 'explorer', context: { purpose: 'test' } } }, 201);
    const episode = opened.id;
    await execute('GET', `${base}/episodes`, { query: { status: 'open', kind: 'explorer', 'props.purpose': 'test' } });
    await execute('GET', `${base}/episodes/{episode}`, { path: { episode } });
    const recordInput = { path: { episode }, body: { kind: 'question', mentions: ['source:one'] }, idempotency_key: 'same-record' };
    await execute('POST', `${base}/episodes/{episode}/record`, recordInput);
    assert.equal((await execute('POST', `${base}/episodes/{episode}/record`, recordInput)).replayed, true);
    const suggested = await execute('POST', `${base}/episodes/{episode}/suggest`, { path: { episode }, body: { need: 'choice', for: 'source:one', candidates: [{ item: 'choice:one', prior: 0.5 }] } });
    await execute('POST', `${base}/episodes/{episode}/suggestions/{suggestion}`, { path: { episode, suggestion: suggested.suggestion }, body: { outcome: 'accepted' }, idempotency_key: 'settle' });
    const committed = await execute('POST', `${base}/episodes/{episode}/commit`, { path: { episode }, body: { item: 'choice:one', qty: 1 }, idempotency_key: 'commit' });
    await execute('POST', `${base}/episodes/{episode}/commitments/{commitment}/withdraw`, { path: { episode, commitment: committed.commitment.id }, body: {} });
    const closed = await execute('POST', `${base}/episodes/{episode}/close`, { path: { episode }, body: { outcome: 'done' }, idempotency_key: 'close' });
    assert.equal(closed.learned[0].delta, 0.2);
    assert.equal((await execute('POST', `${base}/episodes/{episode}/close`, { path: { episode }, body: { outcome: 'done' }, idempotency_key: 'close' })).replayed, true);
    const guarded = await execute('POST', `${base}/episodes`, { body: { kind: 'guarded' } }, 201);
    await execute('POST', `${base}/episodes/{episode}/record`, { path: { episode: guarded.id }, body: { kind: 'context', mentions: ['context:blocked'] } });
    await execute('POST', `${base}/episodes/{episode}/commit`, { path: { episode: guarded.id }, body: { item: 'choice:one' } }, 409);
    await execute('POST', `${base}/episodes`, { raw_body: '{ invalid' }, 400);
    await execute('GET', factPath, { path: { id: 'not-present' } }, 404);
    await execute('DELETE', edgePath, { path: { src: 'source:one', rel: 'recommends', dst: 'choice:one' } });
    await execute('DELETE', constraintPath, { path: { id: 'constraint:test' }, query: { owner: 'usecase:test' } });
    await execute('DELETE', signalPath, { path: { id: 'signal:test' } });
    await execute('DELETE', factPath, { path: { id: 'disposable:one' }, query: { cascade: true } });
    const event = { event_id: 'explorer-evidence', source: { id: 'test:policy', revision: '1' }, observed_at: Date.now() / 1000, claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 } } };
    const observed = await execute('POST', `${base}/knowledge/observe`, { body: { event, subject: 'alice' } });
    assertSchema('KnowledgeCandidate', observed);
    const resolveBody = { request: { key: 'returns.policy' }, subject: 'alice' };
    assert.equal((await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody })).decision, 'reason');
    const published = await execute('POST', `${base}/admin/knowledge/publish`, { body: { id: observed.id, valid_until: Date.now() / 1000 + 300 } });
    assertSchema('KnowledgePublished', published);
    const answer = await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody });
    assertSchema('KnowledgeResolution', answer);
    assert.equal(answer.answer.days, 30);
    const feedback = await execute('POST', `${base}/knowledge/feedback`, { body: { event_id: 'explorer-feedback', id: observed.id, subject: 'alice', outcome: 'accepted' } });
    assertSchema('KnowledgeFeedback', feedback);
    assertSchema('KnowledgeRevoked', await execute('POST', `${base}/admin/knowledge/revoke`, { body: { id: observed.id } }));
    assert.equal((await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody })).decision, 'reason');
    await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody, idempotency_key: 'unsupported' }, 400);
    assert.equal(covered.size, 29);
    const blocked = await lab.request('/api/brains/test/execute', { operation_id: operationId('PUT', factPath), path: { id: 'must-not-exist' }, body: { type: 'fact' }, confirm_write: true });
    assert.equal(blocked.status, 409);
    await assert.rejects(lab.client.fact('must-not-exist'), error => error.status === 404);
  } finally { await lab.close(); }
});