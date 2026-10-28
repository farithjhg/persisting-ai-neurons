import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { setTimeout as delay } from 'node:timers/promises';
import { createReuseChat } from '../reuse-chat.mjs';
import { fakeDemoModel, fixture } from './support.mjs';

test('reuse demo is available without a model provider', async () => {
  const lab = await fixture({ realDemoRuntime: true });
  try {
    assert.deepEqual(lab.bootstrap.reuse_demo, { available: true, source_mode: 'simulated', provider: 'none' });
    assert.equal(lab.bootstrap.client_demo, false);
    const session = await lab.request('/api/reuse/conversations', { brain_id: 'support-demo', identity: 'alice' });
    const turn = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Can I return my order?' });
    assert.equal(turn.body.resolution.decision, 'reason');
    assert.equal(turn.body.usage.llm_calls, 0);
  } finally { await lab.close(); }
});

test('each turn explains why it answered or what step is missing, and common wordings are accepted', async () => {
  const lab = await fixture({ realDemoRuntime: true });
  try {
    const ask = async (conversation, message, fields) => (await lab.request('/api/reuse/chat', { conversation_id: conversation, message, ...(fields ? { fields } : {}) })).body;
    const source = async (operation, conversation) => (await lab.request(`/api/reuse/${operation}`, { conversation_id: conversation, ...(operation === 'approve' ? { confirm: true } : {}) })).status;
    const returns = (await lab.request('/api/reuse/conversations', { brain_id: 'support-demo', identity: 'alice' })).body;
    assert.deepEqual(returns.suggestions, ['Can I return my order?', 'What is the return window?']);
    const fields = { country: 'ES', category: 'standard', order_id: 'ORDER-A', condition: 'unused' };
    assert.equal((await ask(returns.id, 'Can I return my order?', fields)).guidance.code, 'acquire_needed');
    const unsupported = await ask(returns.id, 'Can I return my order and what is the fee?');
    assert.deepEqual(unsupported.guidance, { code: 'unsupported_question', suggestions: returns.suggestions });
    assert.equal(await source('acquire', returns.id), 200);
    assert.equal((await ask(returns.id, 'Can I return my order?')).guidance.code, 'approval_pending');
    assert.equal(await source('approve', returns.id), 200);
    const cold = await ask(returns.id, 'Can I return my order?');
    assert.equal(cold.guidance.code, 'derived');
    assert.equal(cold.usage.source_requests, 0);
    for (const wording of ['Can I return the order?', 'Is my order returnable?', 'Can I get a refund for my order?']) {
      const warm = await ask(returns.id, wording);
      assert.equal(warm.guidance.code, 'reused', wording);
      assert.equal(warm.usage.source_requests, 0, wording);
    }
    const bob = (await lab.request('/api/reuse/conversations', { brain_id: 'support-demo', identity: 'bob' })).body;
    const bobAnswer = await ask(bob.id, 'Can I return my order?', { ...fields, order_id: 'ORDER-B' });
    assert.equal(bobAnswer.guidance.code, 'source_refreshed');
    assert.ok(bobAnswer.usage.source_requests > 0);
    assert.equal(bobAnswer.resolution.answer.eligible, false);
    assert.ok(!bobAnswer.resolution.evidence.some(item => item.source.id.endsWith(':alice')));
    assert.equal((await ask(bob.id, 'Can I return my order?', { country: 'FR' })).guidance.code, 'source_unverified');
    const waiter = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo', identity: 'alice' })).body;
    assert.equal(waiter.suggestions.length, 2);
    await source('acquire', waiter.id); await source('approve', waiter.id);
    assert.equal((await ask(waiter.id, 'What drink is suitable with my Ribeye Steak?', { dish: 'ribeye' })).guidance.code, 'missing_context');
    assert.equal((await ask(waiter.id, 'I have a dairy allergy')).guidance.code, 'context_recorded');
    const paired = await ask(waiter.id, 'What wine goes with the steak?');
    assert.equal(paired.resolution.answer.drink, 'Malbec Reserve');
    assert.equal(paired.guidance.code, 'derived');
    assert.equal((await ask(waiter.id, 'What should I drink with my steak?')).guidance.code, 'reused');
    const review = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo', identity: 'bob' })).body;
    assert.equal((await ask(review.id, 'I am allergic to nuts', { dish: 'ribeye' })).guidance.code, 'allergy_review_required');
    const blocked = await ask(review.id, 'What drink pairs with steak?');
    assert.equal(blocked.guidance.code, 'allergy_review_required');
    assert.notEqual(blocked.resolution.decision, 'answer');
  } finally { await lab.close(); }
});

