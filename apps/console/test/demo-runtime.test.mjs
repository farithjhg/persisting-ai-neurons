import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { createDemoRuntime } from '../demo-runtime.mjs';
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { existsSync } from 'node:fs';
import { fixture, fakeDemoModel } from './support.mjs';
import { createApp, listen } from '../server.mjs';
import { defaultProfile } from '../chat.mjs';

test('all demo mutation routes and configured aliases share the held lifecycle lock', async () => {
  const lab = await fixture();
  let server;
  let release;
  let held;
  try {
    const connection = { ...lab.bootstrap.brains[0], base_url: lab.bootstrap.brains[0].base_url.replace('127.0.0.1', 'localhost'), id: 'alias', token: lab.token, adminToken: lab.adminToken };
    const demo = { ...connection, base_url: lab.bootstrap.brains[0].base_url, id: 'support-demo' };
    let entered;
    const started = new Promise(resolve => { entered = resolve; });
    const barrier = new Promise(resolve => { release = resolve; });
    const demoRuntime = { connection: demo, connections: [demo], connectionFor: () => demo, async restart() { entered(); await barrier; return demo; } };
    server = await listen(createApp([connection], { demoRuntime, demoModel: fakeDemoModel }), 0);
    const url = `http://127.0.0.1:${server.address().port}`;
    const bootstrap = await (await fetch(`${url}/api/bootstrap`)).json();
    const post = async (path, body) => {
      const response = await fetch(`${url}${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Console-Session': bootstrap.session }, body: JSON.stringify(body) });
      return { status: response.status, body: await response.json() };
    };
    const seed = { schema_version: '1.0', facts: [{ id: 'probe', type: 'issue', props: { name: 'probe' } }], synapses: [], constraints: [], signals: [] };
    const preview = await post('/api/brains/live-demo/seed/preview', { seed });
    assert.equal(preview.status, 200);
    const conversation = await post('/api/conversations', { brain_id: 'alias', profile: defaultProfile });
    assert.equal(conversation.status, 201);
    held = post('/api/reuse/restart', { brain_id: 'support-demo', confirm: true });
    await started;
    assert.equal((await post('/api/brains/live-demo/seed/import', { preview_id: preview.body.id, allow_replace: false })).status, 409);
    assert.equal((await post('/api/brains/alias/seed/preview', { seed })).status, 409);
    assert.equal((await post(`/api/conversations/${conversation.body.id}/messages`, { message: 'probe', records: [] })).status, 409);
    assert.equal((await post(`/api/conversations/${conversation.body.id}/turns/missing/feedback`, { outcome: 'accepted' })).status, 409);
    assert.equal((await post('/api/conversations', { brain_id: 'alias', profile: defaultProfile })).status, 409);
    assert.equal((await post('/api/demo/conversations', { brain_id: 'support-demo' })).status, 409);
    assert.equal((await lab.client.facts({ limit: 1000 })).total, 0);
  } finally {
    release?.();
    if (held) await held;
    if (server) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
    await lab.close();
  }
});

function controlledProcesses() {
  const children = [];
  return { children, spawnProcess(_executable, args) {
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.stdin = new PassThrough();
    child.exitCode = null;
    child.signalCode = null;
    child.directory = args[args.indexOf('--brain') + 1];
    child.finish = (code = 0) => { if (child.exitCode === null) { child.exitCode = code; child.emit('exit', code); } };
    child.kill = () => { if (!child.ignoreStop) child.finish(1); return true; };
    child.stdin.on('data', () => { if (!child.ignoreStop) child.finish(child.stopCode ?? 0); });
    children.push(child);
    queueMicrotask(() => {
      if (child.startupStderr) child.stderr.write(child.startupStderr);
      if (child.earlyExit) return child.finish(1);
      if (!child.silentStartup) child.stdout.write(child.invalidStartup ? 'invalid\n' : `${JSON.stringify({ listening: `http://127.0.0.1:${18000 + children.length}` })}\n`);
    });
    return child;
  } };
}

test('startup failures retain bounded safe diagnostics and clean up every child', async () => {
  for (const mode of ['timeout', 'invalid', 'exit']) {
    const controlled = controlledProcesses();
    await assert.rejects(createDemoRuntime({ spawnProcess: (...args) => {
      const child = controlled.spawnProcess(...args);
      child.silentStartup = mode === 'timeout';
      child.invalidStartup = mode === 'invalid';
      child.earlyExit = mode === 'exit';
      child.startupStderr = `ModuleNotFoundError: private-source ${args[2].env.NEURONS_BRAIN_TOKEN} ${args[2].env.NEURONS_ADMIN_TOKEN}\n`;
      return child;
    }, startupTimeout: 30, exitTimeout: 20 }), error => {
      assert.equal(error.startup.reason, mode);
      assert.equal(error.startup.timeout_ms, 30);
      assert.ok(error.startup.elapsed_ms >= 0);
      assert.ok(error.startup.stderr_bytes > 0);
      assert.equal(error.startup.stderr_kind, 'ModuleNotFoundError');
      assert.equal(error.startup.stdout_bytes > 0, mode === 'invalid');
      assert.equal(JSON.stringify(error).includes('private-source'), false);
      assert.ok(error.message.includes('stderr_bytes'));
      return true;
    });
    assert.ok(controlled.children.every(child => child.exitCode !== null));
    assert.ok(controlled.children.every(child => !existsSync(child.directory)));
  }
});

test('configured aliases retain logical identity and current routing across native restart and reset', async () => {
  const runtime = await createDemoRuntime();
  let server;
  try {
    const initial = runtime.connectionFor('support-demo');
    const connections = [{ ...initial, id: 'numeric' }, { ...initial, id: 'named', base_url: initial.base_url.replace('127.0.0.1', 'localhost') }];
    server = await listen(createApp(connections, { demoRuntime: runtime }), 0);
    const url = `http://127.0.0.1:${server.address().port}`;
    const bootstrap = await (await fetch(`${url}/api/bootstrap`)).json();
    const request = async (path, body) => {
      const response = await fetch(`${url}${path}`, { method: body === undefined ? 'GET' : 'POST', headers: { 'Content-Type': 'application/json', 'X-Console-Session': bootstrap.session }, body: body === undefined ? undefined : JSON.stringify(body) });
      return { status: response.status, body: await response.json() };
    };
    const conversations = [];
    for (const brain_id of ['numeric', 'named']) conversations.push((await request('/api/conversations', { brain_id, profile: defaultProfile })).body);
    assert.equal((await request('/api/reuse/restart', { brain_id: 'support-demo', confirm: true })).status, 200);
    for (const alias of ['numeric', 'named']) assert.equal((await request(`/api/brains/${alias}/status`)).status, 200);
    const refreshed = (await request('/api/bootstrap')).body;
    assert.ok(refreshed.brains.every(brain => brain.base_url === runtime.connectionFor('support-demo').base_url));
    const namedReset = await request('/api/reuse/reset', { brain_id: 'named', confirm: true });
    assert.equal(namedReset.status, 200, JSON.stringify(namedReset.body));
    for (const conversation of conversations) assert.equal((await request(`/api/conversations/${conversation.id}`)).status, 404);
    assert.equal((await request('/api/brains/numeric/status')).status, 200);
    const numericReset = await request('/api/reuse/reset', { brain_id: 'numeric', confirm: true });
    assert.equal(numericReset.status, 200, JSON.stringify(numericReset.body));
  } finally {
    if (server) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
    await runtime.close();
  }
});

test('failed-start children remain owned and block reopening their directory until confirmed stopped', async () => {
  const controlled = controlledProcesses();
  const runtime = await createDemoRuntime({ spawnProcess: (...args) => {
    const child = controlled.spawnProcess(...args);
    if (controlled.children.length === 3) { child.invalidStartup = true; child.ignoreStop = true; }
    return child;
  }, exitTimeout: 20, startupTimeout: 100 });
  try {
    await assert.rejects(runtime.restart('support-demo'), /invalid startup/);
    const failed = controlled.children[2];
    assert.equal(failed.exitCode, null);
    await assert.rejects(runtime.restart('support-demo'), /exit could not be confirmed/);
    assert.equal(controlled.children.length, 3);
    assert.equal(existsSync(failed.directory), true);
    failed.finish();
    await runtime.restart('support-demo');
    assert.equal(controlled.children[3].directory, failed.directory);
  } finally {
    controlled.children.forEach(child => child.finish());
    await runtime.close();
  }
  assert.ok(controlled.children.every(child => !existsSync(child.directory)));
});

test('failed old-process shutdown cannot publish an empty reset replacement or lose resource ownership', async () => {
  const controlled = controlledProcesses();
  const runtime = await createDemoRuntime({ spawnProcess: controlled.spawnProcess, exitTimeout: 20, startupTimeout: 100 });
  try {
    controlled.children[0].stopCode = 1;
    await assert.rejects(runtime.reset('support-demo'), /did not shut down cleanly/);
    assert.equal(controlled.children.length, 2);
    assert.throws(() => runtime.connectionFor('support-demo'), /stopped/);
    await runtime.restart('support-demo');
    assert.equal(controlled.children[2].directory, controlled.children[0].directory);
  } finally { await runtime.close(); }
  assert.ok(controlled.children.every(child => !existsSync(child.directory)));
});

test('interactive Brain runtime starts two isolated Brain Servers on loopback and reset replaces the requested Brain', { timeout: 30000 }, async () => {
  const runtime = await createDemoRuntime();
  try {
    assert.equal(runtime.connections.length, 2);
    const support = runtime.connectionFor('support-demo');
    const waiter = runtime.connectionFor('waiter-demo');
    assert.notEqual(support.base_url, waiter.base_url);
    assert.equal(support.brain, 'interactive-demo');
    assert.equal(waiter.brain, 'waiter-demo');

    const firstClient = new BrainClient({ baseUrl: support.base_url, brain: support.brain, token: support.token, adminToken: support.adminToken, retries: 0 });
    assert.equal(new URL(support.base_url).hostname, '127.0.0.1');
    assert.equal((await firstClient.facts({ limit: 1000 })).total, 0);

    const waiterClient = new BrainClient({ baseUrl: waiter.base_url, brain: waiter.brain, token: waiter.token, adminToken: waiter.adminToken, retries: 0 });
    assert.equal((await waiterClient.facts({ limit: 1000 })).total, 0);

    const now = Date.now() / 1000;
    const candidate = await firstClient.observeKnowledge({ event_id: 'restart-policy', source: { id: 'policy', revision: '1' }, observed_at: now,
      claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 }, requires: ['country'] } }, { subject: 'demo:alice' });
    await firstClient.publishKnowledge(candidate.id, { validUntil: now + 3600 });
    const episode = await firstClient.openEpisode('reuse-session', { subject: 'demo:alice' });
    await firstClient.record(episode.id, 'knowledge_context', { data: { fields: { country: 'ES' } } });
    const restarted = await runtime.restart('support-demo');
    const restartedClient = new BrainClient({ baseUrl: restarted.base_url, brain: restarted.brain, token: restarted.token, adminToken: restarted.adminToken, retries: 0 });
    const resolved = await restartedClient.resolveKnowledge({ key: 'returns.policy', episode: episode.id }, { subject: 'demo:alice' });
    assert.equal(resolved.decision, 'answer');
    assert.equal(resolved.answer.days, 30);
    assert.equal(resolved.evidence[0].id, candidate.id);
    assert.equal(runtime.connectionFor('waiter-demo').base_url, waiter.base_url);

    const oldPython = process.env.PYTHON;
    try {
      process.env.PYTHON = `${process.execPath}.missing-python`;
      await assert.rejects(runtime.restart('support-demo'));
      assert.throws(() => runtime.connectionFor('support-demo'), /stopped/);
    } finally {
      if (oldPython === undefined) delete process.env.PYTHON;
      else process.env.PYTHON = oldPython;
    }
    const recovering = runtime.restart('support-demo');
    await assert.rejects(runtime.reset('support-demo'), /already running/);
    const recovered = await recovering;
    const recoveredClient = new BrainClient({ baseUrl: recovered.base_url, brain: recovered.brain, token: recovered.token, adminToken: recovered.adminToken, retries: 0 });
    assert.equal((await recoveredClient.resolveKnowledge({ key: 'returns.policy', episode: episode.id }, { subject: 'demo:alice' })).evidence[0].id, candidate.id);

    const second = await runtime.reset('support-demo');
    assert.notEqual(second.base_url, support.base_url);
    assert.equal(runtime.connectionFor('waiter-demo').base_url, waiter.base_url);
    const secondClient = new BrainClient({ baseUrl: second.base_url, brain: second.brain, token: second.token, adminToken: second.adminToken, retries: 0 });
    assert.equal((await secondClient.facts({ limit: 1000 })).total, 0);
    assert.equal((await secondClient.resolveKnowledge({ key: 'returns.policy', context: { country: 'ES' } }, { subject: 'demo:alice' })).decision, 'reason');
  } finally { await runtime.close(); }
});