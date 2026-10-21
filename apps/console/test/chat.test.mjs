import { test } from 'node:test';
import assert from 'node:assert/strict';
import { answer, feedback, defaultProfile, matchFacts, validateProfile } from '../chat.mjs';

const issue = { id: 'issue:slow-sync', type: 'issue', props: { name: 'Application sync is slow' }, out: [{ rel: 'helps_with', dst: 'solution:restart', weight: 1 }] };
const solution = { id: 'solution:restart', type: 'solution', props: { name: 'Restart the application', instructions: '<b>Stored text, not executable HTML</b>' }, out: [] };
const conversation = { id: 'conversation:test', profile: defaultProfile };
function api() {
  const calls = [];
  return {
    calls, facts: async () => ({ total: 2, facts: [issue, solution] }), fact: async id => id === issue.id ? issue : solution,
    openEpisode: async () => { calls.push('open'); return { id: 'episode:one' }; }, record: async () => ({}),
    suggest: async () => ({ suggestion: 'suggestion:one', winner: { item: solution.id, prior: 1, learned: 0, score: 1 }, ranked: [], vetoed: [] }),
    settle: async () => { calls.push('settle'); },
    closeEpisode: async () => { calls.push('close'); return { learned: [{ delta: 0.2 }] }; },
  };
}

test('validates profiles and matches exact IDs or multiword overlap without outside knowledge', () => {
  validateProfile(defaultProfile);
  assert.throws(() => validateProfile({ ...defaultProfile, minimum_match: 0 }), /minimum/);
  assert.equal(matchFacts('issue:slow-sync', [issue], defaultProfile)[0].id, issue.id);
  assert.equal(matchFacts('sync is slow', [issue], defaultProfile)[0].id, issue.id);
  assert.deepEqual(matchFacts('weather today', [issue], defaultProfile), []);
});

test('returns only stored answer text and applies explicit feedback once', async () => {
  const client = api();
  const turn = await answer(client, conversation, 'sync is slow');
  assert.equal(turn.answer, solution.props.instructions);
  assert.equal(turn.evidence.length, 2);
  assert.deepEqual(client.calls, ['open']);
  await feedback(client, turn, 'accepted');
  await feedback(client, turn, 'accepted');
  assert.deepEqual(client.calls, ['open', 'settle', 'close']);
  await assert.rejects(feedback(client, turn, 'rejected'), /different feedback/);
});

test('unknown and ambiguous questions make no episode writes', async () => {
  const client = api();
  assert.equal((await answer(client, conversation, 'weather today')).status, 'insufficient_knowledge');
  client.facts = async () => ({ total: 2, facts: [issue, { ...issue, id: 'issue:other' }] });
  assert.equal((await answer(client, conversation, 'sync is slow')).status, 'ambiguous');
  assert.deepEqual(client.calls, []);
});

test('vetoes and truncated knowledge fail closed', async () => {
  const client = api();
  client.suggest = async () => ({ suggestion: null, winner: null, ranked: [], vetoed: [{ item: solution.id, reason: 'constraint:test' }] });
  assert.equal((await answer(client, conversation, 'sync is slow')).status, 'vetoed');
  client.facts = async () => ({ total: 1001, facts: [issue] });
  await assert.rejects(answer(client, conversation, 'sync is slow'), /incomplete retrieval/);
});

test('failed closing preserves the pending feedback for safe same-outcome retry', async () => {
  const client = api();
  const turn = await answer(client, conversation, 'sync is slow');
  client.closeEpisode = async () => { throw new Error('unreachable'); };
  await assert.rejects(feedback(client, turn, 'accepted'), /unreachable/);
  await assert.rejects(feedback(client, turn, 'rejected'), /pending/);
  assert.equal(turn.feedback, null);
});

test('a second domain uses its own types, relation and property names without code changes', async () => {
  const client = api();
  const problem = { id: 'problem:fractions', type: 'problem', props: { question: 'How do fractions work?' }, out: [{ rel: 'explained_by', dst: 'lesson:fractions', weight: 0.8 }] };
  const lesson = { id: 'lesson:fractions', type: 'lesson', props: { body: 'A fraction represents a part of a whole.' }, out: [] };
  client.facts = async () => ({ total: 2, facts: [problem, lesson] });
  client.fact = async id => id === problem.id ? problem : lesson;
  client.suggest = async (episode, need, candidates, options) => {
    assert.equal(need, 'lesson');
    assert.deepEqual(candidates, [{ item: lesson.id, prior: 0.8 }]);
    assert.equal(options.for, problem.id);
    return { suggestion: 'suggestion:lesson', winner: { item: lesson.id, prior: 0.8, learned: 0, score: 0.8 }, ranked: [], vetoed: [] };
  };
  const tutor = { id: 'tutor', profile: { ...defaultProfile, source_type: 'problem', relation: 'explained_by', need: 'lesson', search_fields: ['question'], answer_fields: ['body'] } };
  assert.equal((await answer(client, tutor, 'How do fractions work?')).answer, lesson.props.body);
});