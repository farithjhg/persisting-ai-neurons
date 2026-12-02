import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createApp, listen } from '../server.mjs';

test('the console is read-only, local and session-bound', async () => {
  const server = await listen(createApp({}), 0);
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const boot = await fetch(`${base}/api/bootstrap`);
    assert.equal(boot.status, 200);
    assert.match(boot.headers.get('content-security-policy'), /style-src 'self'/);
    const { session, brain } = await boot.json();
    assert.equal(brain, null);
    const headers = { 'X-Console-Session': session };
    assert.equal((await fetch(`${base}/api/interactions`)).status, 403, 'no session, no data');
    assert.equal((await fetch(`${base}/api/interactions`, { method: 'POST', headers })).status, 405, 'nothing writes');
    assert.equal((await fetch(`${base}/api/brains/support/status`, { headers })).status, 404, 'no Brain server routes');
    assert.equal((await fetch(`${base}/api/bootstrap`, { headers: { Origin: 'http://evil.example' } })).status, 403);
    assert.equal((await fetch(`${base}/`)).status, 200);
  } finally { server.close(); }
});
