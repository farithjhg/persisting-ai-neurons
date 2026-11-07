import { test } from 'node:test';
import assert from 'node:assert/strict';
import SwaggerParser from '@apidevtools/swagger-parser';
import { brainOpenApi, adapterOpenApi, assertSchema } from '../contracts.mjs';
import { defaultProfile } from '../chat.mjs';

test('published OpenAPI documents validate and cover all 41 Brain operations', async () => {
  await SwaggerParser.validate(structuredClone(brainOpenApi));
  await SwaggerParser.validate(structuredClone(adapterOpenApi));
  assert.equal(Object.values(brainOpenApi.paths).reduce((count, path) => count + Object.keys(path).length, 0), 41);
  for (const [operation, admin] of [['observe', false], ['resolve', false], ['feedback', false], ['publish', true], ['revoke', true]]) {
    const route = brainOpenApi.paths[`/v1/brains/{brain}/${admin ? 'admin/' : ''}knowledge/${operation}`].post;
    assert.deepEqual(route.security, [{ [admin ? 'AdminToken' : 'BrainToken']: [] }]);
    assert.ok(!route.parameters.some(parameter => parameter.name === 'Idempotency-Key'));
  }
  for (const operation of ['conversations', 'chat', 'feedback', 'acquire', 'approve', 'change-source', 'state', 'restart', 'reset']) assert.ok(adapterOpenApi.paths[`/api/reuse/${operation}`]?.post);
});

test('adapter request schemas reject unknown fields and keep credentials out of requests', () => {
  assertSchema('ConversationInput', { brain_id: 'support', profile: defaultProfile });
  assert.throws(() => assertSchema('ConversationInput', { brain_id: 'support', profile: defaultProfile, token: 'secret' }), /additional properties/);
  assert.throws(() => assertSchema('MessageInput', { message: '  ' }), /pattern/);
  assert.throws(() => assertSchema('FeedbackInput', { outcome: 'arbitrary' }), /allowed values/);
  assert.throws(() => assertSchema('ReuseConversationInput', { brain_id: 'support-demo', identity: 'alice', subject: 'foreign' }), /additional properties/);
  assert.throws(() => assertSchema('ReuseApprovalInput', { conversation_id: 'test', confirm: false }), /constant/);
  assert.throws(() => assertSchema('KnowledgePublishInput', { id: 'test', valid_until: 1, confidence: 1 }), /additional properties/);
});