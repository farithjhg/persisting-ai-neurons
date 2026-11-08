import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import Ajv from 'ajv';
import { InputError } from './seed.mjs';

export const profileSchema = JSON.parse(readFileSync(new URL('./public/contracts/profile.schema.json', import.meta.url)));
export const defaultProfile = JSON.parse(readFileSync(new URL('./public/examples/support.profile.json', import.meta.url)));
const profileValidator = new Ajv({ allErrors: true }).compile(profileSchema);
export function validateProfile(profile) {
  if (!profileValidator(profile)) throw new InputError(profileValidator.errors.map(error => `${error.instancePath} ${error.message}`).join('; '));
}

const words = value => new Set(value.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []);
const texts = value => typeof value === 'string' ? [value] : Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
const own = (object, key) => Object.hasOwn(object, key) ? object[key] : undefined;

export function matchFacts(message, facts, profile) {
  const query = words(message);
  return facts.filter(fact => fact.type === profile.source_type).map(fact => {
    const values = [fact.id, ...profile.search_fields.flatMap(field => texts(own(fact.props, field)))];
    const score = Math.max(...values.map(value => {
      if (message.trim().toLowerCase() === value.toLowerCase()) return 1;
      const tokens = words(value);
      if (tokens.size === 0) return 0;
      const shared = [...tokens].filter(token => query.has(token)).length;
      return shared >= 2 ? shared / tokens.size : 0;
    }));
    return { id: fact.id, name: texts(fact.props.name)[0] ?? fact.id, score };
  }).filter(match => match.score >= profile.minimum_match).sort((left, right) => right.score - left.score || left.id.localeCompare(right.id));
}

export async function readKnowledge(client) {
  const listing = await client.facts({ limit: 1000 });
  if (listing.total > listing.facts.length) throw new InputError('This reference adapter supports at most 1000 facts. The server cannot paginate this listing; refusing incomplete retrieval.', 409);
  return listing.facts;
}

// Trust (policy trust/1). With profile.trust = { key, field }, a turn first asks the trust layer about the matched
// source, then captures the Brain's answer as a claim (origin "seed": it comes from curated facts, not a model) and
// feedback becomes a customer outcome (E4). A claim is never trusted by being captured: grounding (E1) and matured
// accepts from several subjects promote it. The subject is the conversation's pseudonym, never personal data.
const subjectOf = conversation => `console-${conversation.id}`;
const trustError = error => error?.code ?? error?.name ?? 'error';

export async function prepareTrust(client, conversation) {
  const { key, field } = conversation.profile.trust;
  try {
    await client.answerTrust({ subject: subjectOf(conversation), key, context: {} });
  } catch (error) {
    if (error?.status !== 404) throw error;
    await client.declareTrustKey(key, { fields: [field], risk: 'low', template: '{answer}' });
  }
}

