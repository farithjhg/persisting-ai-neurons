import { test } from 'node:test';
import assert from 'node:assert/strict';
import { episodes, learningSummary, duration, sourceLabel, NO_EPISODE } from '../public/interactions-model.js';

const E = 'session:0001';
const at = (ts, tool, extra = {}) => ({ ts, tool, episode: E, ok: true, ms: 1, ...extra });
const opened = at(100, 'brain_open_episode', { args: { kind: 'session' }, result: { id: E, kind: 'session' }, source: 'hook' });
const suggest = (ts, id, area) => at(ts, 'brain_suggest', { args: { need: 'checks', for: area }, result: { suggestion: id, winner: { item: 'check:brain-tests' } } });
const settle = (ts, id, outcome) => at(ts, 'brain_settle', { args: { suggestion: id, outcome } });
const close = ts => at(ts, 'brain_close_episode', { args: { outcome: 'ended' }, result: { learned: [{ src: 'area:neurons', relation: 'verified_by', dst: 'check:brain-tests', signal: 'signal:check-caught', delta: 0.5 }] }, source: 'hook' });

test('a suggestion settled in the episode keeps its outcome; an unsettled one is pending, then lapses at close', () => {
  const calls = [opened, suggest(110, 's1', 'area:neurons'), settle(120, 's1', 'accepted'), suggest(130, 's2', 'area:docs')];
  let [group] = episodes(calls);
  assert.deepEqual(group.suggestions.map(s => [s.id, s.fate]), [['s1', 'accepted'], ['s2', 'pending']]);
  assert.equal(group.status, 'open');
  [group] = episodes([...calls, close(1420)]);
  assert.deepEqual(group.suggestions.map(s => [s.id, s.fate, s.for, s.winner]), [['s1', 'accepted', 'area:neurons', 'check:brain-tests'], ['s2', 'lapsed', 'area:docs', 'check:brain-tests']]);
  assert.equal(group.status, 'closed');
  assert.equal(group.outcome, 'ended');
  assert.equal(group.learned.length, 1);
});

test('an episode knows when it ran, its kind, its vetoes and who made its calls', () => {
  const veto = at(200, 'brain_commit', { ok: false, args: { item: 'area:harness-gate' }, error: { code: 'vetoed' }, source: 'hook' });
  const [group] = episodes([opened, veto, suggest(300, 's1', 'area:docs'), close(1420)]);
  assert.equal(group.kind, 'session');
  assert.equal(group.first, 100);
  assert.equal(group.duration, 1320);
  assert.equal(group.vetoes, 1);
  assert.deepEqual(group.sources, { hook: 3, agent: 1 });
  assert.equal(sourceLabel(group.sources), '1 agent · 3 hook');
});

test('episodes are newest first; calls outside an episode are grouped without a status', () => {
  const older = { ...opened, episode: 'session:0000', ts: 10 };
  const stray = { ts: 50, tool: 'brain_status', ok: true, ms: 1 };
  const groups = episodes([older, stray, opened]);
  assert.deepEqual(groups.map(g => g.id), [E, NO_EPISODE, 'session:0000']);
  assert.equal(groups[1].status, '');
  assert.deepEqual(groups[1].suggestions, []);
});

test('a failed suggest or settle neither creates nor settles a suggestion', () => {
  const failedSuggest = at(110, 'brain_suggest', { ok: false, args: { need: 'checks' }, error: { code: 'bad_request' } });
  const failedSettle = { ...settle(120, 's1', 'accepted'), ok: false, error: { code: 'already_settled' } };
  const [group] = episodes([opened, failedSuggest, suggest(115, 's1', 'area:docs'), failedSettle, close(200)]);
  assert.deepEqual(group.suggestions.map(s => s.fate), ['lapsed']);
});

test('the learning summary counts every suggestion by fate', () => {
  const a = episodes([opened, suggest(110, 's1', 'area:x'), settle(111, 's1', 'rejected'), suggest(112, 's2', 'area:x'), close(120)]);
  const b = episodes([{ ...opened, episode: 'session:0002' }, { ...suggest(130, 's3', 'area:y'), episode: 'session:0002' }]);
  assert.deepEqual(learningSummary([...a, ...b]), { accepted: 0, rejected: 1, pending: 1, lapsed: 1, total: 3 });
});

test('durations read naturally', () => {
  assert.deepEqual([0, 45, 59.6, 90, 1320, 3600, 11100, 86400, 187200].map(duration),
    ['0 s', '45 s', '1 min', '2 min', '22 min', '1 h', '3 h 5 min', '1 d', '2 d 4 h']);
});
