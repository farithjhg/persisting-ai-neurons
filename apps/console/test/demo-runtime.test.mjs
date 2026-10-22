import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { createDemoRuntime } from '../demo-runtime.mjs';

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

    const second = await runtime.reset('support-demo');
    assert.notEqual(second.base_url, support.base_url);
    assert.equal(runtime.connectionFor('waiter-demo').base_url, waiter.base_url);
    const secondClient = new BrainClient({ baseUrl: second.base_url, brain: second.brain, token: second.token, adminToken: second.adminToken, retries: 0 });
    assert.equal((await secondClient.facts({ limit: 1000 })).total, 0);
  } finally { await runtime.close(); }
});