import { randomUUID } from 'node:crypto';
import { InputError } from './seed.mjs';
import { createReuseSources, emptyUsage } from './reuse-sources.mjs';

export function inputObject(value, allowed) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(key => !allowed.includes(key))) throw new InputError('Invalid workflow fields.');
  return value;
}

function intent(brainId, message) {
  const text = message.toLowerCase().trim().replace(/[?.!]+$/, '');
  if (brainId === 'support-demo') {
    if (/^(what is the return window|how long do i have to return my order|what is the return policy)$/.test(text)) return 'returns.policy';
    if (/^(can i return (my|this) order|am i eligible for a refund|is my order eligible for (a )?return)$/.test(text)) return 'returns.eligibility';
  } else if (/^(what drink pairs (best )?with (the )?(ribeye )?steak|which drink should i have with (the )?steak|what drink do you recommend with (the )?(ribeye )?steak)$/.test(text)) return 'waiter.pairing';
  return 'demo.unsupported';
}

function fieldsFor(brainId, value = {}) {
  const allowed = brainId === 'support-demo' ? ['country', 'category', 'order_id', 'condition'] : ['dish', 'allergies'];
  inputObject(value, allowed);
  for (const field of Object.values(value)) if (typeof field !== 'string' || !field.trim() || field.length > 100) throw new InputError('Context fields must be short nonempty strings.');
  if (value.allergies && !['dairy', 'none'].includes(value.allergies)) throw new InputError('Declare dairy or explicitly no known allergies.');
  return { ...value };
}

