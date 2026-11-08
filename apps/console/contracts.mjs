import { writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import Ajv from 'ajv';
import { seedSchema, InputError } from './seed.mjs';
import { profileSchema } from './chat.mjs';

const text = { type: 'string' };
const number = { type: 'number' };
const boolean = { type: 'boolean' };
const object = { type: 'object', additionalProperties: true };
const list = items => ({ type: 'array', items });
const ref = name => ({ $ref: `#/definitions/${name}` });
const nullable = schema => ({ anyOf: [schema, { type: 'null' }] });
const shape = (properties, required = Object.keys(properties), additionalProperties = true) => ({ type: 'object', properties, required, additionalProperties });
const id = seedSchema.definitions.id;
const enumText = values => ({ type: 'string', enum: values });

function inline(schema, definitions = schema.definitions) {
  if (Array.isArray(schema)) return schema.map(item => inline(item, definitions));
  if (!schema || typeof schema !== 'object') return schema;
  if (schema.$ref?.startsWith('#/definitions/')) return inline(definitions[schema.$ref.split('/').at(-1)], definitions);
  return Object.fromEntries(Object.entries(schema).filter(([key]) => !['$schema', '$id', 'definitions'].includes(key)).map(([key, value]) => [key, inline(value, definitions)]));
}

const constraintInput = inline(seedSchema.definitions.constraint, seedSchema.definitions);
delete constraintInput.properties.id;
constraintInput.required = ['shape', 'owner'];
const signalInput = inline(seedSchema.definitions.signal, seedSchema.definitions);
delete signalInput.properties.id;
signalInput.required = ['on', 'relation', 'delta'];

export const schemas = {
  Error: shape({ error: text, code: text, item: text, reason: text }, ['error', 'code']),
  Health: shape({ ok: { const: true } }),
  BrainInfo: shape({ brain: text, version: text, stats: { type: 'object', additionalProperties: shape({ nodes: number, edges: number }) }, open_episodes: number }),
  Candidate: shape({ item: id, prior: number }, ['item'], false),
  Ranked: shape({ item: text, prior: number, learned: number, score: number }),
  Veto: shape({ item: text, reason: text }),
  Conflict: shape({ commitment: text, item: text, reason: text }),
  Learned: shape({ signal: text, src: text, relation: text, dst: text, delta: number }),
  Suggestion: shape({ id: text, item: text, for: nullable(text), need: text, score: number, outcome: nullable(enumText(['accepted', 'rejected', 'lapsed'])), at: number, settled_at: nullable(number) }),
  Commitment: shape({ id: text, item: text, qty: { type: 'integer', minimum: 1 }, status: enumText(['committed', 'withdrawn']), suggestion: nullable(text), at: number }),
  EpisodeRecord: shape({ id: text, kind: text, data: object, mentions: list(text), at: number }),
  Episode: shape({ id: text, kind: text, status: enumText(['open', 'closed']), outcome: nullable(text), opened_at: number, closed_at: nullable(number), subject: nullable(text), props: object, pending_suggestion: nullable(text), suggestions: list(ref('Suggestion')), commitments: list(ref('Commitment')), records: list(ref('EpisodeRecord')) }),
  OpenEpisode: shape({ kind: text, context: object, subject: text }, ['kind'], false),
  RecordInput: shape({ kind: text, data: object, mentions: list(text) }, ['kind'], false),
  RecordResult: shape({ record: text, conflicts: list(ref('Conflict')), replayed: { const: true } }, ['record', 'conflicts']),
  SuggestInput: shape({ need: text, candidates: { ...list(ref('Candidate')), maxItems: 200 }, for: text }, ['need', 'candidates'], false),
  SuggestResult: shape({ suggestion: nullable(text), winner: nullable(ref('Ranked')), ranked: list(ref('Ranked')), vetoed: list(ref('Veto')) }),
  CommitInput: shape({ item: text, qty: { type: 'integer', minimum: 1, maximum: 9007199254740991 } }, ['item'], false),
  CommitResult: shape({ commitment: ref('Commitment'), replayed: { const: true } }, ['commitment']),
  SettleInput: shape({ outcome: enumText(['accepted', 'rejected', 'lapsed']) }, ['outcome'], false),
  SettleResult: shape({ suggestion: text, outcome: enumText(['accepted', 'rejected', 'lapsed']), replayed: { const: true } }, ['suggestion', 'outcome']),
  CloseInput: shape({ outcome: text }, ['outcome'], false),
  CloseResult: shape({ episode: text, learned: list(ref('Learned')), replayed: { const: true } }, ['episode', 'learned']),
  FactInput: shape({ type: id, props: object }, ['type'], false),
  Fact: shape({ id: text, type: text, layer: { const: 'fact' }, props: object }),
  SynapseOut: shape({ rel: text, dst: text, weight: number, props: object }),
  SynapseIn: shape({ src: text, rel: text, weight: number, props: object }),
  FactWithSynapses: { allOf: [ref('Fact'), shape({ out: list(ref('SynapseOut')), in: list(ref('SynapseIn')) })] },
  FactList: shape({ facts: list(ref('Fact')), total: number }),
  SynapseInput: shape({ weight: number, props: object }, [], false),
  Synapse: shape({ src: text, rel: text, dst: text, layer: { const: 'fact' }, weight: number, props: object }),
  ConstraintInput: constraintInput,
  Constraint: shape({ id: text, shape: text, owner: text, engine: text, enforced: boolean }, ['id', 'shape', 'enforced']),
  SignalInput: signalInput,
  Signal: shape({ id: text, on: enumText(['accepted', 'rejected', 'committed']), relation: text, delta: number, src: nullable(text) }),
  Deleted: shape({ deleted: text, existed: boolean }),
  Seed: inline(seedSchema),
  Profile: inline(profileSchema),
  Connection: shape({ id: text, label: text, brain: text, base_url: text }),
  Trace: shape({ method: text, path: text, status: { type: 'integer' }, ms: number }),
  Turn: shape({ id: text, message: text, status: enumText(['answered', 'insufficient_knowledge', 'ambiguous', 'vetoed', 'error']), answer: text, episode_id: nullable(text), suggestion: nullable(ref('SuggestResult')), source: nullable(text), evidence: list(ref('FactWithSynapses')), matches: list(shape({ id: text, name: text, score: number })), feedback: nullable(enumText(['accepted', 'rejected', 'lapsed'])), learned: list(ref('Learned')), records: list(ref('ContextRecord')), trace: list(ref('Trace')), feedback_trace: list(ref('Trace')), error: object }, ['id', 'message', 'status', 'answer', 'episode_id', 'suggestion', 'source', 'evidence', 'matches', 'feedback', 'learned', 'records']),
  ContextRecord: shape({ kind: id, mentions: { ...list(id), maxItems: 50, minItems: 1, uniqueItems: true } }, ['kind', 'mentions'], false),
  ConversationInput: shape({ brain_id: id, profile: ref('Profile') }, ['brain_id', 'profile'], false),
  Conversation: shape({ id: text, brain_id: text, profile: ref('Profile'), turns: list(ref('Turn')) }),
  MessageInput: shape({ message: { type: 'string', minLength: 1, maxLength: 4000, pattern: '\\S' }, records: { ...list(ref('ContextRecord')), maxItems: 20 } }, ['message'], false),
  FeedbackInput: shape({ outcome: enumText(['accepted', 'rejected', 'lapsed']) }, ['outcome'], false),
  DemoTrace: shape({ kind: text, operation: text, model: text, method: text, path: text, status: { anyOf: [{ type: 'integer' }, enumText(['ok', 'error'])] }, provider_status: { anyOf: [text, { type: 'integer' }] }, ms: number, usage: object, group: text }, [], true),
  NeuronUse: shape({ turn_id: text, conversation_id: text, message: text, roles: list(text), at: number }),
  NeuronActivity: shape({ active_ids: list(text), usage: { type: 'object', additionalProperties: { type: 'integer', minimum: 0 } }, history: { type: 'object', additionalProperties: list(ref('NeuronUse')) } }),
  DemoTurnActivity: shape({ neuron_ids: list(text), roles: { type: 'object', additionalProperties: list(text) } }),
  DemoTurn: shape({ id: text, message: text, status: enumText(['answered', 'insufficient_knowledge', 'vetoed', 'error']), answer: text, episode_id: nullable(text), conversation_id: text, source: nullable(text), evidence: list(ref('FactWithSynapses')), suggestion: nullable(ref('SuggestResult')), feedback: nullable(enumText(['accepted', 'rejected', 'lapsed'])), learned: list(ref('Learned')), activity: ref('DemoTurnActivity'), trace: list(ref('DemoTrace')), feedback_trace: list(ref('Trace')) }, ['id', 'message', 'status', 'answer', 'episode_id', 'source', 'evidence', 'suggestion', 'feedback', 'learned', 'activity', 'trace']),
  DemoConversation: shape({ id: text, brain_id: text, turns: list(ref('DemoTurn')) }, ['id', 'turns']),
  DemoChatInput: shape({ conversation_id: text, message: { type: 'string', minLength: 1, maxLength: 4000, pattern: '\\S' } }, ['conversation_id', 'message'], false),
  DemoFeedbackInput: shape({ turn_id: text, outcome: enumText(['accepted', 'rejected', 'lapsed']) }, ['turn_id', 'outcome'], false),
  DemoResetInput: shape({ confirm: { const: true }, brain_id: text }, ['confirm'], false),
  LiveDemoState: shape({ brain_id: text, brain: text, base_url: text, label: text, status: ref('BrainInfo'), graph: shape({ neurons: list(ref('FactWithSynapses')), synapses: list(ref('Synapse')), constraints: list(ref('Constraint')), signals: list(ref('Signal')) }), activity: ref('NeuronActivity'), ready: boolean, trace: list(ref('Trace')) }, ['brain', 'status', 'graph', 'activity', 'ready', 'trace']),
  LiveDemoSetup: shape({ imported: ref('ImportResult'), trace: list(ref('Trace')), state: ref('LiveDemoState') }),
  PreviewInput: shape({ seed: ref('Seed') }, ['seed'], false),
  ImportInput: shape({ preview_id: text, allow_replace: boolean }, ['preview_id', 'allow_replace'], false),
  Operation: shape({ kind: enumText(['facts', 'synapses', 'constraints', 'signals']), key: text, id: text, body: object, action: enumText(['create', 'replace']), before: nullable(object) }, ['kind', 'key', 'body', 'action', 'before']),
  Preview: shape({ id: text, operations: list(ref('Operation')), warnings: list(text), fingerprint: text, replacements: { type: 'integer' }, expires_at: number, trace: list(ref('Trace')) }),
  ImportResult: shape({ status: enumText(['complete', 'partial']), completed: list(shape({ kind: text, key: text, action: text, result: object })), failed: nullable(shape({ kind: text, key: text, code: text, effect: enumText(['unknown', 'rejected']) })), unattempted: list(shape({ kind: text, key: text })), trace: list(ref('Trace')) }, ['status', 'completed', 'failed', 'unattempted']),
  Knowledge: shape({ facts: list(ref('Fact')), constraints: list(ref('Constraint')), signals: list(ref('Signal')), trace: list(ref('Trace')) }),
};

Object.assign(schemas, {
  KnowledgeSource: shape({ id: text, revision: text }, ['id', 'revision'], false),
  KnowledgeRefresh: shape({ connector: { type: 'string', pattern: '^[A-Za-z][A-Za-z0-9_-]*$' }, fields: { ...list(text), maxItems: 64, uniqueItems: true } }, ['connector', 'fields'], false),
  KnowledgeContext: { type: 'object', additionalProperties: { anyOf: [text, number, boolean, { type: 'null' }] } },
  KnowledgeClaim: { oneOf: ['fact', 'procedure'].map(kind => shape({ key: text, kind: { const: kind }, value: kind === 'fact' ? object : { type: 'null' }, requires: { ...list(text), maxItems: 64, uniqueItems: true }, match: ref('KnowledgeContext'), dependencies: { ...list(ref('KnowledgeSource')), maxItems: 16, uniqueItems: true }, refresh: kind === 'fact' ? { type: 'null' } : ref('KnowledgeRefresh') }, kind === 'fact' ? ['key', 'kind', 'value'] : ['key', 'kind', 'value', 'refresh'], false)) },
  KnowledgeEvent: shape({ event_id: text, source: ref('KnowledgeSource'), observed_at: number, claim: ref('KnowledgeClaim') }, ['event_id', 'source', 'observed_at', 'claim'], false),
  KnowledgeRequest: shape({ key: text, context: ref('KnowledgeContext'), episode: text, candidate_ids: { ...list(text), maxItems: 64, uniqueItems: true } }, ['key'], false),
  KnowledgeObserveInput: shape({ event: ref('KnowledgeEvent'), subject: text }, ['event', 'subject'], false),
  KnowledgeResolveInput: shape({ request: ref('KnowledgeRequest'), subject: text }, ['request', 'subject'], false),
  KnowledgePublishInput: shape({ id: text, valid_until: number, scope: enumText(['subject', 'tenant']), supersedes: { ...list(text), maxItems: 64, uniqueItems: true } }, ['id', 'valid_until'], false),
  KnowledgeRevokeInput: shape({ id: text }, ['id'], false),
  KnowledgeFeedbackInput: shape({ event_id: text, id: text, subject: text, outcome: enumText(['accepted', 'rejected', 'lapsed']) }, ['event_id', 'id', 'subject', 'outcome'], false),
  KnowledgeCandidate: shape({ id: text, state: { const: 'candidate' }, replayed: boolean }),
  KnowledgePublished: shape({ id: text, state: { const: 'published' }, replayed: boolean }),
  KnowledgeRevoked: shape({ id: text, state: { const: 'revoked' }, replayed: boolean }),
  KnowledgeFeedback: shape({ id: text, outcome: enumText(['accepted', 'rejected', 'lapsed']), replayed: boolean }),
  KnowledgeEvidence: shape({ id: text, revision: text, source: ref('KnowledgeSource'), valid_until: number }),
  KnowledgeResolution: { oneOf: ['answer', 'refresh', 'clarify', 'reason'].map(decision => shape({ decision: { const: decision }, answer: decision === 'answer' ? object : { type: 'null' }, missing: { ...list(text), ...(decision === 'clarify' ? { minItems: 1 } : { maxItems: 0 }) }, refresh: decision === 'refresh' ? ref('KnowledgeRefresh') : { type: 'null' }, evidence: list(ref('KnowledgeEvidence')), usage: shape({ core_resolutions: { const: 1 }, llm_calls: { const: 0 } }) })) },
  ReuseConversationInput: shape({ brain_id: enumText(['support-demo', 'waiter-demo']), identity: enumText(['alice', 'bob']) }, [], false),
  ReuseFields: { type: 'object', properties: Object.fromEntries(['country', 'category', 'order_id', 'condition', 'dish', 'allergies'].map(key => [key, key === 'allergies' ? enumText(['dairy', 'none']) : { type: 'string', minLength: 1, maxLength: 100, pattern: '\\S' }])), additionalProperties: false },
  ReuseChatInput: shape({ conversation_id: text, message: { type: 'string', minLength: 1, maxLength: 4000, pattern: '\\S' }, fields: ref('ReuseFields') }, ['conversation_id', 'message'], false),
  ReuseFeedbackInput: shape({ turn_id: text, knowledge_id: text, outcome: enumText(['accepted', 'rejected', 'lapsed']) }, ['turn_id', 'outcome'], false),
  ReuseSourceInput: shape({ conversation_id: text, confirm: boolean }, ['conversation_id'], false),
  ReuseApprovalInput: shape({ conversation_id: text, confirm: { const: true } }, ['conversation_id', 'confirm'], false),
  ReuseChangeInput: shape({ conversation_id: text, confirm: { const: true }, change: enumText(['short-window', 'standard-window', 'invalidate', 'unavailable', 'available', 'incomplete']) }, ['conversation_id', 'confirm', 'change'], false),
  ReuseLifecycleInput: shape({ brain_id: enumText(['support-demo', 'waiter-demo']), confirm: { const: true } }, ['brain_id', 'confirm'], false),
  ReuseUsage: shape({ ...Object.fromEntries(['llm_calls', 'input_tokens', 'output_tokens', 'source_requests', 'core_resolutions', 'resolution_attempts', 'unknown_resolutions', 'observations', 'publications', 'revocations', 'http_requests', 'failures', 'unknown_mutations'].map(key => [key, { type: 'integer', minimum: 0 }])), ms: number, provider: { const: 'none' } }, ['llm_calls', 'input_tokens', 'output_tokens', 'source_requests', 'core_resolutions', 'resolution_attempts', 'unknown_resolutions', 'observations', 'publications', 'revocations', 'http_requests', 'failures', 'unknown_mutations']),
  ReuseTrace: shape({ method: text, path: text, status: { type: 'integer' }, ms: number, complete: boolean }),
  ReuseConversation: shape({ id: text, brain_id: text, identity: enumText(['alice', 'bob']), episode: text, suggestions: list(text), trace: list(ref('ReuseTrace')), usage: ref('ReuseUsage') }),
  ReuseGuidance: shape({ code: enumText(['reused', 'derived', 'source_refreshed', 'missing_context', 'source_unverified', 'approval_pending', 'acquire_needed', 'review_required', 'allergy_review_required', 'unsupported_question', 'context_recorded']), suggestions: list(text) }, ['code'], false),
  ReuseTurn: shape({ id: text, conversation_id: text, message: text, context: ref('KnowledgeContext'), initial: ref('KnowledgeResolution'), resolution: ref('KnowledgeResolution'), guidance: ref('ReuseGuidance'), feedback: nullable(enumText(['accepted', 'rejected', 'lapsed'])), trace: list(ref('ReuseTrace')), usage: ref('ReuseUsage') }),
  ReuseItem: shape({ id: text, state: enumText(['candidate', 'unknown', 'published', 'revoked', 'superseded', 'expired']), replayed: boolean, claim: ref('KnowledgeClaim'), source: ref('KnowledgeSource'), subject: text, scope: enumText(['subject', 'tenant']), valid_until: number, published: boolean, approval: shape({ validUntil: number, scope: enumText(['subject', 'tenant']), supersedes: list(text) }) }, ['id', 'state', 'replayed', 'claim', 'source', 'subject', 'scope', 'valid_until']),
  ReuseState: shape({ source_mode: { const: 'simulated' }, revision: { type: 'integer' }, totals: ref('ReuseUsage'), items: list(ref('ReuseItem')), activity: list(shape({ operation: text, usage: ref('ReuseUsage'), identity: enumText(['alice', 'bob']) })), candidates: list(ref('ReuseItem')), trace: list(ref('ReuseTrace')), usage: ref('ReuseUsage') }, ['source_mode', 'revision', 'totals', 'items', 'activity', 'trace', 'usage']),
  ReuseFeedback: shape({ result: ref('KnowledgeFeedback'), trace: list(ref('ReuseTrace')), usage: ref('ReuseUsage') }),
  ReuseLifecycle: shape({ brain_id: text, brain: text, base_url: text, operation: enumText(['restart', 'reset']), cleanup_pending: boolean, ms: number }),
  ExecuteInput: shape({
    operation_id: text,
    path: { type: 'object', additionalProperties: text },
    query: { type: 'object', additionalProperties: { anyOf: [text, number, boolean] } },
    body: {}, raw_body: { type: 'string', maxLength: 200000 },
    auth: enumText(['auto', 'brain', 'admin', 'connector', 'verifier', 'none']),
    idempotency_key: { type: 'string', maxLength: 128, pattern: '^[ -~]*$' },
    confirm_write: boolean, confirm_replace: boolean, confirm_delete: boolean,
  }, ['operation_id'], false),
  Execution: shape({
    id: text, brain_id: text, operation_id: text, at: text,
    request: shape({ method: text, url: text, path: text, auth: text, headers: { type: 'object', additionalProperties: text }, body: nullable(text) }),
    response: shape({ status: { type: 'integer' }, headers: { type: 'object', additionalProperties: text }, body: {}, raw_body: text }),
    ms: number, effect: enumText(['read', 'acknowledged', 'rejected', 'unknown']),
  }),
  OperationCatalog: shape({ operations: list(shape({ id: text, method: text, path: text, summary: text, group: text, auth: text, parameters: list(object), body_schema: nullable(object), keyed: boolean })) }),
});

const trustScalar = { anyOf: [text, number, boolean] };
Object.assign(schemas, {
  QueryInput: shape({ start: {}, traverse: {}, select: {}, limit: { type: 'integer', minimum: 1 } }, [], false),
  QueryResult: shape({ select: text, items: list(object), count: number, total: number }, []),
  AdvanceInput: shape({ to_task: text }, [], false),
  TrustCaptureInput: shape({ key: text, conditions: { type: 'object', additionalProperties: trustScalar }, answer: {}, origin: enumText(['model', 'seed', 'connector']), subject: text, event_id: text, weight: number }, ['key', 'conditions', 'answer', 'origin', 'subject', 'event_id'], false),
  TrustEvidenceInput: shape({ id: text, kind: enumText(['E0', 'E1', 'E2', 'E3', 'E4', 'E5']), event_id: text, subject: text, verdict: enumText(['pass', 'fail', 'unsure']), document: text, quote: text, conditions: object, answer: {}, connector: text, value: {}, generator: text, verifier: text, outcome: enumText(['accept', 'reject', 'reopen', 'escalate', 'correct']), weight: number, decision: enumText(['approve', 'reject']) }, ['id', 'kind', 'event_id', 'subject'], false),
  TrustAnswerInput: shape({ subject: text, question: text, key: text, context: { type: 'object', additionalProperties: { anyOf: [text, number, boolean, { type: 'null' }] } }, episode: text }, ['subject'], false),
  TrustClaimInput: shape({ id: text, subject: text }, ['id', 'subject'], false),
  TrustKeyInput: shape({ key: text, fields: list(text), risk: enumText(['low', 'medium', 'grants', 'high']), grants: boolean, connector: nullable(text), scope: enumText(['tenant', 'subject']), patterns: list(text), template: text, ttl_days: number, constraints: list(text), item: text }, ['key', 'fields', 'risk'], false),
  TrustDocumentInput: shape({ id: text, revision: text, text, source_of_record: boolean }, ['id', 'revision', 'text'], false),
  TrustClaimView: shape({ id: text, key: text, conditions: object, answer: {}, origin: text, state: enumText(['observed', 'provisional', 'trusted', 'stale', 'withdrawn', 'review']), basis: nullable(text), next: list(text) }, ['id', 'key', 'state', 'next']),
  TrustAnswer: shape({ decision: enumText(['trusted', 'provisional', 'clarify', 'miss', 'unknown', 'refused']), key: nullable(text), claim: nullable(ref('TrustClaimView')), text: nullable(text), missing: list(text), reason: nullable(text) }, ['decision']),
  TrustStats: shape({ policy: text, keys: number, documents: number, claims: { type: 'object', additionalProperties: number }, promotions: { type: 'object', additionalProperties: number }, answers: { type: 'object', additionalProperties: number } }),
  TrustDeclared: shape({ key: text, revision: number, replayed: boolean }),
  TrustGrounded: shape({ id: text, revision: text, replayed: boolean }),
  TrustProfile: shape({ key: { type: 'string', pattern: '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$' }, field: { type: 'string', pattern: '^[a-z_][a-z0-9_]{0,63}$' } }, ['key', 'field'], false),
  TurnTrust: shape({ key: text, subject: text, decision: nullable(text), served: boolean, text: nullable(text), claim: nullable(ref('TrustClaimView')), error: nullable(text) }, ['key', 'decision', 'served', 'claim', 'error']),
});
schemas.Turn.properties.trust = nullable(ref('TurnTrust'));

const ajv = new Ajv({ allErrors: true, strict: false });
const validators = new Map();
export function assertSchema(name, value) {
  if (!validators.has(name)) validators.set(name, ajv.compile({ $ref: `#/definitions/${name}`, definitions: schemas }));
  const validate = validators.get(name);
  if (!validate(value)) throw new InputError(validate.errors.map(error => `${error.instancePath || '/'} ${error.message}`).join('; '));
}

function api(title, version, description, securitySchemes) {
  return { openapi: '3.1.0', info: { title, version, description }, paths: {}, components: { securitySchemes, schemas: JSON.parse(JSON.stringify(schemas).replaceAll('#/definitions/', '#/components/schemas/')) } };
}
const apiRef = name => ({ $ref: `#/components/schemas/${name}` });
const content = schema => ({ 'application/json': { schema: typeof schema === 'string' ? apiRef(schema) : schema } });
const query = (name, schema = text, required = false) => ({ name, in: 'query', required, schema });
function route(document, method, path, summary, response, options = {}) {
  const parameters = [...path.matchAll(/\{([^}]+)\}/g)].map(match => ({ name: match[1], in: 'path', required: true, schema: text }));
  parameters.push(...(options.parameters ?? []));
  if (options.keyed) parameters.push({ name: 'Idempotency-Key', in: 'header', required: false, schema: { type: 'string', minLength: 1, maxLength: 128, pattern: '^[ -~]+$' }, description: 'Reuse the same key to replay this operation safely.' });
  const operation = { summary, operationId: options.operationId ?? `${method}_${path.replace(/[^a-zA-Z0-9]+/g, '_')}`, security: [{ [options.auth ?? 'BrainToken']: [] }], parameters, responses: { [options.created ? '201' : '200']: { description: options.created ? 'Created' : 'Success', content: content(response) }, default: { description: 'Error: bad_request, unauthorized, forbidden, not_found, timeout, conflict, vetoed, too_large, unknown_neuron, bad_prior, internal or busy. See the server guide for the full code table.', content: content('Error') } } };
  if (options.replace) operation.responses['200'] = { description: 'Replaced', content: content(response) };
  if (options.body) operation.requestBody = { required: true, content: content(options.body) };
  if (options.description) operation.description = options.description;
  (document.paths[path] ??= {})[method] = operation;
}

