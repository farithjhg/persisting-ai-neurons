import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fixture } from './support.mjs';
import { assertSchema } from '../contracts.mjs';
import { createApp, listen, resolveAnthropicWorkspaceId } from '../server.mjs';
import * as consoleServer from '../server.mjs';

const seed = JSON.parse(readFileSync(new URL('../public/examples/support.seed.json', import.meta.url)));

test('isolated client demo ignores configured connections and paid model settings', async () => {
  const names = ['CONSOLE_CONNECTIONS', 'ANTHROPIC_API_KEY', 'ANTHROPIC_WORKSPACE_ID'];
  const previous = Object.fromEntries(names.map(name => [name, process.env[name]]));
  let running;
  try {
    process.env.CONSOLE_CONNECTIONS = new URL('./server.test.mjs', import.meta.url).pathname;
    process.env.ANTHROPIC_API_KEY = 'unused-test-key';
    process.env.ANTHROPIC_WORKSPACE_ID = 'invalid-unused-workspace';
    running = await consoleServer.startConsole({ isolatedDemo: true, port: 0 });
    const bootstrap = await (await fetch(`http://127.0.0.1:${running.server.address().port}/api/bootstrap`)).json();
    assert.deepEqual(bootstrap.brains.map(brain => brain.id), ['support-demo', 'waiter-demo']);
    assert.deepEqual(bootstrap.reuse_demo, { available: true, source_mode: 'simulated', provider: 'none' });
    assert.equal(bootstrap.client_demo, true);
    assert.equal(bootstrap.live_demo.available, false);
    assert.equal(bootstrap.live_demo.workspace_id_configured, false);
    assert.equal(JSON.stringify(bootstrap).includes('unused-test-key'), false);
  } finally {
    for (const name of names) {
      if (previous[name] === undefined) delete process.env[name];
      else process.env[name] = previous[name];
    }
    if (running) {
      running.server.closeAllConnections();
      await new Promise(resolveClosed => running.server.close(resolveClosed));
      await running.demoRuntime.close();
    }
  }
});

test('console chooses another port when the requested port is occupied', async () => {
  const first = await listen(createApp([]), 0);
  let second;
  try {
    second = await listen(createApp([]), first.address().port);
    assert.notEqual(second.address().port, first.address().port);
    assert.equal(second.listening, true);
  } finally {
    for (const server of [first, second].filter(Boolean)) {
      server.closeAllConnections();
      await new Promise(resolveClosed => server.close(resolveClosed));
    }
  }
});

test('live Brain: preview/import, chat evidence, explicit learning, isolation and request protection', { timeout: 45000 }, async () => {
  const lab = await fixture();
  try {
    assert.ok(!JSON.stringify(lab.bootstrap).includes(lab.token));
    assert.ok(!JSON.stringify(lab.bootstrap).includes(lab.adminToken));
    const blocked = await fetch(`${lab.url}/api/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    assert.equal(blocked.status, 403);
    assert.equal((await fetch(`${lab.url}/api/bootstrap`, { headers: { Origin: 'https://untrusted.example' } })).status, 403);
    const preview = await lab.request('/api/brains/test/seed/preview', { seed });
    assert.equal(preview.status, 200, JSON.stringify(preview.body));
    assertSchema('Preview', preview.body);
    assert.equal((await lab.client.facts()).total, 0);
    assert.equal((await lab.request('/api/brains/other/seed/import', { preview_id: preview.body.id, allow_replace: false })).status, 409);
    const imported = await lab.request('/api/brains/test/seed/import', { preview_id: preview.body.id, allow_replace: false });
    assert.equal(imported.body.status, 'complete', JSON.stringify(imported.body));
    assertSchema('ImportResult', imported.body);
    assert.equal(imported.body.completed.length, 10);
    assert.equal((await lab.request('/api/brains/test/seed/import', { preview_id: preview.body.id, allow_replace: false })).status, 409);
    const knowledge = await lab.request('/api/brains/test/knowledge');
    assertSchema('Knowledge', knowledge.body);
    assert.equal(knowledge.body.constraints[0].enforced, true);
    const conversation = await lab.request('/api/conversations', { brain_id: 'test', profile: lab.bootstrap.profile });
    assert.equal(conversation.status, 201);
    const path = `/api/conversations/${conversation.body.id}`;
    const unknown = await lab.request(`${path}/messages`, { message: 'Who won the football match?' });
    assert.equal(unknown.body.status, 'insufficient_knowledge');
    const reply = await lab.request(`${path}/messages`, { message: 'sync is slow' });
    assert.equal(reply.body.status, 'answered', JSON.stringify(reply.body));
    assertSchema('Turn', reply.body);
    assert.equal(reply.body.answer, 'Close the application and reopen it.');
    assert.ok(reply.body.trace.some(item => item.path.endsWith('/suggest')));
    assert.equal((await lab.request(`${path}/messages`, { message: 'sync is slow' })).status, 409);
    const learned = await lab.request(`${path}/turns/${reply.body.id}/feedback`, { outcome: 'accepted' });
    assert.equal(learned.status, 200, JSON.stringify(learned.body));
    assert.equal(learned.body.learned[0].delta, 0.2);
    assert.equal((await lab.request(`${path}/turns/${reply.body.id}/feedback`, { outcome: 'accepted' })).status, 200);
    assert.equal((await lab.request(`${path}/turns/${reply.body.id}/feedback`, { outcome: 'rejected' })).status, 409);
    const guarded = await lab.request(`${path}/messages`, { message: 'sync is slow', records: [{ kind: 'environment', mentions: ['environment:offline'] }] });
    assert.equal(guarded.body.suggestion.vetoed[0].item, 'solution:rebuild-cache');
    await lab.request(`${path}/turns/${guarded.body.id}/feedback`, { outcome: 'lapsed' });
    const replacement = await lab.request('/api/brains/test/seed/preview', { seed });
    assert.equal(replacement.body.replacements, 10);
    assert.equal((await lab.request('/api/brains/test/seed/import', { preview_id: replacement.body.id, allow_replace: false })).status, 409);
    await lab.client.declareFact('issue:slow-sync', { type: 'issue', props: { name: 'Changed elsewhere' } });
    const stale = await lab.request('/api/brains/test/seed/import', { preview_id: replacement.body.id, allow_replace: true });
    assert.equal(stale.status, 409);
    assert.match(stale.body.error, /changed since preview/);
    assert.ok(!JSON.stringify(reply.body.trace).includes(lab.token));
  } finally { await lab.close(); }
});

test('blank Anthropic workspace environment values fall back to local workspace configuration', () => {
  assert.equal(resolveAnthropicWorkspaceId('  ', 'wrkspc_local'), 'wrkspc_local');
  assert.equal(resolveAnthropicWorkspaceId('wrkspc_environment', 'wrkspc_local'), 'wrkspc_environment');
});