test('knowledge-first console resolves warm requests through HTTP with persisted context and customer isolation', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const now = Date.now() / 1000;
    const candidate = await lab.client.observeKnowledge({ event_id: 'verified-order', source: { id: 'test-order', revision: '1' }, observed_at: now,
      claim: { key: 'returns.eligibility', kind: 'fact', value: { eligible: true }, match: { order_id: 'ORDER-A' } } }, { subject: 'demo:alice' });
    await lab.client.publishKnowledge(candidate.id, { validUntil: now + 3600 });
    const session = await lab.request('/api/reuse/conversations', { brain_id: 'support-demo', identity: 'alice' });
    assert.equal(session.status, 201);
    const first = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Can I return my order?', fields: { order_id: 'ORDER-A' } });
    assert.equal(first.status, 200);
    assert.equal(first.body.resolution.decision, 'answer');
    const repeat = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Am I eligible for a refund?' });
    assert.equal(repeat.body.resolution.decision, 'answer');
    assert.equal(repeat.body.usage.llm_calls, 0);
    assert.equal(repeat.body.usage.source_requests, 0);
    assert.ok(repeat.body.trace.some(event => event.path.endsWith('/knowledge/resolve')));
    assert.ok(!repeat.body.trace.some(event => event.path.includes('/admin/facts')));
    const episode = await lab.client.episode(session.body.episode);
    assert.ok(episode.records.some(record => record.data?.fields?.order_id === 'ORDER-A'));
    const other = await lab.request('/api/reuse/conversations', { brain_id: 'support-demo', identity: 'bob' });
    const denied = await lab.request('/api/reuse/chat', { conversation_id: other.body.id, message: 'Can I return my order?', fields: { order_id: 'ORDER-A' } });
    assert.equal(denied.body.resolution.decision, 'reason');
    assert.deepEqual(denied.body.resolution.evidence, []);
    assert.equal((await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Can I return my order?', subject: 'demo:bob' })).status, 422);
  } finally { await lab.close(); }
});

test('reuse waiter persists restrictions, permits unrated follow-ups and keeps feedback separate from authority', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const connection = lab.bootstrap.live_demo.brains.find(item => item.id === 'waiter-demo');
    const brain = new BrainClient({ baseUrl: connection.base_url, brain: connection.brain, token: lab.token, adminToken: lab.adminToken, retries: 0 });
    const now = Date.now() / 1000;
    const candidate = await brain.observeKnowledge({ event_id: 'menu', source: { id: 'test-menu', revision: '1' }, observed_at: now,
      claim: { key: 'waiter.pairing', kind: 'fact', value: { drink: 'Malbec' }, match: { allergies: 'dairy' } } }, { subject: 'demo:alice' });
    await brain.publishKnowledge(candidate.id, { validUntil: now + 3600 });
    const session = await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo', identity: 'alice' });
    const first = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'I have a dairy allergy. What drink pairs with Ribeye Steak?' });
    assert.equal(first.body.resolution.answer.drink, 'Malbec');
    const followup = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(followup.body.resolution.answer.drink, 'Malbec');
    assert.equal(followup.body.usage.llm_calls, 0);
    const records = (await brain.episode(session.body.episode)).records;
    assert.ok(records.some(record => record.data?.fields?.allergies === 'dairy'));
    assert.equal((await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak?', fields: { allergies: 'none' } })).status, 409);
    const feedback = await lab.request('/api/reuse/feedback', { turn_id: first.body.id, outcome: 'rejected' });
    assert.equal(feedback.status, 200);
    const replay = await lab.request('/api/reuse/feedback', { turn_id: first.body.id, outcome: 'rejected' });
    assert.equal(replay.body.result.replayed, true);
    const stillValid = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(stillValid.body.resolution.answer.drink, 'Malbec');
    const fresh = await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo', identity: 'alice' });
    const missing = await lab.request('/api/reuse/chat', { conversation_id: fresh.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(missing.body.resolution.decision, 'clarify');
    const unknown = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak and what is the refund policy?' });
    assert.equal(unknown.body.resolution.decision, 'reason');
  } finally { await lab.close(); }
});

test('standalone allergy declarations override earlier none before the next answer', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const connection = lab.bootstrap.live_demo.brains.find(item => item.id === 'waiter-demo');
    const brain = new BrainClient({ baseUrl: connection.base_url, brain: connection.brain, token: lab.token, adminToken: lab.adminToken, retries: 0 });
    const now = Date.now() / 1000;
    for (const allergies of ['none', 'dairy']) {
      const candidate = await brain.observeKnowledge({ event_id: allergies, source: { id: 'menu', revision: allergies }, observed_at: now,
        claim: { key: 'waiter.pairing', kind: 'fact', value: { drink: allergies === 'none' ? 'Flat White' : 'Malbec' }, match: { allergies } } }, { subject: 'demo:alice' });
      await brain.publishKnowledge(candidate.id, { validUntil: now + 3600 });
    }
    const session = await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' });
    await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak?', fields: { allergies: 'none' } });
    await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'I have a dairy allergy' });
    const followup = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(followup.body.resolution.answer.drink, 'Malbec');
  } finally { await lab.close(); }
});