export async function answer(client, conversation, message, records = []) {
  const profile = conversation.profile;
  const facts = await readKnowledge(client);
  const result = {
    id: randomUUID(), message, status: 'insufficient_knowledge', answer: 'No source fact matched this interaction profile.',
    episode_id: null, suggestion: null, source: null, evidence: [], matches: [], feedback: null, learned: [], records, trust: null,
  };
  const matches = matchFacts(message, facts, profile);
  result.matches = matches.slice(0, 10);
  if (!matches.length) return result;
  if (matches[1]?.score === matches[0].score) {
    result.status = 'ambiguous';
    result.answer = 'More than one fact matches. Select a source fact.';
    return result;
  }
  for (const record of records) {
    for (const id of record.mentions) if (!facts.some(fact => fact.id === id && !['constraint', 'signal'].includes(fact.type))) throw new InputError(`Unknown context fact: ${id}`);
  }
  const source = await client.fact(matches[0].id);
  result.source = source.id;
  result.evidence.push(source);
  if (profile.trust) {
    result.trust = { key: profile.trust.key, subject: subjectOf(conversation), decision: null, served: false, text: null, claim: null, error: null };
    try {
      const looked = await client.answerTrust({ subject: result.trust.subject, key: profile.trust.key, context: { [profile.trust.field]: source.id } });
      Object.assign(result.trust, { decision: looked.decision, claim: looked.claim ?? null, text: looked.text ?? null });
    } catch (error) { result.trust.error = trustError(error); }
  }
  const edges = source.out.filter(edge => edge.rel === profile.relation);
  const candidates = edges.filter(edge => facts.some(fact => fact.id === edge.dst && fact.type === profile.need)).map(edge => ({ item: edge.dst, prior: edge.weight }));
  if (!candidates.length) {
    result.answer = 'The selected Brain has no linked candidates for this interaction profile.';
    return result;
  }
  if (candidates.length > 200) throw new InputError('More than 200 linked candidates; narrow the interaction profile.', 409);
  const episode = await client.openEpisode('console', { context: { conversation: conversation.id, turn: result.id } });
  result.episode_id = episode.id;
  try {
    await client.record(episode.id, 'question', { data: { text: message }, mentions: [source.id], idempotencyKey: `${result.id}:question` });
    for (const [index, record] of records.entries()) {
      await client.record(episode.id, record.kind, { mentions: record.mentions, idempotencyKey: `${result.id}:context:${index}` });
    }
    const suggestion = await client.suggest(episode.id, profile.need, candidates, { for: source.id });
    result.suggestion = suggestion;
    if (!suggestion.winner) {
      result.status = 'vetoed';
      result.answer = 'No candidate passed the Brain constraints.';
      await client.closeEpisode(episode.id, 'unanswered', { idempotencyKey: `${result.id}:close` });
      return result;
    }
    const selected = await client.fact(suggestion.winner.item);
    result.evidence.push(selected);
    for (const record of records) {
      for (const id of record.mentions) if (!result.evidence.some(fact => fact.id === id)) result.evidence.push(await client.fact(id));
    }
    const rendered = profile.answer_fields.flatMap(field => texts(own(selected.props, field)))[0];
    if (!rendered) {
      result.answer = 'The selected candidate has no text in the configured answer fields.';
      await client.closeEpisode(episode.id, 'unanswered', { idempotencyKey: `${result.id}:close` });
      return result;
    }
    result.answer = rendered;
    result.status = 'answered';
    if (result.trust && !result.trust.error) {
      try {
        const claim = await client.captureTrust(profile.trust.key, { conditions: { [profile.trust.field]: source.id }, answer: rendered, origin: 'seed', subject: result.trust.subject, eventId: `${result.id}:capture` });
        result.trust.claim = claim;
        // A trusted claim serves its stored text: the same answer every time until its evidence lapses.
        if (result.trust.decision === 'trusted' && result.trust.text) { result.answer = result.trust.text; result.trust.served = true; }
      } catch (error) { result.trust.error = trustError(error); }
    }
    return result;
  } catch (error) {
    result.status = 'error';
    result.answer = 'The Brain operation failed. Inspect the episode before retrying.';
    result.error = { code: error.code ?? 'error', status: error.status ?? 500 };
    return result;
  }
}

export async function feedback(client, turn, outcome) {
  if (turn.feedback) {
    if (turn.feedback !== outcome) throw new InputError('This turn already has different feedback.', 409);
    return turn;
  }
  if (turn.status !== 'answered') throw new InputError('Only an answered turn can receive feedback.', 409);
  if (turn.feedback_pending && turn.feedback_pending !== outcome) throw new InputError('Retry the pending feedback outcome.', 409);
  turn.feedback_pending = outcome;
  await client.settle(turn.episode_id, turn.suggestion.suggestion, outcome, { idempotencyKey: `${turn.id}:settle` });
  const closed = await client.closeEpisode(turn.episode_id, outcome, { idempotencyKey: `${turn.id}:close` });
  turn.feedback = outcome;
  turn.learned = closed.learned;
  delete turn.feedback_pending;
  // Accepted and rejected answers are customer outcomes (E4) on the turn's claim; a skipped one adds no evidence.
  if (turn.trust?.claim?.id && outcome !== 'lapsed') {
    try {
      turn.trust.claim = await client.trustEvidence(turn.trust.claim.id, { kind: 'E4', outcome: outcome === 'accepted' ? 'accept' : 'reject' }, { eventId: `${turn.id}:outcome`, subject: turn.trust.subject });
    } catch (error) { turn.trust.error = trustError(error); }
  }
  return turn;
}