export function createReuseChat({ clientFor }) {
  const conversations = new Map();
  const turns = new Map();
  const sources = createReuseSources();
  function conversationFor(id) {
    const conversation = conversations.get(id);
    if (!conversation) throw new InputError('Conversation unavailable.', 404);
    return conversation;
  }
  return {
    async newConversation(body) {
      inputObject(body, ['brain_id', 'identity']);
      const brainId = body.brain_id ?? 'support-demo';
      const identity = body.identity ?? 'alice';
      if (!['support-demo', 'waiter-demo'].includes(brainId) || !['alice', 'bob'].includes(identity)) throw new InputError('Choose a configured test Brain and identity.');
      if (conversations.size >= 100) throw new InputError('Session limit reached. Reset the test Brain.', 409);
      const trace = [];
      const subject = `demo:${identity}`;
      const usage = emptyUsage();
      try {
        const episode = await clientFor(brainId, trace).openEpisode('reuse-session', { subject });
        const conversation = { id: randomUUID(), brain_id: brainId, identity, subject, episode: episode.id, count: 0 };
        conversations.set(conversation.id, conversation);
        return { id: conversation.id, brain_id: brainId, identity, episode: episode.id, trace, usage };
      } catch (error) {
        usage.failures += 1;
        error.trace = trace;
        throw error;
      } finally {
        usage.http_requests = trace.length;
        usage.unknown_mutations = trace.filter(item => item.method === 'POST' && (item.complete === false || item.status === 0 || item.status >= 500)).length;
        sources.account({ brain_id: brainId, identity }, usage, 'conversation');
      }
    },
    async ask(body) {
      inputObject(body, ['conversation_id', 'message', 'fields']);
      const conversation = conversationFor(body.conversation_id);
      if (typeof body.message !== 'string' || !body.message.trim() || body.message.length > 4000) throw new InputError('Message must contain 1 to 4000 characters.');
      if (conversation.count >= 100) throw new InputError('Conversation limit reached.', 409);
      const started = performance.now();
      const trace = [];
      const usage = emptyUsage();
      const brain = clientFor(conversation.brain_id, trace);
      try {
      const episode = await brain.episode(conversation.episode);
      const previous = Object.assign({}, ...episode.records.filter(record => record.kind === 'knowledge_context').map(record => record.data.fields));
      const fields = fieldsFor(conversation.brain_id, body.fields);
      let message = body.message.trim();
      if (conversation.brain_id === 'waiter-demo') {
        if (/^i have a dairy allergy(?:[.!]\s*|$)/i.test(message)) {
          fields.allergies = 'dairy';
          message = message.replace(/^i have a dairy allergy(?:[.!]\s*|$)/i, '');
        }
        if (/\b(allerg\w*|dairy|milk|lactose|nuts?|peanuts?|sesame|shellfish|gluten|eggs?|soy)\b/i.test(message)) fields.allergies = null;
        if (previous.allergies === 'dairy' && fields.allergies === 'none') throw new InputError('Start a new conversation to clear a declared allergy.', 409);
        if (previous.allergies === null && fields.allergies != null) throw new InputError('Unresolved allergy context requires a new reviewed conversation.', 409);
      }
      const id = randomUUID();
      if (Object.keys(fields).length) await brain.record(episode.id, 'knowledge_context', { data: { fields }, idempotencyKey: `${id}:context` });
      const initial = await sources.resolve(brain, conversation, intent(conversation.brain_id, message), {}, usage);
      const resolution = initial.decision === 'refresh' ? await sources.refresh(conversation, brain, { ...previous, ...fields }, initial, usage) : initial;
      usage.http_requests = trace.length;
      const turn = { id, conversation_id: conversation.id, message: body.message, context: { ...previous, ...fields }, initial, resolution, feedback: null, trace,
        usage: { ...usage, ms: Math.round((performance.now() - started) * 100) / 100, provider: 'none' } };
      turns.set(id, { turn, conversation });
      conversation.count += 1;
      return turn;
      } catch (error) {
        usage.failures += 1;
        error.trace = trace;
        throw error;
      } finally {
        usage.http_requests = trace.length;
        usage.unknown_mutations = Math.max(usage.unknown_mutations, trace.filter(item => item.method === 'POST' && !item.path.endsWith('/knowledge/resolve') && (item.complete === false || item.status === 0 || item.status >= 500)).length);
        sources.account(conversation, usage, 'request');
      }
    },
    async feedback(body) {
      inputObject(body, ['turn_id', 'outcome', 'knowledge_id']);
      const entry = turns.get(body.turn_id);
      if (!entry || entry.turn.resolution.decision !== 'answer') throw new InputError('Answer unavailable.', 404);
      if (!['accepted', 'rejected', 'lapsed'].includes(body.outcome)) throw new InputError('Invalid feedback outcome.');
      const evidence = entry.turn.resolution.evidence;
      const target = body.knowledge_id ?? (evidence.length === 1 ? evidence[0].id : null);
      if (!evidence.some(item => item.id === target)) throw new InputError('Choose an explicit evidence item for feedback.');
      if (entry.turn.feedback && (entry.turn.feedback !== body.outcome || entry.turn.feedback_target !== target)) throw new InputError('Feedback already recorded.', 409);
      const trace = [];
      const usage = emptyUsage();
      try {
        const result = await clientFor(entry.conversation.brain_id, trace).knowledgeFeedback(entry.turn.id, target, body.outcome, { subject: entry.conversation.subject });
        entry.turn.feedback = body.outcome;
        entry.turn.feedback_target = target;
        return { result, trace, usage };
      } catch (error) {
        usage.failures += 1;
        usage.unknown_mutations = !Number.isInteger(error.status) || error.status === 0 || error.status >= 500 ? 1 : 0;
        error.trace = trace;
        throw error;
      } finally {
        usage.http_requests = trace.length;
        sources.account(entry.conversation, usage, 'feedback');
      }
    },
    async sourceOperation(operation, body) {
      inputObject(body, operation === 'change-source' ? ['conversation_id', 'confirm', 'change'] : ['conversation_id', 'confirm']);
      const session = conversationFor(body.conversation_id);
      if (['approve', 'change-source'].includes(operation) && body.confirm !== true) throw new InputError('Explicit approval is required.');
      const trace = [];
      const usage = emptyUsage();
      const brain = clientFor(session.brain_id, trace);
      let candidates;
      try {
      if (operation === 'acquire') candidates = await sources.acquire(session, brain, usage);
      else if (operation === 'approve') candidates = await sources.approve(session, brain, usage);
      else if (operation === 'change-source') await sources.change(session, brain, body.change, usage);
      usage.http_requests = trace.length;
      } catch (error) {
        usage.failures += 1;
        error.trace = trace;
        throw error;
      } finally {
        usage.http_requests = trace.length;
        usage.unknown_mutations = Math.max(usage.unknown_mutations, trace.filter(item => item.method === 'POST' && !item.path.endsWith('/knowledge/resolve') && (item.complete === false || item.status === 0 || item.status >= 500)).length);
        if (operation !== 'state') sources.account(session, usage, operation);
      }
      return { ...sources.snapshot(session), candidates, trace, usage };
    },
    reset(brainId) {
      sources.reset(brainId);
      for (const [id, conversation] of conversations) if (conversation.brain_id === brainId) conversations.delete(id);
      for (const [id, entry] of turns) if (entry.conversation.brain_id === brainId) turns.delete(id);
    },
  };
}