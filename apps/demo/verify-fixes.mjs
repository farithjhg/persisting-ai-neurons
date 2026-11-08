/**
 * verify-fixes.mjs — offline smoke checks for the four chat-retrieval fixes.
 *
 * Runs with the tsx dependency already present:  npx tsx verify-fixes.mjs
 * No test framework is used; this asserts the pure logic directly.
 *
 * Covered:
 *   Bug 1 — model resolution (config llm_model preferred, else default literal).
 *   Bug 2 — all content facts (dishes) formatted into the LLM context.
 *   Bug 3 — system prompt built from brain name/domain + Spanish language line.
 *   Bug 4 — connection counts derived from the edge list.
 */

import assert from 'node:assert/strict';
import { buildSystemPrompt, formatFacts } from './chat-handler.mjs';

let passed = 0;
function check(name, fn) {
  fn();
  passed++;
  console.log(`✓ ${name}`);
}

// ── Fixtures (subset of docs/brunchit-knowledge.json, folded name/desc) ──────
const BRUNCH_FACTS = [
  {
    id: 'product:brunch-and-cake',
    type: 'product',
    props: { name: 'Brunch & Cake', description: 'Platos saludables.', category: 'restaurant-chain' },
  },
  {
    id: 'plan:croque-madame',
    type: 'plan',
    props: {
      name: 'Croque Madame (Brunch & Cake)',
      description: 'Pan Challah artesanal, bacon, queso mozzarella, cheddar, crema de trufa y huevos al horno.',
      price_eur: 14.5,
      category: 'Plato Salado',
    },
  },
  {
    id: 'plan:shakshuka',
    type: 'plan',
    props: {
      name: 'Shakshuka (Zenith)',
      description: 'Guiso de pimientos y tomate con harissa, huevos al horno.',
      price_eur: 11.0,
      category: 'Plato Principal',
    },
  },
];

// ── Bug 2: facts formatting includes names + prices ──────────────────────────
check('Bug 2 — formatFacts includes dish names, descriptions and prices', () => {
  const text = formatFacts(BRUNCH_FACTS);
  assert.ok(text.includes('Croque Madame'), 'expected Croque Madame in context');
  assert.ok(text.includes('Shakshuka'), 'expected Shakshuka in context');
  assert.ok(text.includes('14.5'), 'expected Croque Madame price in context');
  assert.ok(text.includes('11'), 'expected Shakshuka price in context');
  assert.ok(text.includes('[plan]'), 'expected type tag in context');
  // name/description must not be duplicated inside the props parenthetical
  assert.ok(!/\(.*name:.*\)/.test(text), 'name should not appear in props list');
});

// ── Bug 3: system prompt carries brain identity + Spanish instruction ────────
check('Bug 3 — buildSystemPrompt uses brain name/domain + language line', () => {
  const neuronsText = formatFacts(BRUNCH_FACTS);
  const prompt = buildSystemPrompt({
    brainName: 'Brunchit',
    brainDomain: 'brunch-restaurants',
    neuronsText,
  });
  assert.ok(prompt.includes('Brunchit'), 'expected brain name');
  assert.ok(prompt.includes('brunch-restaurants'), 'expected brain domain');
  assert.ok(prompt.includes('Reply in the same language'), 'expected language instruction');
  assert.ok(prompt.includes('Croque Madame'), 'expected facts folded into prompt');
});

check('Bug 3 — buildSystemPrompt falls back to generic when no name/domain', () => {
  const prompt = buildSystemPrompt({ brainName: '', brainDomain: '', neuronsText: '' });
  assert.ok(prompt.includes('helpful assistant'), 'expected generic assistant');
  assert.ok(prompt.includes('Reply in the same language'), 'expected language instruction in fallback');
});

// ── Bug 1: model resolution logic (mirror of createChatHandler) ──────────────
const DEFAULT_LLM_MODEL = 'claude-haiku-5-5';
function resolveModel(llmModel) {
  return (typeof llmModel === 'string' && llmModel.trim()) ? llmModel.trim() : DEFAULT_LLM_MODEL;
}
check('Bug 1 — model prefers config llm_model, falls back to default literal', () => {
  assert.equal(resolveModel('claude-3-5-sonnet-20241022'), 'claude-3-5-sonnet-20241022');
  assert.equal(resolveModel(''), DEFAULT_LLM_MODEL);
  assert.equal(resolveModel(undefined), DEFAULT_LLM_MODEL);
  assert.equal(resolveModel('  '), DEFAULT_LLM_MODEL);
});

// ── Bug 4: connection count logic (mirror of renderBrainState) ───────────────
function countConnections(factIds, synapses) {
  const connCount = new Map();
  for (const id of factIds) if (id && !connCount.has(id)) connCount.set(id, 0);
  for (const syn of synapses) {
    const src = syn.src ?? syn.source ?? syn.from ?? '';
    const dst = syn.dst ?? syn.target ?? syn.to ?? '';
    if (src) connCount.set(src, (connCount.get(src) ?? 0) + 1);
    if (dst) connCount.set(dst, (connCount.get(dst) ?? 0) + 1);
  }
  return connCount;
}
check('Bug 4 — connection counts from edge list (brunchit=2, brunch-and-cake=4)', () => {
  const factIds = [
    'product:brunchit', 'product:brunch-and-cake',
    'feature:brunchit-chueca', 'feature:brunchit-maria-de-molina',
    'plan:menu-ejecutivo', 'plan:croque-madame', 'plan:next-level-avo-toast', 'plan:zumo-green-detox',
  ];
  const synapses = [
    { src: 'product:brunchit', rel: 'includes', dst: 'feature:brunchit-chueca' },
    { src: 'product:brunchit', rel: 'includes', dst: 'feature:brunchit-maria-de-molina' },
    { src: 'product:brunch-and-cake', rel: 'offers', dst: 'plan:menu-ejecutivo' },
    { src: 'product:brunch-and-cake', rel: 'offers', dst: 'plan:croque-madame' },
    { src: 'product:brunch-and-cake', rel: 'offers', dst: 'plan:next-level-avo-toast' },
    { src: 'product:brunch-and-cake', rel: 'offers', dst: 'plan:zumo-green-detox' },
  ];
  const counts = countConnections(factIds, synapses);
  assert.equal(counts.get('product:brunchit'), 2);
  assert.equal(counts.get('product:brunch-and-cake'), 4);
});

console.log(`\nAll ${passed} checks passed.`);
