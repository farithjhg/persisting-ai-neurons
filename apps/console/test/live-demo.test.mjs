import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fakeDemoModel, fixture } from './support.mjs';

test('live demo starts empty, sets up its sample Brain, answers free text, and reuses explicit learning', { timeout: 30000 }, async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    assert.equal(lab.bootstrap.live_demo.available, true);
    const empty = await lab.request('/api/demo/state');
    assert.equal(empty.status, 200);
    assert.equal(empty.body.ready, false);
    assert.equal(empty.body.graph.neurons.length, 0);

    const setup = await lab.request('/api/demo/setup', {});
    assert.equal(setup.status, 200);
    assert.equal(setup.body.state.ready, true);
    assert.equal(setup.body.state.graph.neurons.length, 7);
    assert.equal(setup.body.state.graph.synapses.length, 3);
    assert.equal(setup.body.imported.status, 'complete');
    assert.ok(setup.body.trace.some(item => item.status === 404), 'Empty-state checks are visible in the setup trace');
    assert.ok(setup.body.trace.some(item => item.status >= 200 && item.status < 300));

    const conversation = await lab.request('/api/demo/conversations', {});
    const first = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: "Synchronization is slow and I'm offline. What can I try?" });
    assert.equal(first.status, 201);
    assert.equal(first.body.status, 'answered');
    assert.equal(first.body.suggestion.winner.item, 'solution:restart-app');
    assert.equal(first.body.suggestion.vetoed[0].item, 'solution:rebuild-cache');
    assert.ok(first.body.activity.neuron_ids.includes('issue:slow-sync'));
    assert.ok(first.body.activity.neuron_ids.includes('environment:offline'));
    assert.ok(first.body.activity.neuron_ids.includes('constraint:environment'));
    assert.ok(first.body.trace.some(event => event.kind === 'anthropic' && event.operation === 'Interpret question'));
    assert.ok(first.body.trace.some(event => event.path?.endsWith('/suggest')));
    assert.ok(first.body.evidence.some(fact => fact.id === 'environment:offline'));

    const blockedFollowUp = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: 'And now?' });
    assert.equal(blockedFollowUp.status, 409);
    const accepted = await lab.request('/api/demo/feedback', { turn_id: first.body.id, outcome: 'accepted' });
    assert.equal(accepted.body.learned[0].delta, 0.2);
    assert.equal(accepted.body.feedback, 'accepted');
    assert.ok(accepted.body.activity.neuron_ids.includes('signal:accepted'));

    const fresh = await lab.request('/api/demo/conversations', {});
    const beforeReuse = (await lab.request('/api/demo/state')).body.activity;
    assert.equal(beforeReuse.usage['issue:slow-sync'], 1);
    assert.equal(beforeReuse.active_ids.length, 0, 'A fresh conversation clears the active-now state');
    const reused = await lab.request('/api/demo/chat', { conversation_id: fresh.body.id, message: 'Sync is still slow. What should I try first?' });
    assert.equal(reused.body.suggestion.winner.item, 'solution:restart-app');
    assert.equal(reused.body.suggestion.ranked[0].score, 0.7);
    assert.equal(reused.body.suggestion.vetoed.length, 0);
    const activity = (await lab.request('/api/demo/state')).body.activity;
    assert.equal(activity.usage['issue:slow-sync'], 2);
    assert.equal(activity.usage['solution:restart-app'], 2);
    assert.equal(activity.usage['environment:offline'], 1);
    assert.equal(activity.usage['constraint:environment'], 1);
    assert.equal(activity.usage['signal:accepted'], 1);
    assert.equal(activity.history['issue:slow-sync'].length, 2);
    assert.notEqual(activity.history['issue:slow-sync'][0].conversation_id, activity.history['issue:slow-sync'][1].conversation_id);

    const unknownConversation = await lab.request('/api/demo/conversations', {});
    const unknown = await lab.request('/api/demo/chat', { conversation_id: unknownConversation.body.id, message: 'What is tomorrow’s weather?' });
    assert.equal(unknown.body.status, 'insufficient_knowledge');
    assert.equal(unknown.body.episode_id, null);

    // Second Brain Server: Virtual Waiter use case runs on its own isolated Brain Server
    const waiterEmpty = await lab.request('/api/demo/state?brain_id=waiter-demo');
    assert.equal(waiterEmpty.status, 200);
    assert.equal(waiterEmpty.body.brain, 'waiter-demo');
    assert.equal(waiterEmpty.body.ready, false);
    assert.equal(waiterEmpty.body.graph.neurons.length, 0);

    const waiterSetup = await lab.request('/api/demo/setup', { brain_id: 'waiter-demo' });
    assert.equal(waiterSetup.status, 200);
    assert.equal(waiterSetup.body.state.ready, true);
    assert.equal(waiterSetup.body.state.brain, 'waiter-demo');
    assert.equal(waiterSetup.body.state.graph.neurons.length, 8);

    const waiterConv = await lab.request('/api/demo/conversations', { brain_id: 'waiter-demo' });
    const waiterTurn = await lab.request('/api/demo/chat', {
      conversation_id: waiterConv.body.id,
      message: 'I have a dairy allergy. What drink do you recommend with the Ribeye Steak?',
    });
    assert.equal(waiterTurn.status, 201);
    assert.equal(waiterTurn.body.status, 'answered');
    assert.equal(waiterTurn.body.suggestion.winner.item, 'drink:malbec');
    assert.equal(waiterTurn.body.suggestion.vetoed[0].item, 'drink:flat-white');
    assert.ok(waiterTurn.body.activity.neuron_ids.includes('dish:ribeye-steak'));
    assert.ok(waiterTurn.body.activity.neuron_ids.includes('allergen:dairy'));
    assert.ok(waiterTurn.body.activity.neuron_ids.includes('constraint:allergens'));
  } finally { await lab.close(); }
});