test('multi-evidence feedback requires an explicit visible target instead of depending on evidence order', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const now = Date.now() / 1000;
    const dependency = await lab.client.observeKnowledge({ event_id: 'policy', source: { id: 'policy', revision: '1' }, observed_at: now,
      claim: { key: 'policy', kind: 'fact', value: { days: 30 } } }, { subject: 'demo:alice' });
    await lab.client.publishKnowledge(dependency.id, { validUntil: now + 3600 });
    const answer = await lab.client.observeKnowledge({ event_id: 'eligibility', source: { id: 'result', revision: '1' }, observed_at: now,
      claim: { key: 'returns.eligibility', kind: 'fact', value: { eligible: true }, dependencies: [{ id: dependency.id, revision: '1' }] } }, { subject: 'demo:alice' });
    await lab.client.publishKnowledge(answer.id, { validUntil: now + 3600 });
    const session = await lab.request('/api/reuse/conversations', {});
    const turn = await lab.request('/api/reuse/chat', { conversation_id: session.body.id, message: 'Can I return my order?' });
    assert.equal(turn.body.resolution.evidence.length, 2);
    assert.equal((await lab.request('/api/reuse/feedback', { turn_id: turn.body.id, outcome: 'accepted' })).status, 422);
    const recorded = await lab.request('/api/reuse/feedback', { turn_id: turn.body.id, outcome: 'accepted', knowledge_id: answer.id });
    assert.equal(recorded.status, 200);
    assert.equal(recorded.body.result.id, answer.id);
    assert.equal((await lab.request('/api/reuse/feedback', { turn_id: turn.body.id, outcome: 'accepted', knowledge_id: dependency.id })).status, 409);
  } finally { await lab.close(); }
});

test('returns acquisition needs approval, cold refresh derives evidence and warm repeat avoids source work', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const session = (await lab.request('/api/reuse/conversations', { identity: 'alice' })).body;
    const acquired = await lab.request('/api/reuse/acquire', { conversation_id: session.id });
    assert.equal(acquired.status, 200);
    assert.ok(acquired.body.candidates.length >= 3);
    const request = { conversation_id: session.id, message: 'Can I return my order?', fields: { country: 'ES', category: 'standard', order_id: 'ORDER-A', condition: 'unused' } };
    assert.equal((await lab.request('/api/reuse/chat', request)).body.resolution.decision, 'reason');
    assert.equal((await lab.request('/api/reuse/approve', { conversation_id: session.id, confirm: true })).status, 200);
    const cold = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(cold.initial.decision, 'refresh');
    assert.equal(cold.resolution.answer.eligible, true);
    assert.ok(cold.resolution.evidence.length >= 3);
    const warm = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(warm.initial.decision, 'answer');
    assert.equal(warm.usage.source_requests, 0);
    assert.equal(warm.usage.llm_calls, 0);
    await lab.request('/api/reuse/change-source', { conversation_id: session.id, change: 'short-window', confirm: true });
    const changed = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(changed.initial.decision, 'refresh');
    assert.equal(changed.resolution.answer.eligible, false);
    assert.ok(changed.usage.source_requests > 0);
    const state = (await lab.request('/api/reuse/state', { conversation_id: session.id })).body;
    assert.ok(state.totals.source_requests >= 4);
    assert.equal(state.source_mode, 'simulated');
  } finally { await lab.close(); }
});

