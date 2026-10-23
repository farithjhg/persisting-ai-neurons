import { InputError } from './seed.mjs';

const required = { 'support-demo': ['country', 'category', 'order_id', 'condition'], 'waiter-demo': ['dish', 'allergies'] };
const keys = { 'support-demo': 'returns.eligibility', 'waiter-demo': 'waiter.pairing' };
const connectors = { 'support-demo': 'demo_returns_read', 'waiter-demo': 'demo_menu_read' };
export const emptyUsage = () => ({ llm_calls: 0, input_tokens: 0, output_tokens: 0, source_requests: 0, core_resolutions: 0, resolution_attempts: 0, unknown_resolutions: 0, observations: 0, publications: 0, revocations: 0, http_requests: 0, failures: 0, unknown_mutations: 0 });

export function createReuseSources() {
  const states = new Map();
  const pending = new Map();
  const stateFor = brainId => {
    if (!states.has(brainId)) states.set(brainId, { revision: 1, sequence: 0, days: 30, available: true, complete: true, epoch: Date.now() / 1000, items: new Map(), totals: new Map(), activity: [] });
    return states.get(brainId);
  };
  const now = () => Date.now() / 1000;
  async function observe(brain, state, claim, source, subject, scope, usage, ttl = 3600) {
    const observed = now();
    const event = { event_id: `source-${++state.sequence}`, source, observed_at: observed, claim };
    const result = await brain.observeKnowledge(event, { subject });
    usage.observations += 1;
    const item = { ...result, claim, source, subject, scope, valid_until: observed + ttl };
    state.items.set(item.id, item);
    return item;
  }
  async function approveItems(brain, state, items, usage) {
    for (const item of items) {
      if (!['candidate', 'unknown'].includes(item.state)) continue;
      if (item.source.revision !== String(state.revision)) throw new InputError('Source changed; acquire it again before approval.', 409);
      const supersedes = [...state.items.values()].filter(previous => previous.state === 'published' && previous.claim.key === item.claim.key && previous.scope === item.scope && (item.scope === 'tenant' || previous.subject === item.subject) && JSON.stringify(previous.claim.match ?? {}) === JSON.stringify(item.claim.match ?? {})).map(previous => previous.id);
      item.approval ??= { validUntil: item.valid_until, scope: item.scope, supersedes };
      const previousState = item.state;
      item.state = 'unknown';
      try {
        await brain.publishKnowledge(item.id, item.approval);
      } catch (error) {
        if (Number.isInteger(error.status) && error.status >= 400 && error.status < 500) item.state = previousState;
        else usage.unknown_mutations += 1;
        throw error;
      }
      usage.publications += 1;
      for (const id of item.approval.supersedes) state.items.get(id).state = 'superseded';
      item.state = 'published';
      item.published = true;
    }
  }
  async function acquire(session, brain, usage, includeProcedure = true) {
    const state = stateFor(session.brain_id);
    const revision = String(state.revision);
    const items = [];
    if (includeProcedure) items.push(await observe(brain, state, { key: keys[session.brain_id], kind: 'procedure', value: null, requires: required[session.brain_id], refresh: { connector: connectors[session.brain_id], fields: required[session.brain_id] } }, { id: 'demo:procedure', revision }, 'demo:source', 'tenant', usage, 86400));
    if (session.brain_id === 'support-demo') {
      usage.source_requests += 1;
      items.push(await observe(brain, state, { key: 'returns.policy', kind: 'fact', value: { days: state.days, conditions: ['unused'] }, match: { country: 'ES', category: 'standard' } }, { id: 'demo:policy', revision }, 'demo:source', 'tenant', usage));
      usage.source_requests += 1;
      const orderId = session.identity === 'alice' ? 'ORDER-A' : 'ORDER-B';
      const delivered = state.epoch - (session.identity === 'alice' ? 7 : 45) * 86400;
      items.push(await observe(brain, state, { key: 'returns.order', kind: 'fact', value: { delivered_at: delivered, country: 'ES', category: 'standard' }, match: { order_id: orderId } }, { id: `demo:order:${session.identity}`, revision }, session.subject, 'subject', usage, 300));
    } else {
      usage.source_requests += 1;
      const drinks = [
        { id: 'flat-white', name: 'Flat White', allergens: ['dairy'], available: state.available, score: 0.65 },
        { id: 'malbec', name: 'Malbec Reserve', allergens: [], available: state.available, score: 0.6 },
        { id: 'oat-latte', name: 'Oat Milk Latte', allergens: [], available: state.available, score: 0.5 },
      ];
      items.push(await observe(brain, state, { key: 'waiter.menu', kind: 'fact', value: { drinks, allergen_information_complete: state.complete }, match: { dish: 'ribeye' } }, { id: 'demo:menu', revision }, 'demo:source', 'tenant', usage, 300));
    }
    pending.set(session.id, { brainId: session.brain_id, ids: items.map(item => item.id) });
    return items;
  }
  async function resolve(brain, session, key, fields, usage) {
    usage.resolution_attempts += 1;
    try {
      const result = await brain.resolveKnowledge({ key, context: fields, episode: session.episode }, { subject: session.subject });
      usage.core_resolutions += 1;
      return result;
    } catch (error) {
      if (!Number.isInteger(error.status) || error.status === 0 || error.status >= 500) usage.unknown_resolutions += 1;
      throw error;
    }
  }
  return {
    resolve,
    async acquire(session, brain, usage) { return acquire(session, brain, usage); },
    async approve(session, brain, usage) {
      const state = stateFor(session.brain_id);
      const items = (pending.get(session.id)?.ids ?? []).map(id => state.items.get(id));
      if (!items.length) throw new InputError('Acquire source evidence first.', 409);
      await approveItems(brain, state, items, usage);
      return items;
    },
    async refresh(session, brain, fields, initial, usage) {
      if (initial.refresh?.connector !== connectors[session.brain_id] || JSON.stringify(initial.refresh.fields) !== JSON.stringify(required[session.brain_id])) return initial;
      const state = stateFor(session.brain_id);
      const sourceKeys = session.brain_id === 'support-demo' ? ['returns.policy', 'returns.order'] : ['waiter.menu'];
      const readSources = async () => {
        const results = [];
        for (const key of sourceKeys) results.push(await resolve(brain, session, key, fields, usage));
        return results;
      };
      let sources = await readSources();
      if (sources.some(source => source.decision !== 'answer')) {
        const acquired = await acquire(session, brain, usage, false);
        await approveItems(brain, state, acquired, usage);
        sources = await readSources();
      }
      if (sources.some(source => source.decision !== 'answer')) return initial;
      let value;
      let validUntil = Math.min(...sources.flatMap(source => source.evidence.map(item => item.valid_until)));
      if (session.brain_id === 'support-demo') {
        const [policy, order] = sources.map(source => source.answer);
        if (order.country !== fields.country || order.category !== fields.category) return initial;
        const deadline = order.delivered_at + policy.days * 86400;
        const eligible = now() < deadline && policy.conditions.includes(fields.condition);
        if (eligible) validUntil = Math.min(validUntil, deadline);
        value = { eligible, return_days: policy.days, order_id: fields.order_id, deadline };
      } else {
        const menu = sources[0].answer;
        if (menu.allergen_information_complete !== true || !['dairy', 'none'].includes(fields.allergies)) return initial;
        const choices = menu.drinks.filter(drink => drink.available && (fields.allergies === 'none' || !drink.allergens.includes(fields.allergies))).sort((first, second) => second.score - first.score);
        value = { drink: choices[0]?.name ?? null, available: choices.length > 0, restriction: fields.allergies, source_mode: 'simulated' };
      }
      const dependencies = [...new Map(sources.flatMap(source => source.evidence.map(item => [item.id, { id: item.id, revision: item.revision }]))).values()];
      const match = Object.fromEntries(required[session.brain_id].map(field => [field, fields[field]]));
      const derived = await observe(brain, state, { key: keys[session.brain_id], kind: 'fact', value, match, dependencies }, { id: `demo:derived:${session.identity}`, revision: String(state.revision) }, session.subject, 'subject', usage, Math.max(0, validUntil - now()));
      derived.valid_until = validUntil;
      await approveItems(brain, state, [derived], usage);
      return resolve(brain, session, keys[session.brain_id], fields, usage);
    },
    async change(session, brain, change, usage) {
      const allowed = session.brain_id === 'support-demo' ? ['short-window', 'standard-window', 'invalidate'] : ['unavailable', 'available', 'incomplete', 'invalidate'];
      if (!allowed.includes(change)) throw new InputError('Unknown source change.');
      const state = stateFor(session.brain_id);
      for (const item of state.items.values()) if (['published', 'unknown'].includes(item.state) && item.claim.kind !== 'procedure') {
        await brain.revokeKnowledge(item.id);
        usage.revocations += 1;
        item.state = 'revoked';
      }
      state.revision += 1;
      if (change === 'short-window') state.days = 3;
      if (change === 'standard-window') state.days = 30;
      if (change === 'unavailable') state.available = false;
      if (change === 'available') { state.available = true; state.complete = true; }
      if (change === 'incomplete') state.complete = false;
    },
    account(session, usage, operation) {
      const state = stateFor(session.brain_id);
      if (!state.totals.has(session.identity)) state.totals.set(session.identity, emptyUsage());
      const totals = state.totals.get(session.identity);
      for (const key of Object.keys(totals)) totals[key] += usage[key] ?? 0;
      state.activity.push({ operation, usage: { ...usage }, identity: session.identity });
      if (state.activity.length > 50) state.activity.shift();
    },
    snapshot(session) {
      const state = stateFor(session.brain_id);
      const ownPending = pending.get(session.id)?.ids ?? [];
      const items = [...state.items.values()].filter(item => (item.scope === 'tenant' && item.published === true) || item.subject === session.subject || ownPending.includes(item.id));
      return { source_mode: 'simulated', revision: state.revision, totals: { ...(state.totals.get(session.identity) ?? emptyUsage()) }, items: items.map(item => ({ ...item, state: item.state === 'published' && item.valid_until <= now() ? 'expired' : item.state })), activity: state.activity.filter(item => item.identity === session.identity) };
    },
    reset(brainId) {
      for (const [id, entry] of pending) if (entry.brainId === brainId) pending.delete(id);
      states.delete(brainId);
    },
  };
}