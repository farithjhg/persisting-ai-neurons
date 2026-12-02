// The Interactions view rendered without a browser: a tiny element() builds a tree, the view's own code fills it.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createInteractions } from '../public/interactions.js';

const element = (tag, attrs = {}, ...children) => ({ tag, attrs, children: children.flat(Infinity).filter(child => child != null && child !== false), replaceChildren(...nodes) { this.children = nodes; }, get childElementCount() { return this.children.length; }, isConnected: false });
const badge = (label, style = '') => element('span', { class: `badge ${style}` }, label);
const table = (headers, rows) => element('table', {}, element('tr', {}, headers.map(h => element('th', {}, h))), rows.map(row => element('tr', {}, row.map(cell => element('td', {}, typeof cell === 'number' ? Number(cell).toFixed(3) : cell)))));
const text = node => typeof node === 'string' || typeof node === 'number' ? String(node) : (node.children ?? []).map(text).join('');
const find = (node, test) => (typeof node === 'object' && node) ? (test(node) ? [node] : []).concat(...(node.children ?? []).map(child => find(child, test))) : [];

const lesson = { id: 'item-1', key: 'verify:x', text: 'x is verified by true.', check: 'true', expect: 'pass', revision: 'abc1234', observed_at: 1, valid_until: 2e9, state: 'published', stale: [] };
const entries = [
  { ts: 1, tool: 'brain_open_episode', episode: 'session:0001', ok: true, ms: 1, args: { kind: 'session' }, result: { id: 'session:0001' } },
  { ts: 2, tool: 'brain_commit', episode: 'session:0001', ok: true, ms: 1, source: 'hook', args: { item: 'area:apps' }, result: {} },
  { ts: 3, tool: 'brain_observe_knowledge', episode: 'session:0001', ok: true, ms: 1, source: 'learn', args: { subject: 'repo', key: 'verify:x', kind: 'fact' }, result: { id: 'item-1', state: 'candidate' } },
  { ts: 4, tool: 'brain_publish_knowledge', episode: 'session:0001', ok: true, ms: 1, source: 'learn', args: { id: 'item-1' }, result: { id: 'item-1', state: 'published' } },
  { ts: 5, tool: 'brain_publish_knowledge', episode: 'session:0001', ok: false, ms: 1, source: 'learn', args: { id: 'item-2' }, error: { code: 'conflict' } },
];
const hygiene = { ok: true, findings: [], learning: { settled: 0 }, tools: { sessions: 20, tools: { brain_status: { offered: 20, calls: 5, errors: { vetoed: 2 }, last: null } } } };

async function render() {
  globalThis.window = {};
  const view = createInteractions({ element, icon: name => element('i', { name }), badge, table, api: async () => ({ configured: true, brain: 'b', journal: 'interactions.jsonl', exists: true, entries, next: 10, learned: [], hygiene, lessons: [lesson], head: 'abc1234', learned_error: null }) });
  const root = view.view();
  await new Promise(resolve => setTimeout(resolve, 0));
  return root;
}

test('each call says who made it: the agent itself, or a hook or program on its behalf', async () => {
  const root = await render();
  const sources = find(root, node => node.attrs?.['data-source']).map(node => node.attrs['data-source']);
  assert.deepEqual(sources, ['agent', 'hook', 'learn', 'learn', 'learn']);
  const agent = find(root, node => node.attrs?.['data-source'] === 'agent')[0];
  assert.match(agent.attrs.class, /\bagent\b/);
  assert.match(agent.attrs.title, /agent's own/);
});

test('a lesson observed, published and refused is visible with its key and outcome', async () => {
  const rows = find(await render(), node => node.attrs?.class === 'ix-knowledge').map(text);
  assert.equal(rows.length, 3);
  assert.match(rows[0], /Observed lesson verify:x \(subject repo\) candidate/);
  assert.match(rows[1], /Published lesson verify:x.*confirmed, published/, 'the key comes from the Lessons section by id');
  assert.match(rows[1], /x is verified by true\. now published/);
  assert.match(rows[2], /Published lesson unknown key.*refused: conflict/);
  assert.ok(!text(await render()).includes('Details not journaled for this tool'));
});

test('tool counts are integers, not weights', async () => {
  const health = find(await render(), node => node.attrs?.class === 'section ix-hygiene')[0];
  const cells = find(health, node => node.tag === 'td').map(text);
  assert.deepEqual(cells, ['brain_status', '20', '5', 'vetoed 2']);
});