export const brainOpenApi = api('Neurons Brain Server', '0.3.0', 'Existing HTTP API. One process hosts one Brain. Request bodies are limited to 64 KB. Admin PUT replaces declarations; admin writes reject Idempotency-Key. Constraints other than path absent/path_hits_record are stored but not enforced. GET /v1/health needs no token. Trust (policy trust/1) takes event ids instead of Idempotency-Key; independent evidence has its own credentials. Responses are extensible.', { BrainToken: { type: 'http', scheme: 'bearer', description: 'NEURONS_BRAIN_TOKEN' }, AdminToken: { type: 'http', scheme: 'bearer', description: 'NEURONS_ADMIN_TOKEN; distinct from the Brain token' }, ConnectorToken: { type: 'http', scheme: 'bearer', description: 'NEURONS_CONNECTOR_TOKEN; source-of-record reads (E2) only' }, VerifierToken: { type: 'http', scheme: 'bearer', description: 'NEURONS_VERIFIER_TOKEN; grounding and verification (E1, E3) only' } });
brainOpenApi.servers = [{ url: 'http://127.0.0.1:8001' }];
const base = '/v1/brains/{brain}';
route(brainOpenApi, 'get', '/v1/health', 'Check liveness (no token needed)', 'Health');
brainOpenApi.paths['/v1/health'].get.security = [];
route(brainOpenApi, 'get', base, 'Read Brain status', 'BrainInfo');
route(brainOpenApi, 'get', `${base}/episodes`, 'List episodes (at most 200, oldest first)', { type: 'object', properties: { episodes: list(apiRef('Episode')) }, required: ['episodes'] }, { parameters: [query('status', enumText(['open', 'closed'])), query('kind'), query('props.<key>')], description: 'Context filters use query names props.<key>; replace <key> with the property name.' });
route(brainOpenApi, 'post', `${base}/episodes`, 'Open episode (not idempotent)', 'Episode', { body: 'OpenEpisode', created: true });
const episode = `${base}/episodes/{episode}`;
route(brainOpenApi, 'get', episode, 'Read episode', 'Episode');
for (const [suffix, input, output, keyed] of [['record', 'RecordInput', 'RecordResult', true], ['suggest', 'SuggestInput', 'SuggestResult', false], ['commit', 'CommitInput', 'CommitResult', true], ['close', 'CloseInput', 'CloseResult', true], ['suggestions/{suggestion}', 'SettleInput', 'SettleResult', true]]) route(brainOpenApi, 'post', `${episode}/${suffix}`, suffix, output, { body: input, keyed });
route(brainOpenApi, 'post', `${episode}/commitments/{commitment}/withdraw`, 'Withdraw commitment; empty body or {}', 'Episode');
route(brainOpenApi, 'post', `${episode}/advance`, 'Advance episode to its next task (or to_task)', 'Episode', { body: 'AdvanceInput', description: 'Needs a current task or a unique root task neuron; 400 otherwise.' });
route(brainOpenApi, 'post', `${base}/query`, 'Query the graph (read-only)', 'QueryResult', { body: 'QueryInput' });
const admin = `${base}/admin`;
const auth = 'AdminToken';
for (const [operation, input, output, authority] of [
  ['observe', 'KnowledgeObserveInput', 'KnowledgeCandidate', 'BrainToken'],
  ['resolve', 'KnowledgeResolveInput', 'KnowledgeResolution', 'BrainToken'],
  ['feedback', 'KnowledgeFeedbackInput', 'KnowledgeFeedback', 'BrainToken'],
  ['publish', 'KnowledgePublishInput', 'KnowledgePublished', auth],
  ['revoke', 'KnowledgeRevokeInput', 'KnowledgeRevoked', auth],
]) route(brainOpenApi, 'post', `${authority === auth ? admin : base}/knowledge/${operation}`, `${operation} reusable knowledge`, output, { auth: authority, body: input, description: 'Rejects Idempotency-Key. Observation and feedback carry stable event_id values; publication uses immutable approval metadata. Candidates cannot answer until explicitly published by admin authority. Subject is supplied by a trusted caller, not end-user authentication. Core performs no model or source calls. Events are limited to 32768 JSON bytes and depth 16; semantic, scope, provenance and freshness validation is enforced by the server.' });
route(brainOpenApi, 'get', `${admin}/facts`, 'List FACT neurons including rules', 'FactList', { auth, parameters: [query('type'), query('limit', { type: 'integer', minimum: 1, maximum: 1000, default: 200 })] });
route(brainOpenApi, 'get', `${admin}/facts/{id}`, 'Read fact and FACT relationships', 'FactWithSynapses', { auth });
route(brainOpenApi, 'put', `${admin}/facts/{id}`, 'Declare or replace fact properties', 'Fact', { auth, body: 'FactInput', created: true, replace: true });
route(brainOpenApi, 'delete', `${admin}/facts/{id}`, 'Delete fact', 'Deleted', { auth, parameters: [query('cascade', boolean)] });
const edge = `${admin}/facts/{src}/synapses/{rel}/{dst}`;
route(brainOpenApi, 'put', edge, 'Declare or replace FACT synapse', 'Synapse', { auth, body: 'SynapseInput', created: true, replace: true });
route(brainOpenApi, 'delete', edge, 'Delete FACT synapse', 'Deleted', { auth });
for (const [plural, name] of [['constraints', 'Constraint'], ['signals', 'Signal']]) {
  route(brainOpenApi, 'get', `${admin}/${plural}`, `List ${plural}`, { type: 'object', properties: { [plural]: list(apiRef(name)) }, required: [plural] }, { auth });
  if (plural === 'constraints') route(brainOpenApi, 'get', `${admin}/${plural}/{id}`, 'Read constraint and enforcement status', name, { auth });
  route(brainOpenApi, 'put', `${admin}/${plural}/{id}`, `Declare or replace ${name}`, name, { auth, body: `${name}Input`, created: true, replace: true });
  route(brainOpenApi, 'delete', `${admin}/${plural}/{id}`, `Delete ${name}`, 'Deleted', { auth, parameters: plural === 'constraints' ? [query('owner', text, true)] : [] });
}
const trustNote = 'Trust policy trust/1. Every write carries an event_id, so a retry is replayed, never applied twice; Idempotency-Key is rejected. Personal data (email, phone, card numbers) is refused with 422 personal_data. The Brain token submits E0 and E4 only, with weight at most 0.25 unless the request is a signed report (the explorer does not sign).';
for (const [operation, input, output, summary] of [
  ['capture', 'TrustCaptureInput', 'TrustClaimView', 'Capture an answer as a claim (never trusted by being captured)'],
  ['evidence', 'TrustEvidenceInput', 'TrustClaimView', 'Add same-model verification (E0) or a customer outcome (E4)'],
  ['answer', 'TrustAnswerInput', 'TrustAnswer', 'Resolve before calling a model: trusted, provisional, clarify, miss, unknown or refused'],
  ['claim', 'TrustClaimInput', 'TrustClaimView', 'Read a claim and the evidence that would advance it'],
]) route(brainOpenApi, 'post', `${base}/trust/${operation}`, summary, output, { body: input, description: trustNote });
route(brainOpenApi, 'get', `${base}/trust/stats`, 'Trust statistics: keys, documents, claim states, promotions, answers', 'TrustStats');
for (const [operation, input, output, summary] of [
  ['keys', 'TrustKeyInput', 'TrustDeclared', 'Declare or revise a catalogue key'],
  ['documents', 'TrustDocumentInput', 'TrustGrounded', 'Store a document for grounding (E1)'],
  ['evidence', 'TrustEvidenceInput', 'TrustClaimView', 'Any evidence kind, including the E5 review'],
]) route(brainOpenApi, 'post', `${admin}/trust/${operation}`, summary, output, { auth, body: input, description: trustNote });
route(brainOpenApi, 'post', `${base}/trust/connector/evidence`, 'Source-of-record read (E2)', 'TrustClaimView', { auth: 'ConnectorToken', body: 'TrustEvidenceInput', description: `${trustNote} The key must name the connector.` });
route(brainOpenApi, 'post', `${base}/trust/verifier/evidence`, 'Grounding (E1) or cross-family verification (E3)', 'TrustClaimView', { auth: 'VerifierToken', body: 'TrustEvidenceInput', description: trustNote });

