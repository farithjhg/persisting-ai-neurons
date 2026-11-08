import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fixture } from './support.mjs';

const lab = await fixture();
const output = fileURLToPath(new URL('../test-results/', import.meta.url));
mkdirSync(output, { recursive: true });
let browser;
let page;
const base = '/v1/brains/{brain}';
try {
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(lab.url);
  await page.getByText('Connected', { exact: true }).waitFor();
  const catalog = (await lab.request('/api/operations')).body.operations;
  const covered = new Set();
  assert.equal(await page.locator('#operation-select option').count(), 41);
  const choose = async (method, path, options = {}) => {
    const operation = catalog.find(item => item.method === method && item.path === path);
    await page.getByLabel('Operation', { exact: true }).selectOption(operation.id);
    for (const parameter of operation.parameters.filter(item => item.in === 'path' && item.name !== 'brain')) await page.getByLabel(`path.${parameter.name}`, { exact: true }).fill(options.path?.[parameter.name] ?? '');
    for (const parameter of operation.parameters.filter(item => item.in === 'query' && item.name !== 'props.<key>')) {
      const control = page.getByLabel(`query.${parameter.name}`, { exact: true });
      const value = String(options.query?.[parameter.name] ?? '');
      if (parameter.schema.enum || parameter.schema.type === 'boolean') await control.selectOption(value);
      else await control.fill(value);
    }
    if (operation.parameters.some(item => item.name === 'props.<key>')) await page.getByLabel('Context filters JSON', { exact: true }).fill(JSON.stringify(options.filters ?? {}));
    if (method !== 'GET') {
      await page.getByRole('button', { name: 'JSON', exact: true }).click();
      await page.getByLabel('Request body', { exact: true }).fill(options.raw ?? (options.body === undefined ? '' : JSON.stringify(options.body)));
    }
    await page.getByLabel('Authentication', { exact: true }).selectOption(options.auth ?? 'auto');
    await page.getByLabel('Send Idempotency-Key', { exact: true }).setChecked(options.key !== undefined);
    if (options.key !== undefined) await page.getByLabel('Idempotency-Key', { exact: true }).fill(options.key);
    return operation;
  };
  const executeSelected = async (operation, expected = 200) => {
    const pendingResponse = page.waitForResponse(response => response.url().endsWith('/api/brains/test/execute') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Execute request', exact: true }).click();
    if (operation.method !== 'GET') {
      const confirmed = page.getByRole('button', { name: 'Execute confirmed request', exact: true });
      await confirmed.waitFor();
      assert.equal(await confirmed.isDisabled(), true);
      await page.locator('#confirm-operation').check();
      await confirmed.click();
    }
    const response = await pendingResponse;
    assert.equal(response.status(), 200, await response.text());
    const result = await response.json();
    await page.locator(`[data-execution-id="${result.id}"]`).waitFor();
    assert.equal(Number(await page.locator('.result-content').getAttribute('data-status')), expected, JSON.stringify(result));
    assert.equal(result.response.status, expected);
    const rendered = JSON.parse(await page.locator('#operation-response').innerText());
    assert.deepEqual(rendered, result.response.body);
    if (expected >= 200 && expected < 300) covered.add(operation.id);
    assert.ok(!JSON.stringify(result).includes(lab.token));
    assert.ok(!JSON.stringify(result).includes(lab.adminToken));
    return rendered;
  };
  const execute = async (method, path, options = {}, expected = 200) => executeSelected(await choose(method, path, options), expected);

  await execute('GET', '/v1/health');
  await execute('GET', '/v1/health', { auth: 'brain' });
  await execute('GET', base);
  await execute('GET', base, { auth: 'none' }, 401);
  const factPath = `${base}/admin/facts/{id}`;
  for (const id of ['source:one', 'item:one', 'context:blocked', 'disposable:one']) {
    const operation = await choose('PUT', factPath, { path: { id }, body: { type: id.split(':')[0], props: { name: id } } });
    if (id === 'source:one') {
      await page.getByRole('button', { name: 'Execute request', exact: true }).click();
      await page.getByRole('button', { name: 'Cancel operation', exact: true }).click();
      assert.equal((await lab.client.facts()).total, 0);
    }
    await executeSelected(operation, 201);
  }
  const editFact = await choose('PUT', factPath, { path: { id: 'disposable:one' }, body: {} });
  await page.getByRole('button', { name: 'Load existing declaration', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('#operation-body')?.value.includes('disposable:one'));
  await page.getByRole('button', { name: 'Form', exact: true }).click();
  await page.getByLabel('body.props', { exact: true }).fill('{"name":"Edited in form"}');
  const replaced = await executeSelected(editFact);
  assert.equal(replaced.props.name, 'Edited in form');
  await execute('GET', `${base}/admin/facts`, { query: { type: 'item', limit: 10 } });
  await execute('GET', factPath, { path: { id: 'source:one' } });
  const edgePath = `${base}/admin/facts/{src}/synapses/{rel}/{dst}`;
  await execute('PUT', edgePath, { path: { src: 'source:one', rel: 'recommends', dst: 'item:one' }, body: { weight: 0.5 } }, 201);
  await execute('PUT', edgePath, { path: { src: 'item:one', rel: 'blocked_by', dst: 'context:blocked' }, body: {} }, 201);
  const constraintPath = `${base}/admin/constraints/{id}`;
  await execute('PUT', constraintPath, { path: { id: 'constraint:test' }, body: { shape: 'path', expect: 'absent', paths: [['blocked_by']], record: 'context', owner: 'usecase:test' } }, 201);
  await execute('GET', `${base}/admin/constraints`);
  await execute('GET', constraintPath, { path: { id: 'constraint:test' } });
  const signalPath = `${base}/admin/signals/{id}`;
  await execute('PUT', signalPath, { path: { id: 'signal:test' }, body: { on: 'accepted', relation: 'recommends', delta: 0.2 } }, 201);
  await execute('GET', `${base}/admin/signals`);
  const opened = await execute('POST', `${base}/episodes`, { body: { kind: 'browser', context: { purpose: 'coverage' } } }, 201);
  const episode = opened.id;
  await execute('GET', `${base}/episodes`, { query: { kind: 'browser', status: 'open' }, filters: { 'props.purpose': 'coverage' } });
  await execute('GET', `${base}/episodes/{episode}`, { path: { episode } });
  const recorded = { path: { episode }, body: { kind: 'question', mentions: ['source:one'] }, key: 'record:replay' };
  await execute('POST', `${base}/episodes/{episode}/record`, recorded);
  assert.equal((await execute('POST', `${base}/episodes/{episode}/record`, recorded)).replayed, true);
  const suggestion = await execute('POST', `${base}/episodes/{episode}/suggest`, { path: { episode }, body: { need: 'item', for: 'source:one', candidates: [{ item: 'item:one', prior: 0.5 }] } });
  assert.equal(await page.getByRole('heading', { name: 'Candidate ranking', exact: true }).count(), 1);
  await page.screenshot({ path: `${output}/explorer-ranking-desktop.png`, fullPage: true });
  await execute('POST', `${base}/episodes/{episode}/suggestions/{suggestion}`, { path: { episode, suggestion: suggestion.suggestion }, body: { outcome: 'accepted' }, key: 'settle' });
  const commit = await choose('POST', `${base}/episodes/{episode}/commit`, { path: { episode }, body: { item: 'item:one', qty: 1 }, key: 'commit' });
  await page.getByRole('button', { name: 'Form', exact: true }).click();
  await page.getByLabel('body.qty', { exact: true }).fill('2');
  const committed = await executeSelected(commit);
  assert.equal(committed.commitment.qty, 2);
  await execute('POST', `${base}/episodes/{episode}/commitments/{commitment}/withdraw`, { path: { episode, commitment: committed.commitment.id } });
  const closed = await execute('POST', `${base}/episodes/{episode}/close`, { path: { episode }, body: { outcome: 'done' }, key: 'close' });
  assert.equal(closed.learned[0].delta, 0.2);
  assert.equal((await execute('POST', `${base}/episodes/{episode}/close`, { path: { episode }, body: { outcome: 'done' }, key: 'close' })).replayed, true);
  const blocked = await execute('POST', `${base}/episodes`, { body: { kind: 'veto' } }, 201);
  await execute('POST', `${base}/episodes/{episode}/record`, { path: { episode: blocked.id }, body: { kind: 'context', mentions: ['context:blocked'] } });
  await execute('POST', `${base}/episodes/{episode}/commit`, { path: { episode: blocked.id }, body: { item: 'item:one' } }, 409);
  await execute('POST', `${base}/episodes`, { raw: '{ invalid' }, 400);
  await execute('GET', factPath, { path: { id: 'missing' } }, 404);
  await execute('DELETE', edgePath, { path: { src: 'source:one', rel: 'recommends', dst: 'item:one' } });
  await execute('DELETE', constraintPath, { path: { id: 'constraint:test' }, query: { owner: 'usecase:test' } });
  await execute('DELETE', signalPath, { path: { id: 'signal:test' } });
  const observed = await execute('POST', `${base}/knowledge/observe`, { body: { subject: 'alice', event: { event_id: 'browser-evidence', source: { id: 'browser:policy', revision: '1' }, observed_at: Date.now() / 1000, claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 } } } } });
  assert.equal(observed.state, 'candidate');
  const resolveBody = { subject: 'alice', request: { key: 'returns.policy' } };
  assert.equal((await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody })).decision, 'reason');
  const publish = await choose('POST', `${base}/admin/knowledge/publish`, { body: { id: observed.id, valid_until: Date.now() / 1000 + 300, scope: 'subject' } });
  await page.getByRole('button', { name: 'Form', exact: true }).click();
  assert.equal(await page.getByLabel('body.id', { exact: true }).inputValue(), observed.id);
  await page.getByLabel('body.scope', { exact: true }).selectOption('tenant');
  assert.equal((await executeSelected(publish)).state, 'published');
  assert.equal((await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody })).answer.days, 30);
  assert.equal((await execute('POST', `${base}/knowledge/feedback`, { body: { event_id: 'browser-feedback', id: observed.id, subject: 'alice', outcome: 'accepted' } })).outcome, 'accepted');
  assert.equal((await execute('POST', `${base}/admin/knowledge/revoke`, { body: { id: observed.id } })).state, 'revoked');
  assert.equal((await execute('POST', `${base}/knowledge/resolve`, { body: resolveBody })).decision, 'reason');
  assert.equal((await execute('POST', `${base}/query`, { body: { limit: 5 } })).select, 'nodes');
  assert.equal((await execute('POST', `${base}/episodes/{episode}/advance`, { path: { episode: blocked.id }, body: { to_task: 'source:one' } })).task, 'source:one');
  const line = '| support.solution | issue=sync | Rebuild the cache |';
  await execute('POST', `${base}/admin/trust/keys`, { body: { key: 'support.solution', fields: ['issue'], risk: 'low', template: '{answer}' } });
  await execute('POST', `${base}/admin/trust/keys`, { body: { key: 'support.reads', fields: ['issue'], risk: 'low', connector: 'crm' } });
  await execute('POST', `${base}/admin/trust/documents`, { body: { id: 'kb', revision: '1', text: line } });
  const claim = await execute('POST', `${base}/trust/capture`, { body: { key: 'support.solution', conditions: { issue: 'sync' }, answer: 'Rebuild the cache', origin: 'seed', subject: 'tester', event_id: 'capture-1' } });
  assert.equal(claim.state, 'observed');
  assert.equal((await execute('POST', `${base}/trust/answer`, { body: { subject: 'tester', key: 'support.solution', context: { issue: 'sync' } } })).decision, 'miss');
  await execute('POST', `${base}/trust/evidence`, { body: { id: claim.id, kind: 'E4', outcome: 'accept', event_id: 'outcome-1', subject: 'tester' } });
  assert.equal((await execute('POST', `${base}/trust/verifier/evidence`, { body: { id: claim.id, kind: 'E1', event_id: 'ground-1', subject: 'verifier', document: 'kb', quote: line, conditions: { issue: 'sync' }, answer: 'Rebuild the cache' } })).state, 'provisional');
  assert.equal((await execute('POST', `${base}/trust/claim`, { body: { id: claim.id, subject: 'tester' } })).state, 'provisional');
  const read = await execute('POST', `${base}/trust/capture`, { body: { key: 'support.reads', conditions: { issue: 'sync' }, answer: 'v2', origin: 'connector', subject: 'tester', event_id: 'capture-2' } });
  await execute('POST', `${base}/trust/connector/evidence`, { body: { id: read.id, kind: 'E2', event_id: 'read-1', subject: 'crm', connector: 'crm', value: 'v2' } });
  await execute('POST', `${base}/admin/trust/evidence`, { body: { id: claim.id, kind: 'E5', decision: 'approve', event_id: 'review-1', subject: 'admin' } });
  assert.equal((await execute('GET', `${base}/trust/stats`)).keys, 2);
  await execute('DELETE', factPath, { path: { id: 'disposable:one' }, query: { cascade: true } });
  assert.equal(covered.size, 41);
  await page.getByText('41 / 41 successful operations this session', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Request', exact: true }).click();
  assert.ok((await page.locator('.raw-response').innerText()).includes('DELETE'));
  await page.getByRole('button', { name: 'History', exact: true }).click();
  assert.ok(await page.locator('.execution-row').count() >= 41);
  await page.locator('.execution-row').first().click();
  const exportEvent = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export execution', exact: true }).click();
  assert.equal((await exportEvent).suggestedFilename(), 'brain-execution.json');
  await page.getByLabel('Brain server', { exact: true }).selectOption('other');
  await page.getByText('No operation executed.', { exact: true }).waitFor();
  await page.getByLabel('Brain server', { exact: true }).selectOption('test');
  await page.locator('.result-content').waitFor();
  for (const [nav, count] of [['Connections', 2], ['Rules', 7], ['Episodes', 10]]) {
    await page.getByRole('button', { name: nav, exact: true }).click();
    assert.equal(await page.locator('#operation-select option').count(), count);
  }
  await page.getByRole('button', { name: 'Knowledge', exact: true }).click();
  await page.getByRole('button', { name: 'Facts', exact: true }).click();
  assert.equal(await page.locator('#operation-select option').count(), 4);
  await page.getByRole('button', { name: 'Relationships', exact: true }).click();
  assert.equal(await page.locator('#operation-select option').count(), 2);
  await page.getByRole('button', { name: 'API Explorer', exact: true }).click();
  for (const width of [1920, 390, 360]) {
    await page.setViewportSize({ width, height: width > 1000 ? 1080 : 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `No horizontal overflow at ${width}`);
    await page.screenshot({ path: `${output}/explorer-${width}.png`, fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log('PASS: all 41 operations executed through browser controls; knowledge observe/publish/resolve/feedback/revoke, form editing, mutation/cancel guards, replay, learning, errors, request history, downloads, connection isolation and responsive layouts.');
} catch (error) {
  if (page) { await page.screenshot({ path: `${output}/explorer-failure.png`, fullPage: true }); console.error((await page.locator('body').innerText()).slice(-6000)); }
  throw error;
} finally { await browser?.close(); await lab.close(); }