test('menu source changes invalidate reuse and incomplete allergen evidence never answers', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const session = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' })).body;
    await lab.request('/api/reuse/acquire', { conversation_id: session.id });
    await lab.request('/api/reuse/approve', { conversation_id: session.id, confirm: true });
    const request = { conversation_id: session.id, message: 'Which drink should I have with the steak?', fields: { dish: 'ribeye', allergies: 'dairy' } };
    const first = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(first.resolution.answer.drink, 'Malbec Reserve');
    const followup = (await lab.request('/api/reuse/chat', { conversation_id: session.id, message: request.message })).body;
    assert.equal(followup.initial.decision, 'answer');
    assert.equal(followup.usage.source_requests, 0);
    await lab.request('/api/reuse/change-source', { conversation_id: session.id, change: 'unavailable', confirm: true });
    const unavailable = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(unavailable.resolution.answer.available, false);
    assert.equal(unavailable.resolution.answer.drink, null);
    await lab.request('/api/reuse/change-source', { conversation_id: session.id, change: 'incomplete', confirm: true });
    assert.notEqual((await lab.request('/api/reuse/chat', request)).body.resolution.decision, 'answer');
  } finally { await lab.close(); }
});

test('unrecognized allergy declarations suspend earlier no-allergy reuse', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const session = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' })).body;
    await lab.request('/api/reuse/acquire', { conversation_id: session.id });
    await lab.request('/api/reuse/approve', { conversation_id: session.id, confirm: true });
    const request = { conversation_id: session.id, message: 'Which drink should I have with the steak?' };
    const first = (await lab.request('/api/reuse/chat', { ...request, fields: { dish: 'ribeye', allergies: 'none' } })).body;
    assert.equal(first.resolution.answer.drink, 'Flat White');
    await lab.request('/api/reuse/chat', { conversation_id: session.id, message: 'I am allergic to nuts' });
    const followup = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(followup.resolution.decision, 'clarify');
    assert.ok(followup.resolution.missing.includes('allergies'));
  } finally { await lab.close(); }
});

test('source operations refuse cross-customer orders, stale approvals and conflicting policy shortcuts', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const alice = (await lab.request('/api/reuse/conversations', {})).body;
    const bob = (await lab.request('/api/reuse/conversations', { identity: 'bob' })).body;
    await lab.request('/api/reuse/acquire', { conversation_id: alice.id });
    const hidden = (await lab.request('/api/reuse/state', { conversation_id: bob.id })).body;
    assert.deepEqual(hidden.items, []);
    assert.equal(hidden.totals.source_requests, 0);
    assert.equal((await lab.request('/api/reuse/approve', { conversation_id: alice.id })).status, 422);
    await lab.request('/api/reuse/change-source', { conversation_id: alice.id, change: 'short-window', confirm: true });
    assert.equal((await lab.request('/api/reuse/approve', { conversation_id: alice.id, confirm: true })).status, 409);
    await lab.request('/api/reuse/acquire', { conversation_id: alice.id });
    await lab.request('/api/reuse/approve', { conversation_id: alice.id, confirm: true });
    const fields = { country: 'ES', category: 'standard', order_id: 'ORDER-A', condition: 'unused' };
    const denied = (await lab.request('/api/reuse/chat', { conversation_id: bob.id, message: 'Can I return my order?', fields })).body;
    assert.notEqual(denied.resolution.decision, 'answer');
    assert.deepEqual(denied.resolution.evidence, []);
    const privateState = (await lab.request('/api/reuse/state', { conversation_id: bob.id })).body;
    assert.ok(!privateState.items.some(item => item.claim.match?.order_id === 'ORDER-A'));
    const now = Date.now() / 1000;
    const conflict = await lab.client.observeKnowledge({ event_id: 'conflict', source: { id: 'external-policy', revision: '1' }, observed_at: now,
      claim: { key: 'returns.policy', kind: 'fact', value: { days: 999, conditions: ['unused'] }, match: { country: 'ES', category: 'standard' } } }, { subject: 'demo:source' });
    await lab.client.publishKnowledge(conflict.id, { validUntil: now + 3600, scope: 'tenant' });
    const blocked = (await lab.request('/api/reuse/chat', { conversation_id: alice.id, message: 'Can I return my order?', fields })).body;
    assert.notEqual(blocked.resolution.decision, 'answer');
  } finally { await lab.close(); }
});

