import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { createDemoRuntime } from '../demo-runtime.mjs';

test('interactive Brain runtime starts on loopback and reset replaces its empty private Brain', { timeout: 30000 }, async () => {
  const runtime = await createDemoRuntime();
  try {
    const first = runtime.connection;
    const firstClient = new BrainClient({ baseUrl: first.base_url, brain: first.brain, token: first.token, adminToken: first.adminToken, retries: 0 });
    assert.equal(new URL(first.base_url).hostname, '127.0.0.1');
    assert.equal((await firstClient.facts({ limit: 1000 })).total, 0);

    const second = await runtime.reset();
    assert.notEqual(second.base_url, first.base_url);
    const secondClient = new BrainClient({ baseUrl: second.base_url, brain: second.brain, token: second.token, adminToken: second.adminToken, retries: 0 });
    assert.equal((await secondClient.facts({ limit: 1000 })).total, 0);
  } finally { await runtime.close(); }
});