test('live demo restart endpoint requires explicit confirmation and reset affects its own runtime only', { timeout: 30000 }, async () => {
  const lab = await fixture({ demoModel: fakeDemoModel });
  try {
    assert.equal((await lab.request('/api/demo/reset', {})).status, 422);
    const result = await lab.request('/api/demo/reset', { confirm: true });
    assert.equal(result.status, 200);
    assert.equal(result.body.graph.neurons.length, 0);
  } finally { await lab.close(); }
});

test('workspace-scoped provider errors are actionable and return only sanitized interaction traces', { timeout: 30000 }, async () => {
  const model = {
    ...fakeDemoModel,
    async interpret() {
      const error = new Error('provider error');
      error.status = 400;
      error.error = { error: { message: 'This API key is not scoped to a workspace; include a private workspace ID.' } };
      throw error;
    },
  };
  const lab = await fixture({ demoModel: model });
  try {
    await lab.request('/api/demo/setup', {});
    const conversation = await lab.request('/api/demo/conversations', {});
    const result = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: 'Why is synchronization slow?' });
    assert.equal(result.status, 503);
    assert.match(result.body.error, /ANTHROPIC_WORKSPACE_ID/);
    assert.equal(result.body.trace.find(event => event.kind === 'anthropic').provider_status, 400);
    assert.ok(!JSON.stringify(result.body).includes('private workspace ID'));
  } finally { await lab.close(); }
});

test('unavailable workspace errors explain the model-access problem without returning workspace identifiers', { timeout: 30000 }, async () => {
  const model = {
    ...fakeDemoModel,
    async interpret() {
      const error = new Error('provider error');
      error.status = 404;
      error.error = { error: { message: 'Workspace f22b1ea6-3462-4546-ae94-38aef8668c04 not found.' } };
      throw error;
    },
  };
  const lab = await fixture({ demoModel: model });
  try {
    await lab.request('/api/demo/setup', {});
    const conversation = await lab.request('/api/demo/conversations', {});
    const result = await lab.request('/api/demo/chat', { conversation_id: conversation.body.id, message: 'Why is synchronization slow?' });
    assert.equal(result.status, 503);
    assert.match(result.body.error, /selected workspace.*model API access/i);
    assert.equal(result.body.trace.find(event => event.kind === 'anthropic').provider_status, 404);
    assert.ok(!JSON.stringify(result.body).includes('f22b1ea6'));
  } finally { await lab.close(); }
});