test('expired native evidence cannot answer a later console request', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    const now = Date.now() / 1000;
    const candidate = await lab.client.observeKnowledge({ event_id: 'short-lived', source: { id: 'short-policy', revision: '1' }, observed_at: now,
      claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 } } }, { subject: 'demo:alice' });
    await lab.client.publishKnowledge(candidate.id, { validUntil: now + 3 });
    const session = (await lab.request('/api/reuse/conversations', {})).body;
    const request = { conversation_id: session.id, message: 'What is the return window?' };
    assert.equal((await lab.request('/api/reuse/chat', request)).body.resolution.decision, 'answer');
    await delay(3100);
    const expired = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(expired.resolution.decision, 'reason');
    assert.deepEqual(expired.resolution.evidence, []);
  } finally { await lab.close(); }
});

test('failed acquisition retains measured partial work without claiming publication', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    let observations = 0;
    const client = new Proxy(lab.client, { get(target, property) {
      if (property === 'observeKnowledge') return async (...args) => {
        observations += 1;
        if (observations === 2) throw new Error('injected source write failure');
        return target.observeKnowledge(...args);
      };
      const value = target[property];
      return typeof value === 'function' ? value.bind(target) : value;
    } });
    const workflow = createReuseChat({ clientFor: () => client });
    const session = await workflow.newConversation({});
    await assert.rejects(workflow.sourceOperation('acquire', { conversation_id: session.id }), /injected/);
    const state = await workflow.sourceOperation('state', { conversation_id: session.id });
    assert.equal(state.totals.source_requests, 1);
    assert.equal(state.totals.observations, 1);
    assert.equal(state.totals.publications, 0);
    assert.equal(state.totals.failures, 1);
  } finally { await lab.close(); }
});

test('publication refusals are definite while earlier lost replies remain uncertain', async () => {
  const lab = await fixture();
  try {
    const connection = lab.bootstrap.brains[0];
    const refusedClient = new BrainClient({ baseUrl: connection.base_url, brain: connection.brain, token: lab.token, adminToken: 'invalid-test-admin', retries: 0 });
    let mode = 'refused';
    const client = new Proxy(lab.client, { get(target, property) {
      if (property === 'publishKnowledge') return async (...args) => {
        if (mode === 'refused') return refusedClient.publishKnowledge(...args);
        const result = await target.publishKnowledge(...args);
        if (mode === 'lost') throw new Error('lost committed publication reply');
        return result;
      };
      const value = target[property];
      return typeof value === 'function' ? value.bind(target) : value;
    } });
    const workflow = createReuseChat({ clientFor: () => client });
    const session = await workflow.newConversation({});
    const input = { conversation_id: session.id };
    const approval = { ...input, confirm: true };
    await workflow.sourceOperation('acquire', input);
    await assert.rejects(workflow.sourceOperation('approve', approval), error => error.status === 401);
    let state = await workflow.sourceOperation('state', input);
    assert.equal(state.totals.unknown_mutations, 0);
    assert.equal(state.totals.publications, 0);
    assert.ok(state.items.every(item => item.state === 'candidate'));
    mode = 'lost';
    await assert.rejects(workflow.sourceOperation('approve', approval), /lost committed/);
    state = await workflow.sourceOperation('state', input);
    assert.equal(state.totals.unknown_mutations, 1);
    assert.equal(state.items[0].state, 'unknown');
    mode = 'refused';
    await assert.rejects(workflow.sourceOperation('approve', approval), error => error.status === 401);
    state = await workflow.sourceOperation('state', input);
    assert.equal(state.totals.unknown_mutations, 1);
    assert.equal(state.items[0].state, 'unknown');
    assert.equal(state.totals.failures, 3);
    mode = 'success';
    await workflow.sourceOperation('approve', approval);
    state = await workflow.sourceOperation('state', input);
    assert.ok(state.items.every(item => item.state === 'published'));
    assert.equal(state.totals.publications, 3);
    assert.equal(state.totals.unknown_mutations, 1);
  } finally { await lab.close(); }
});

