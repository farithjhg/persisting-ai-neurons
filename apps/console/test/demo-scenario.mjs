import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { fixture } from './support.mjs';
import { operations } from '../operations.mjs';

export async function captureDemo() {
  const lab = await fixture();
  const base = '/v1/brains/{brain}';
  const steps = [];
  const neurons = [];
  const synapses = [];
  let trace = [];
  let episode;
  let ranking = null;
  let learned = [];
  const call = async (method, path, options = {}) => {
    const operation = operations.find(entry => entry.method === method && entry.path === path);
    const result = await lab.request('/api/brains/test/execute', {
      operation_id: operation.id, confirm_write: true, confirm_replace: true, confirm_delete: true, ...options,
    });
    assert.equal(result.status, 200);
    const execution = result.body;
    assert.ok(execution.response.status >= 200 && execution.response.status < 300, JSON.stringify(execution.response));
    trace.push({ method, path: execution.request.path, input: options.body ?? null, status: execution.response.status, output: execution.response.body });
    if (method === 'PUT' && path === `${base}/admin/facts/{id}`) neurons.push({ id: options.path.id, ...options.body });
    if (method === 'PUT' && path === `${base}/admin/facts/{src}/synapses/{rel}/{dst}`) synapses.push({ ...options.path, ...options.body });
    if (method === 'PUT' && path === `${base}/admin/constraints/{id}`) neurons.push({ id: options.path.id, type: 'constraint', props: options.body });
    if (method === 'PUT' && path === `${base}/admin/signals/{id}`) neurons.push({ id: options.path.id, type: 'signal', props: options.body });
    return execution.response.body;
  };
  const snapshot = async id => {
    const status = await call('GET', base);
    const stored = episode ? await call('GET', `${base}/episodes/{episode}`, { path: { episode } }) : null;
    steps.push(structuredClone({ id, status, episode: stored, ranking, learned, graph: { neurons, synapses }, trace }));
    trace = [];
  };
  const candidates = [{ item: 'solution:restart', prior: 0.5 }, { item: 'solution:rebuild', prior: 0.6 }];
  const suggest = () => call('POST', `${base}/episodes/{episode}/suggest`, { path: { episode }, body: { need: 'solution', for: 'issue:sync', candidates } });
  try {
    await snapshot('architecture');
    for (const [id, type, name] of [
      ['issue:sync', 'issue', 'Slow synchronization'],
      ['solution:restart', 'solution', 'Restart the app'],
      ['solution:rebuild', 'solution', 'Rebuild cloud cache'],
      ['context:offline', 'environment', 'Offline connection'],
    ]) await call('PUT', `${base}/admin/facts/{id}`, { path: { id }, body: { type, props: { name } } });
    await snapshot('neurons');
    for (const candidate of candidates) await call('PUT', `${base}/admin/facts/{src}/synapses/{rel}/{dst}`, {
      path: { src: 'issue:sync', rel: 'helps_with', dst: candidate.item }, body: { weight: candidate.prior },
    });
    await call('PUT', `${base}/admin/facts/{src}/synapses/{rel}/{dst}`, {
      path: { src: 'solution:rebuild', rel: 'blocked_by', dst: 'context:offline' }, body: {},
    });
    await snapshot('connections');
    await call('PUT', `${base}/admin/constraints/{id}`, { path: { id: 'constraint:offline' }, body: { shape: 'path', expect: 'absent', paths: [['blocked_by']], record: 'environment', owner: 'usecase:demo' } });
    await call('PUT', `${base}/admin/signals/{id}`, { path: { id: 'signal:accepted' }, body: { on: 'accepted', relation: 'helps_with', delta: 0.2 } });
    const original = await call('GET', `${base}/admin/facts/{id}`, { path: { id: 'issue:sync' } });
    await snapshot('knowledge');
    episode = (await call('POST', `${base}/episodes`, { body: { kind: 'demo', context: { question: 'Synchronization is slow. What can I try?' } } })).id;
    await snapshot('request');
    await call('POST', `${base}/episodes/{episode}/record`, { path: { episode }, body: { kind: 'question', mentions: ['issue:sync'] } });
    await snapshot('episode');
    ranking = await suggest();
    assert.equal(ranking.winner.item, 'solution:rebuild');
    await snapshot('ranking');
    await call('POST', `${base}/episodes/{episode}/record`, { path: { episode }, body: { kind: 'environment', mentions: ['context:offline'] } });
    ranking = await suggest();
    assert.equal(ranking.winner.item, 'solution:restart');
    assert.ok(ranking.vetoed.some(entry => entry.item === 'solution:rebuild'));
    await snapshot('constraint');
    await call('POST', `${base}/episodes/{episode}/suggestions/{suggestion}`, { path: { episode, suggestion: ranking.suggestion }, body: { outcome: 'accepted' } });
    await snapshot('feedback');
    const closed = await call('POST', `${base}/episodes/{episode}/close`, { path: { episode }, body: { outcome: 'done' } });
    learned = closed.learned;
    assert.equal(learned.length, 1);
    assert.equal(learned[0].delta, 0.2);
    await snapshot('learning');
    episode = (await call('POST', `${base}/episodes`, { body: { kind: 'demo', context: { question: 'Synchronization is slow. What can I try?', session: 'new' } } })).id;
    await call('POST', `${base}/episodes/{episode}/record`, { path: { episode }, body: { kind: 'question', mentions: ['issue:sync'] } });
    ranking = await suggest();
    assert.equal(ranking.winner.item, 'solution:restart');
    assert.equal(ranking.vetoed.length, 0);
    assert.equal(ranking.ranked.find(entry => entry.item === 'solution:restart').learned, 0.2);
    const unchanged = await call('GET', `${base}/admin/facts/{id}`, { path: { id: 'issue:sync' } });
    assert.deepEqual(unchanged, original);
    await snapshot('new-session');
    return { schema_version: '2.0', mode: 'recorded', captured_at: new Date().toISOString(), scenario: 'Support / slow synchronization', steps };
  } finally { await lab.close(); }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const recording = await captureDemo();
  await writeFile(new URL('../public/examples/demo.recording.json', import.meta.url), `${JSON.stringify(recording, null, 2)}\n`);
  console.log(`Captured ${recording.steps.length} verified steps from an isolated Brain.`);
}