export const adapterOpenApi = api('Brain reference chat adapter', '1.1.0', 'Local single-user reference application, not part of neurons.server. Get a session token from /api/bootstrap and pass it as X-Console-Session on mutations. Connections and Brain credentials are configured server-side. The primary reuse demo has simulated policy/order/menu sources, finite question matching and no model calls. Alice/Bob are trusted-local test identities, not end-user authentication. Core knowledge operations and process restarts are real. Explicit operator approval authorizes the bounded source-refresh workflow; feedback never grants authority. Restart preserves the selected disposable Brain; reset deletes it after confirmation. Adapter sessions/source bookkeeping are memory-only and do not survive console restart. The legacy ranking demo uses Anthropic and sends questions/demo knowledge to that provider. Imports are ordered, non-atomic, and require a fresh preview. Offline counters do not establish real economic savings or production readiness.', { ConsoleSession: { type: 'apiKey', in: 'header', name: 'X-Console-Session' } });
adapterOpenApi.servers = [{ url: 'http://127.0.0.1:5173' }];
const adapterRoute = (method, path, summary, response, options = {}) => route(adapterOpenApi, method, path, summary, response, { auth: 'ConsoleSession', ...options });
adapterRoute('get', '/api/bootstrap', 'Read local session token, connections, profile, and interactive demo availability', shape({ session: text, brains: list(apiRef('Connection')), profile: apiRef('Profile'), live_demo: shape({ available: boolean, model: nullable(text), workspace_id_configured: boolean }), reuse_demo: shape({ available: boolean, source_mode: { const: 'simulated' }, provider: { const: 'none' } }), client_demo: boolean }));
adapterOpenApi.paths['/api/bootstrap'].get.security = [];
adapterRoute('get', '/api/demo/state', 'Read the isolated interactive Brain graph, status, rules, and request trace', 'LiveDemoState');
adapterRoute('post', '/api/demo/setup', 'Preview and import the sample dataset into the empty isolated demo Brain', 'LiveDemoSetup');
adapterRoute('post', '/api/demo/conversations', 'Start an in-memory demo conversation with no prior transcript', 'DemoConversation', { created: true });
adapterRoute('post', '/api/demo/chat', 'Interpret a question with Anthropic, request a Brain ranking, and compose a grounded answer', 'DemoTurn', { body: 'DemoChatInput' });
adapterRoute('post', '/api/demo/feedback', 'Settle the Brain suggestion and close its episode with explicit feedback', 'DemoTurn', { body: 'DemoFeedbackInput' });
adapterRoute('post', '/api/demo/reset', 'Replace the owned temporary Brain after explicit confirmation', 'LiveDemoState', { body: 'DemoResetInput' });
for (const [operation, input, output] of [['conversations', 'ReuseConversationInput', 'ReuseConversation'], ['chat', 'ReuseChatInput', 'ReuseTurn'], ['feedback', 'ReuseFeedbackInput', 'ReuseFeedback'], ['acquire', 'ReuseSourceInput', 'ReuseState'], ['approve', 'ReuseApprovalInput', 'ReuseState'], ['change-source', 'ReuseChangeInput', 'ReuseState'], ['state', 'ReuseSourceInput', 'ReuseState'], ['restart', 'ReuseLifecycleInput', 'ReuseLifecycle'], ['reset', 'ReuseLifecycleInput', 'ReuseLifecycle']]) adapterRoute('post', `/api/reuse/${operation}`, `${operation} in the isolated knowledge reuse workflow`, output, { body: input, created: operation === 'conversations', description: 'Requires the local console session. Identity/scope is bound by the adapter conversation. Unknown fields and use-case-incompatible context/source changes are rejected. State inspects adapter bookkeeping without charging observer reads as agent work. Explicit confirmation is required for approval, source changes, restart and reset.' });
adapterRoute('get', '/api/operations', 'Catalog of the 41 allowlisted native Brain operations', 'OperationCatalog');
adapterRoute('post', '/api/brains/{brain}/execute', 'Execute one native Brain operation; original HTTP status/body are inside response', 'Execution', {
  body: 'ExecuteInput', description: 'No automatic retries. Only configured connections and catalog operations are allowed. Mutations require confirm_write; PUT additionally requires confirm_replace and DELETE requires confirm_delete. Choose auto, brain, admin, connector, verifier or none authentication without exposing tokens. Use body OR raw_body, not both. Raw bodies permit testing invalid JSON. Body validation is intentionally delegated to the Brain Server. HTTP 200 from the adapter is an execution envelope, not proof of upstream success; inspect response.status and effect. Status 0 or 5xx on a mutation has an unknown effect. Reusing an Idempotency-Key is supported only where the Brain permits it. Path parameters exclude brain; that comes from the selected connection.',
});
adapterRoute('get', '/api/brains/{brain}/status', 'Read connected Brain status', 'BrainInfo');
adapterRoute('get', '/api/brains/{brain}/knowledge', 'Read knowledge and rules (at most 1000 facts)', 'Knowledge');
adapterRoute('get', '/api/brains/{brain}/trust', 'Read the connected Brain\'s trust statistics', 'TrustStats');
adapterRoute('get', '/api/brains/{brain}/episodes', 'Read stored Brain episodes (at most 200)', shape({ episodes: list(apiRef('Episode')) }));
adapterRoute('get', '/api/brains/{brain}/episodes/{episode}', 'Read one stored episode', 'Episode');
adapterRoute('post', '/api/brains/{brain}/seed/preview', 'Validate seed and preview changes; no writes', 'Preview', { body: 'PreviewInput' });
adapterRoute('post', '/api/brains/{brain}/seed/import', 'Apply a fresh preview once; inspect partial results', 'ImportResult', { body: 'ImportInput' });
adapterRoute('post', '/api/conversations', 'Create conversation bound to one connection and profile', 'Conversation', { body: 'ConversationInput', created: true });
adapterRoute('get', '/api/conversations/{conversation}', 'Read conversation and evidence', 'Conversation');
adapterRoute('post', '/api/conversations/{conversation}/messages', 'Resolve question and render Brain text', 'Turn', { body: 'MessageInput', created: true });
adapterRoute('post', '/api/conversations/{conversation}/turns/{turn}/feedback', 'Settle and close turn; repeated same outcome is safe', 'Turn', { body: 'FeedbackInput' });

export const interactionSchema = { $schema: 'http://json-schema.org/draft-07/schema#', $id: 'urn:neurons:interaction:1.0', title: 'Chat adapter request and response definitions; reference a named definition', definitions: schemas };

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  for (const [name, document] of [['brain.openapi.json', brainOpenApi], ['adapter.openapi.json', adapterOpenApi], ['interaction.schema.json', interactionSchema]]) {
    writeFileSync(new URL(`./public/contracts/${name}`, import.meta.url), `${JSON.stringify(document, null, 2)}\n`);
  }
  console.log('Published Brain API, adapter API, and interaction JSON Schema.');
}