test('lost publication responses cannot preserve stale menu answers across source invalidation', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    let publication = 0;
    const client = new Proxy(lab.client, { get(target, property) {
      if (property === 'publishKnowledge') return async (...args) => {
        const result = await target.publishKnowledge(...args);
        if (++publication === 2) throw new Error('lost publication response');
        return result;
      };
      const value = target[property];
      return typeof value === 'function' ? value.bind(target) : value;
    } });
    const workflow = createReuseChat({ clientFor: () => client });
    const session = await workflow.newConversation({ brain_id: 'waiter-demo' });
    await workflow.sourceOperation('acquire', { conversation_id: session.id });
    await assert.rejects(workflow.sourceOperation('approve', { conversation_id: session.id, confirm: true }), /lost publication/);
    await workflow.sourceOperation('change-source', { conversation_id: session.id, change: 'unavailable', confirm: true });
    const answer = await workflow.ask({ conversation_id: session.id, message: 'Which drink should I have with the steak?', fields: { dish: 'ribeye', allergies: 'none' } });
    assert.equal(answer.resolution.answer.available, false);
    assert.equal(answer.resolution.answer.drink, null);
    assert.ok(answer.usage.source_requests > 0);
  } finally { await lab.close(); }
});

test('lost read-only resolution responses distinguish attempts from uncertain writes', async () => {
  for (const failAt of [1, 2]) {
    const lab = await fixture();
    try {
      let resolutions = 0;
      const workflow = createReuseChat({ clientFor: (_brainId, trace) => new Proxy(lab.client, { get(target, property) {
        if (property === 'resolveKnowledge') return async (...args) => {
          const result = await target.resolveKnowledge(...args);
          const lost = ++resolutions === failAt;
          trace.push({ method: 'POST', path: '/v1/brains/test/knowledge/resolve', status: lost ? 0 : 200, ms: 1 });
          if (lost) throw new Error('lost read-only response');
          return result;
        };
        const value = target[property];
        return typeof value === 'function' ? value.bind(target) : value;
      } }) });
      const session = await workflow.newConversation({});
      await workflow.sourceOperation('acquire', { conversation_id: session.id });
      await workflow.sourceOperation('approve', { conversation_id: session.id, confirm: true });
      const request = { conversation_id: session.id, message: 'Can I return my order?', fields: { country: 'ES', category: 'standard', order_id: 'ORDER-A', condition: 'unused' } };
      await assert.rejects(workflow.ask(request), /lost read-only/);
      const state = await workflow.sourceOperation('state', { conversation_id: session.id });
      assert.equal(state.totals.unknown_mutations, 0);
      assert.equal(state.totals.resolution_attempts, failAt);
      assert.equal(state.totals.unknown_resolutions, 1);
      assert.equal(state.totals.core_resolutions, failAt - 1);
      const retry = await workflow.ask(request);
      assert.equal(retry.resolution.answer.eligible, true);
      assert.equal(retry.usage.unknown_mutations, 0);
      assert.equal(retry.usage.unknown_resolutions, 0);
      assert.equal(retry.usage.resolution_attempts, retry.usage.core_resolutions);
    } finally { await lab.close(); }
  }
});

test('HTTP 200 with a lost body records uncertain writes but not read-only mutations', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  const originalFetch = globalThis.fetch;
  try {
    const session = (await lab.request('/api/reuse/conversations', {})).body;
    let suffix = '/knowledge/observe';
    let committed;
    globalThis.fetch = async (input, options) => {
      const response = await originalFetch(input, options);
      if (suffix && new URL(input).pathname.endsWith(suffix)) {
        suffix = null;
        committed = await response.json();
        return new Response(new ReadableStream({ start(controller) { controller.error(new Error('lost response body')); } }), { status: response.status });
      }
      return response;
    };
    const failed = await lab.request('/api/reuse/acquire', { conversation_id: session.id });
    assert.equal(failed.status, 502);
    assert.equal(committed.state, 'candidate');
    const state = (await lab.request('/api/reuse/state', { conversation_id: session.id })).body;
    assert.equal(state.totals.unknown_mutations, 1);
    assert.equal(state.totals.observations, 0);
    assert.equal(failed.body.trace.at(-1).status, 200);
    assert.equal(failed.body.trace.at(-1).complete, false);
    await lab.client.publishKnowledge(committed.id, { validUntil: Date.now() / 1000 + 300 });
    suffix = '/knowledge/resolve';
    const read = await lab.request('/api/reuse/chat', { conversation_id: session.id, message: 'What is the return window?' });
    assert.equal(read.status, 502);
    const afterRead = (await lab.request('/api/reuse/state', { conversation_id: session.id })).body;
    assert.equal(afterRead.totals.unknown_mutations, 1);
    assert.equal(afterRead.totals.unknown_resolutions, 1);
    assert.equal(afterRead.totals.resolution_attempts, 1);
    assert.equal(afterRead.totals.core_resolutions, 0);
  } finally { globalThis.fetch = originalFetch; await lab.close(); }
});

