import { test } from 'node:test';
import assert from 'node:assert/strict';
import SwaggerParser from '@apidevtools/swagger-parser';
import { brainOpenApi, adapterOpenApi, assertSchema } from '../contracts.mjs';
import { defaultProfile } from '../chat.mjs';

test('published OpenAPI documents validate and cover all 24 Brain operations', async () => {
  await SwaggerParser.validate(structuredClone(brainOpenApi));
  await SwaggerParser.validate(structuredClone(adapterOpenApi));
  assert.equal(Object.values(brainOpenApi.paths).reduce((count, path) => count + Object.keys(path).length, 0), 24);
});

test('adapter request schemas reject unknown fields and keep credentials out of requests', () => {
  assertSchema('ConversationInput', { brain_id: 'support', profile: defaultProfile });
  assert.throws(() => assertSchema('ConversationInput', { brain_id: 'support', profile: defaultProfile, token: 'secret' }), /additional properties/);
  assert.throws(() => assertSchema('MessageInput', { message: '  ' }), /pattern/);
  assert.throws(() => assertSchema('FeedbackInput', { outcome: 'arbitrary' }), /allowed values/);
});