test('conversation creation accounts lost bodies and known refusals without crossing identity or Brain', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  const originalFetch = globalThis.fetch;
  try {
    const session = (await lab.request('/api/reuse/conversations', {})).body;
    const bob = (await lab.request('/api/reuse/conversations', { identity: 'bob' })).body;
    const waiter = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' })).body;
    let mode = 'lost';
    let attempts = 0;
    let committed;
    globalThis.fetch = async (input, options) => {
      if (mode && options?.method === 'POST' && new URL(input).pathname.endsWith('/episodes')) {
        attempts += 1;
        const current = mode;
        mode = null;
        if (current === 'refused') return originalFetch(input, { ...options, headers: { ...options.headers, Authorization: 'Bearer invalid-test-token' } });
        const response = await originalFetch(input, options);
        committed = await response.json();
        return new Response(new ReadableStream({ start(controller) { controller.error(new Error('lost conversation response body')); } }), { status: response.status });
      }
      return originalFetch(input, options);
    };
    const failed = await lab.request('/api/reuse/conversations', {});
    assert.equal(failed.status, 502);
    assert.equal(attempts, 1);
    assert.equal((await lab.client.episode(committed.id)).subject, 'demo:alice');
    const snapshot = async id => (await lab.request('/api/reuse/state', { conversation_id: id })).body;
    const afterLoss = await snapshot(session.id);
    assert.equal(afterLoss.totals.http_requests, 2);
    assert.equal(afterLoss.totals.failures, 1);
    assert.equal(afterLoss.totals.unknown_mutations, 1);
    assert.equal(afterLoss.activity.at(-1).operation, 'conversation');
    assert.equal(failed.body.trace.at(-1).status, 201);
    assert.equal(failed.body.trace.at(-1).complete, false);
    for (const other of [bob, waiter]) {
      const isolated = await snapshot(other.id);
      assert.equal(isolated.totals.http_requests, 1);
      assert.equal(isolated.totals.failures, 0);
      assert.equal(isolated.totals.unknown_mutations, 0);
    }
    mode = 'refused';
    const refused = await lab.request('/api/reuse/conversations', {});
    assert.ok(refused.status >= 400);
    assert.equal(refused.body.trace.at(-1).status, 401);
    assert.equal(refused.body.trace.at(-1).complete, true);
    const afterRefusal = await snapshot(session.id);
    assert.equal(afterRefusal.totals.http_requests, 3);
    assert.equal(afterRefusal.totals.failures, 2);
    assert.equal(afterRefusal.totals.unknown_mutations, 1);
    const retry = await lab.request('/api/reuse/conversations', {});
    assert.equal(retry.status, 201);
    assert.notEqual(retry.body.episode, committed.id);
    assert.equal(retry.body.usage.http_requests, 1);
    assert.equal(retry.body.usage.failures, 0);
    assert.equal(retry.body.usage.unknown_mutations, 0);
    assert.equal((await snapshot(session.id)).totals.http_requests, 4);
    assert.equal((await lab.request('/api/reuse/conversations', { subject: 'foreign' })).status, 422);
    assert.equal((await snapshot(session.id)).totals.http_requests, 4);
  } finally { globalThis.fetch = originalFetch; await lab.close(); }
});

test('lost feedback responses retain work counters and allow the identical outcome to replay', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    let fail = true;
    const workflow = createReuseChat({ clientFor: (_brainId, trace) => new Proxy(lab.client, { get(target, property) {
      if (property === 'knowledgeFeedback') return async (...args) => {
        const result = await target.knowledgeFeedback(...args);
        trace.push({ method: 'POST', path: '/knowledge/feedback', status: fail ? 0 : 200, ms: 1 });
        if (fail) { fail = false; throw new Error('lost feedback response'); }
        return result;
      };
      const value = target[property];
      return typeof value === 'function' ? value.bind(target) : value;
    } }) });
    const now = Date.now() / 1000;
    const candidate = await lab.client.observeKnowledge({ event_id: 'feedback', source: { id: 'policy', revision: '1' }, observed_at: now,
      claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 } } }, { subject: 'demo:alice' });
    await lab.client.publishKnowledge(candidate.id, { validUntil: now + 3600 });
    const session = await workflow.newConversation({});
    const turn = await workflow.ask({ conversation_id: session.id, message: 'What is the return window?' });
    const request = { turn_id: turn.id, outcome: 'accepted' };
    await assert.rejects(workflow.feedback(request), /lost feedback/);
    const state = await workflow.sourceOperation('state', { conversation_id: session.id });
    assert.equal(state.totals.failures, 1);
    assert.equal(state.totals.unknown_mutations, 1);
    assert.equal(state.totals.http_requests, 1);
    assert.equal((await workflow.feedback(request)).result.replayed, true);
  } finally { await lab.close(); }
});

test('console restart preserves warm answers and session restrictions while confirmed reset is isolated', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel, realDemoRuntime: true });
  try {
    const session = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' })).body;
    await lab.request('/api/reuse/acquire', { conversation_id: session.id });
    await lab.request('/api/reuse/approve', { conversation_id: session.id, confirm: true });
    const request = { conversation_id: session.id, message: 'Which drink should I have with the steak?' };
    const first = (await lab.request('/api/reuse/chat', { ...request, fields: { dish: 'ribeye', allergies: 'dairy' } })).body;
    assert.equal(first.resolution.answer.drink, 'Malbec Reserve');
    const other = (await lab.request('/api/reuse/conversations', {})).body;
    const genericWaiter = (await lab.request('/api/conversations', { brain_id: 'waiter-demo', profile: lab.bootstrap.profile })).body;
    const genericSupport = (await lab.request('/api/conversations', { brain_id: 'live-demo', profile: lab.bootstrap.profile })).body;
    await lab.request('/api/reuse/acquire', { conversation_id: other.id });
    assert.equal((await lab.request('/api/reuse/reset', { brain_id: 'waiter-demo' })).status, 422);
    assert.equal((await lab.request('/api/reuse/restart', { brain_id: 'waiter-demo', confirm: true })).status, 200);
    const resumed = (await lab.request('/api/reuse/chat', request)).body;
    assert.equal(resumed.initial.decision, 'answer');
    assert.equal(resumed.resolution.answer.drink, 'Malbec Reserve');
    assert.deepEqual(resumed.resolution.evidence, first.resolution.evidence);
    assert.equal(resumed.usage.source_requests, 0);
    assert.equal((await lab.request('/api/reuse/reset', { brain_id: 'waiter-demo', confirm: true })).status, 200);
    assert.equal((await lab.request('/api/reuse/chat', request)).status, 404);
    assert.equal((await lab.request(`/api/conversations/${genericWaiter.id}`)).status, 404);
    assert.equal((await lab.request(`/api/conversations/${genericSupport.id}`)).status, 200);
    assert.equal((await lab.request('/api/reuse/approve', { conversation_id: other.id, confirm: true })).status, 200);
    const fresh = (await lab.request('/api/reuse/conversations', { brain_id: 'waiter-demo' })).body;
    assert.equal((await lab.request('/api/reuse/chat', { ...request, conversation_id: fresh.id })).body.resolution.decision, 'reason');
    assert.equal((await lab.request('/api/demo/reset', { brain_id: 'live-demo', confirm: true })).status, 200);
    assert.equal((await lab.request('/api/reuse/state', { conversation_id: other.id })).status, 404);
    assert.equal((await lab.request(`/api/conversations/${genericSupport.id}`)).status, 404);
    assert.equal((await lab.request('/api/reuse/state', { conversation_id: fresh.id })).status, 200);
  } finally { await lab.close(); }
});

test('waiter preserves declared allergies through same-session follow-ups without transferring them to a new guest', async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    await lab.request('/api/demo/setup', { brain_id: 'waiter-demo' });
    const conversation = await lab.request('/api/demo/conversations', { brain_id: 'waiter-demo' });
    const first = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: 'I have a dairy allergy. What drink pairs with Ribeye Steak?' });
    assert.equal(first.status, 201);
    assert.equal(first.body.suggestion.winner.item, 'drink:malbec');
    await lab.request('/api/demo/feedback', { turn_id: first.body.id, outcome: 'lapsed' });
    const followup = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(followup.status, 201);
    assert.ok(followup.body.suggestion.vetoed.some(item => item.item === 'drink:flat-white'));
    assert.notEqual(followup.body.suggestion.winner.item, 'drink:flat-white');
    const fresh = await lab.request('/api/demo/conversations', { brain_id: 'waiter-demo' });
    const other = await lab.request('/api/demo/chat', { conversation_id: fresh.body.id, message: 'Which drink should I have with the steak?' });
    assert.equal(other.status, 201);
    assert.ok(!other.body.evidence.some(item => item.id === 'allergen:dairy'));
  } finally { await lab.close(); }
});