// A client for the neurons HTTP episode API (`python -m neurons.server`), for Node.js 18.15 or later.
//
// One method per route, the admin routes included (`adminToken` opens them: facts and their synapses, constraints,
// signals). An error answer throws a BrainError carrying the server's status, code and, for a veto, the item and the
// reason. Each request has a timeout. A request is retried, with exponential backoff and full jitter,
// only on 503 (honouring Retry-After, up to a cap), a timeout, a connection error or a 408, and only where a retry
// can't do anything twice: reads, suggest and withdraw, and record/commit/settle/close, which always send an
// Idempotency-Key (generated when the caller gives none) and send the same key on every retry. open is retried on 503
// only, since the server writes nothing before answering 503 but a lost answer may hide an episode that was opened.
// Every admin call is safe to repeat (reads, PUT declarations that replace, idempotent deletes), so each retries like
// a read and none sends an Idempotency-Key.

import { createHmac, randomUUID } from "node:crypto";

export type Fetch = (input: string | URL | Request, init?: RequestInit) => Promise<Response>;

export interface BrainClientOptions {
  /** Where the server listens, e.g. "http://127.0.0.1:8000". */
  baseUrl: string;
  /** The brain's name in the URL (the server's --name, or its directory's base name). */
  brain: string;
  /** The brain token (the server's NEURONS_BRAIN_TOKEN). */
  token: string;
  /** The admin token (the server's NEURONS_ADMIN_TOKEN). Without it the admin methods throw a TypeError. */
  adminToken?: string;
  /** The connector token (NEURONS_CONNECTOR_TOKEN): source-of-record reads (E2). Needed by `connectorEvidence`. */
  connectorToken?: string;
  /** The verifier token (NEURONS_VERIFIER_TOKEN): grounding and verification (E1, E3). Needed by `verifierEvidence`. */
  verifierToken?: string;
  /** The report key (NEURONS_REPORT_KEY, at least 32 bytes). With it `captureTrust` and `trustEvidence` are signed
   * reports, which may carry a verified-customer weight above 0.25. Keep it on the tenant's backend. */
  reportKey?: string | Uint8Array;
  /** For tests. Default: Date.now (milliseconds), used for the signed report timestamp. */
  now?: () => number;
  /** Per attempt, connection and answer together. Default 10 000. */
  timeoutMs?: number;
  /** Retries after the first attempt. Default 3. */
  retries?: number;
  /** The longest wait a server's Retry-After can ask for. Default 5 000. */
  maxRetryAfterMs?: number;
  /** The first backoff ceiling; it doubles per retry. Default 100. */
  backoffMs?: number;
  /** The largest backoff ceiling. Default 2 000. */
  maxBackoffMs?: number;
  /** Default: the platform's fetch. */
  fetch?: Fetch;
  /** For tests. Default: setTimeout. */
  sleep?: (ms: number) => Promise<void>;
  /** For tests. Default: Math.random. */
  random?: () => number;
}

/** Fields the server may add later are kept: every object type here is open. */
type Open = { [key: string]: unknown };

export interface Candidate extends Open {
  item: string;
  prior?: number;
}

/** A suggestion as an episode keeps it. Its prior and learned parts are in the suggest result's `ranked`. */
export interface Suggestion extends Open {
  id: string;
  item: string;
  for: string | null;
  need: string;
  score: number;
  /** null while pending. */
  outcome: "accepted" | "rejected" | "lapsed" | null;
  at: number;
  settled_at: number | null;
}

export interface Commitment extends Open {
  id: string;
  item: string;
  qty: number;
  status: "committed" | "withdrawn";
  /** The suggestion this commitment accepted, if any. */
  suggestion: string | null;
  at: number;
}

export interface EpisodeRecord extends Open {
  id: string;
  kind: string;
  data: Record<string, unknown>;
  mentions: string[];
  at: number;
}

export interface Episode extends Open {
  id: string;
  kind: string;
  status: "open" | "closed";
  outcome: string | null;
  opened_at: number;
  closed_at: number | null;
  subject: string | null;
  task?: string | null;
  props: Record<string, unknown>;
  pending_suggestion: string | null;
  suggestions: Suggestion[];
  commitments: Commitment[];
  records: EpisodeRecord[];
}

/** A vetoed candidate, a conflict, or a learned synapse: always an object, so fields can be added. */
export interface Veto extends Open {
  item: string;
  reason: string;
}

export interface Conflict extends Open {
  commitment: string;
  item: string;
  reason: string;
}

export interface Ranked extends Open {
  item: string;
  prior: number;
  learned: number;
  score: number;
}

export interface Learned extends Open {
  signal: string;
  src: string;
  relation: string;
  dst: string;
  delta: number;
}

export interface Replayable extends Open {
  /** True when an Idempotency-Key repeated an earlier request: this is that request's result. */
  replayed?: true;
}

export interface RecordResult extends Replayable {
  record: string;
  conflicts: Conflict[];
}

export interface SuggestResult extends Open {
  suggestion: string | null;
  winner: Ranked | null;
  ranked: Ranked[];
  vetoed: Veto[];
}

export interface CommitResult extends Replayable {
  commitment: Commitment;
}

export interface SettleResult extends Replayable {
  suggestion: string;
  outcome: "accepted" | "rejected" | "lapsed";
}

export interface CloseResult extends Replayable {
  episode: string;
  learned: Learned[];
}

export interface BrainInfo extends Open {
  brain: string;
  version: string;
  open_episodes: number;
  stats: Record<string, { nodes: number; edges: number }>;
}

export interface EpisodeFilters {
  status?: "open" | "closed";
  kind?: string;
  /** Context values to match, as strings. */
  props?: Record<string, string>;
}

export interface QueryStart {
  ids?: string[];
  type?: string;
  where?: Record<string, unknown>;
  text?: string;
  include_rules?: boolean;
}

export interface QueryTraverseStep {
  rel?: string | string[];
  direction?: "out" | "in";
  layer?: "fact" | "learned" | "both";
  type?: string;
  where?: Record<string, unknown>;
}

export interface QuerySpec {
  start?: QueryStart;
  traverse?: QueryTraverseStep[];
  select?: "nodes" | "count" | "paths" | "candidates";
  limit?: number;
}

export interface QueryResult extends Open {
  select: "nodes" | "count" | "paths" | "candidates";
  items?: Array<Record<string, unknown>>;
  count: number;
  total: number;
}

export type KnowledgeScalar = string | number | boolean | null;
export type KnowledgeJson = KnowledgeScalar | KnowledgeJson[] | { [key: string]: KnowledgeJson };
export type KnowledgeValue = Record<string, KnowledgeJson>;
export type KnowledgeOutcome = "accepted" | "rejected" | "lapsed";
export type KnowledgeScope = "subject" | "tenant";

export interface KnowledgeSource {
  id: string;
  revision: string;
}

export interface KnowledgeRefresh {
  connector: string;
  fields: string[];
}

interface KnowledgeClaimFields {
  key: string;
  requires?: string[];
  match?: Record<string, KnowledgeScalar>;
  dependencies?: KnowledgeSource[];
}

export type KnowledgeClaim = KnowledgeClaimFields & (
  { kind: "fact"; value: KnowledgeValue; refresh?: null } |
  { kind: "procedure"; value: null; refresh: KnowledgeRefresh }
);

export interface KnowledgeEvent {
  event_id: string;
  source: KnowledgeSource;
  observed_at: number;
  claim: KnowledgeClaim;
}

export interface KnowledgeRequest {
  key: string;
  context?: Record<string, KnowledgeScalar>;
  episode?: string;
  candidate_ids?: string[];
}

export interface KnowledgeEvidence extends KnowledgeSource {
  source: KnowledgeSource;
  valid_until: number;
}

interface KnowledgeResolutionBase extends Open {
  evidence: KnowledgeEvidence[];
  usage: { core_resolutions: 1; llm_calls: 0 };
}

export type KnowledgeResolution = KnowledgeResolutionBase & (
  { decision: "answer"; answer: KnowledgeValue; missing: []; refresh: null } |
  { decision: "refresh"; answer: null; missing: []; refresh: KnowledgeRefresh } |
  { decision: "clarify"; answer: null; missing: string[]; refresh: null } |
  { decision: "reason"; answer: null; missing: []; refresh: null }
);

export interface KnowledgeMutation<State extends "candidate" | "published" | "revoked"> extends Open {
  id: string;
  state: State;
  replayed: boolean;
}

export interface KnowledgeFeedback extends Open {
  id: string;
  outcome: KnowledgeOutcome;
  replayed: boolean;
}

// ------------------------------------------------------------------------------------------------- trust (0.3.x)

/** A condition value: a selector such as a country or an order number. Personal data (an email) is refused. */
export type TrustScalar = string | number | boolean;
/** An answer: a scalar or bounded JSON (4 KiB encoded, 8 levels deep). Email, phone and card numbers are refused. */
export type TrustValue = TrustScalar | KnowledgeJson[] | { [key: string]: KnowledgeJson };
export type TrustRisk = "low" | "medium" | "grants" | "high";
export type TrustOrigin = "model" | "seed" | "connector";
export type TrustState = "observed" | "provisional" | "trusted" | "stale" | "withdrawn" | "review";
export type TrustDecision = "trusted" | "provisional" | "clarify" | "miss" | "unknown" | "refused";
export type TrustOutcome = "accept" | "reject" | "reopen" | "escalate" | "correct";
export type TrustEvidenceKind = "E0" | "E1" | "E2" | "E3" | "E4" | "E5";

export interface TrustKeyDeclaration {
  fields: string[];
  /** Declared constraint ids `answer` must respect; together with `item`. */
  constraints?: string[];
  /** What the constraints check: "answer" (the claim's answer) or one of `fields` (its context value). */
  item?: string;
  /** "grants" is the grants flag on a medium-risk key. */
  risk: TrustRisk;
  grants?: boolean;
  /** The name of the source-of-record connector whose reads count as E2, or null. */
  connector?: string | null;
  scope?: "tenant" | "subject";
  /** Exact question phrasings that resolve to this key. */
  patterns?: string[];
  /** Plain placeholders: {answer} and the key's fields. */
  template?: string;
  ttlDays?: number;
}

export interface TrustDeclared extends Open {
  key: string;
  revision: number;
  replayed: boolean;
}

export interface TrustGrounded extends Open {
  id: string;
  revision: string;
  replayed: boolean;
}

/** A claim as the core sees it now. `next` lists the evidence kinds that would advance or re-confirm it. */
export interface TrustClaim extends Open {
  id: string;
  key: string;
  conditions: Record<string, TrustScalar>;
  answer: TrustValue;
  origin: TrustOrigin;
  state: TrustState;
  basis: string | null;
  next: TrustEvidenceKind[];
}

/** The answer to capture or evidence: `accepted` is false with a `reason` when evidence was not counted. */
export interface TrustMutation extends TrustClaim {
  accepted: boolean;
  replayed: boolean;
  reason?: "not_grounded" | "fidelity" | "duplicate" | "saturated";
}

export interface TrustTransition extends Open {
  at: number;
  from: TrustState;
  to: TrustState;
  basis: string | null;
  reason: string | null;
}

export interface TrustClaimView extends TrustClaim {
  history: TrustTransition[];
  evidence: Partial<Record<TrustEvidenceKind | "capture", number>>;
  trusted_since: number | null;
  policy: string;
}

export interface TrustAnswer extends Open {
  decision: TrustDecision;
  key: string | null;
  claim: TrustClaim | null;
  /** Only when refused: the declared constraints the candidate breaks. */
  violations?: Array<{ constraint: string; reason: string }>;
  /** The rendered template, only when trusted. */
  text: string | null;
  missing: string[];
  reason: string | null;
  policy?: string;
}

export interface TrustStats extends Open {
  policy: string;
  keys: number;
  documents: number;
  claims: Partial<Record<TrustState, number>>;
  promotions: Record<string, number>;
  answers: Partial<Record<TrustDecision, number>>;
}

/** Evidence by kind. E3 counts as independent only for a verifier pair the server configures (none by default). */
export type TrustEvidence =
  | { kind: "E0"; verdict: "pass" | "fail" | "unsure" }
  | { kind: "E1"; document: string; quote: string; conditions: Record<string, TrustScalar>; answer: TrustValue }
  | { kind: "E2"; connector: string; value: TrustValue }
  | { kind: "E3"; verdict: "pass" | "fail" | "unsure"; generator: string; verifier: string }
  | { kind: "E4"; outcome: TrustOutcome; weight?: number }
  | { kind: "E5"; decision: "approve" | "reject" };

// ---------------------------------------------------------------------------------------------- admin resources

/** A FACT neuron. */
export interface Fact extends Open {
  id: string;
  type: string;
  layer: "fact";
  props: Record<string, unknown>;
}

/** A FACT synapse leaving the fact that was read. */
export interface SynapseOut extends Open {
  rel: string;
  dst: string;
  weight: number;
  props: Record<string, unknown>;
}

/** A FACT synapse reaching the fact that was read. */
export interface SynapseIn extends Open {
  src: string;
  rel: string;
  weight: number;
  props: Record<string, unknown>;
}

/** A fact with its FACT synapses in both directions, as `fact()` returns it. */
export interface FactWithSynapses extends Fact {
  out: SynapseOut[];
  in: SynapseIn[];
}

export interface FactList extends Open {
  facts: Fact[];
  /** How many facts match, whatever the limit. */
  total: number;
}

export interface Synapse extends Open {
  src: string;
  rel: string;
  dst: string;
  layer: "fact";
  weight: number;
  props: Record<string, unknown>;
}

/** Who declares, changes or deletes a constraint. A tenant can't change or delete a use case's constraint. */
export type Owner = `usecase:${string}` | `tenant:${string}`;

export type Shape = "path" | "membership" | "compare" | "count" | "required" | "scope" | "path_hits_record";

export type Moment = "suggest" | "act" | "recheck";

export type Outcome = "handover" | "refuse" | "refuse_with_alternative" | "cancel" | "confirm" | "drop" | "flag";

/** A constraint in the constraint/v1 form: the shape's own fields ride along as given. */
export interface ConstraintRule extends Open {
  shape: Shape;
  owner: Owner;
  engine?: string;
  on_fail?: Outcome | Partial<Record<Moment, Outcome>>;
  /** `path`: absent, present or all_in; `membership`: in or not_in. */
  expect?: "absent" | "present" | "all_in" | "in" | "not_in";
  /** For `path` (and `path_hits_record`): the relation paths, and for `expect: "absent"` the record kind. */
  paths?: string[][];
  record?: string;
}

/** A constraint as the server lists it. `enforced` says whether this brain's engine evaluates it. A rule declared
 * with the Python library may carry no `owner` (it counts as the use case's). */
export interface Constraint extends Omit<ConstraintRule, "owner"> {
  id: string;
  enforced: boolean;
  owner?: Owner;
}

export interface SignalRule extends Open {
  on: "accepted" | "rejected" | "committed";
  relation: string;
  delta: number;
  /** Required for a `committed` signal, refused for the others. */
  src?: string;
}

export interface Signal extends Open {
  id: string;
  on: "accepted" | "rejected" | "committed";
  relation: string;
  delta: number;
  src: string | null;
}

/** The answer of an admin delete: idempotent, so `existed` says whether there was anything to delete. */
export interface Deleted extends Open {
  deleted: string;
  existed: boolean;
}

/** An error answer from the server (status and code as it sent them), or no answer at all (status 0, code
 * "timeout" or "unreachable"). */
export class BrainError extends Error {
  readonly status: number;
  readonly code: string;
  /** For a veto: why. */
  readonly reason: string | undefined;
  /** For a veto: the item refused. */
  readonly item: string | undefined;
  /** The error body as sent, with any fields this client doesn't know. */
  readonly body: unknown;

  constructor(status: number, code: string, message: string, body?: unknown, options?: { cause?: unknown }) {
    super(message, options);
    this.name = "BrainError";
    this.status = status;
    this.code = code;
    this.body = body;
    const fields = typeof body === "object" && body !== null ? (body as Record<string, unknown>) : {};
    this.reason = typeof fields["reason"] === "string" ? fields["reason"] : undefined;
    this.item = typeof fields["item"] === "string" ? fields["item"] : undefined;
  }
}

/** When a failed attempt may be tried again. */
type RetryPolicy = "safe" | "busy-only";

interface Call {
  method: "GET" | "POST" | "PUT" | "DELETE";
  path: string;
  body?: Record<string, unknown>;
  key?: string;
  retry: RetryPolicy;
  /** Which token the request carries. Default: the brain token. */
  token?: "brain" | "admin" | "connector" | "verifier";
  /** Sign the request as a report when a report key is set (every attempt gets a fresh timestamp and request id). */
  sign?: boolean;
}

const seg = encodeURIComponent;

/** Drop the keys whose value is undefined, so an absent option is absent on the wire. */
function defined(body: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined));
}

export class BrainClient {
  /** The settings in use, without the token (kept private, so logging a client never prints it). */
  readonly options: Readonly<Omit<Required<BrainClientOptions>,
    "token" | "adminToken" | "connectorToken" | "verifierToken" | "reportKey">>;
  readonly #token: string;
  readonly #adminToken: string | undefined;
  readonly #connectorToken: string | undefined;
  readonly #verifierToken: string | undefined;
  readonly #reportKey: Uint8Array | undefined;

  constructor(options: BrainClientOptions) {
    for (const key of ["baseUrl", "brain", "token"] as const) {
      if (typeof options[key] !== "string" || options[key] === "") {
        throw new TypeError(`BrainClient: ${key} is required`);
      }
    }
    let url: URL;
    try {
      url = new URL(options.baseUrl);
    } catch {
      throw new TypeError(`BrainClient: baseUrl must be an absolute URL, got ${JSON.stringify(options.baseUrl)}`);
    }
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      throw new TypeError(`BrainClient: baseUrl must be http: or https:, got ${url.protocol}`);
    }
    if (url.search !== "" || url.hash !== "") {
      throw new TypeError("BrainClient: baseUrl must not carry a query or a fragment: the routes are appended to it");
    }
    const fetch = options.fetch ?? (globalThis.fetch as Fetch | undefined);
    if (typeof fetch !== "function") throw new TypeError("BrainClient: no fetch (Node.js 18 or later, or pass one)");
    const positive = (v: number | undefined) => v === undefined || (Number.isFinite(v) && v > 0);
    const nonNegative = (v: number | undefined) => v === undefined || (Number.isFinite(v) && v >= 0);
    if (!positive(options.timeoutMs)) throw new TypeError("BrainClient: timeoutMs must be a positive number");
    if (options.retries !== undefined && !(Number.isInteger(options.retries) && options.retries >= 0)) {
      throw new TypeError("BrainClient: retries must be an integer, 0 or more");
    }
    for (const key of ["backoffMs", "maxBackoffMs", "maxRetryAfterMs"] as const) {
      if (!nonNegative(options[key])) throw new TypeError(`BrainClient: ${key} must be a number, 0 or more`);
    }
    for (const key of ["adminToken", "connectorToken", "verifierToken"] as const) {
      if (options[key] !== undefined && (typeof options[key] !== "string" || options[key] === "")) {
        throw new TypeError(`BrainClient: ${key} must be a non-empty string when given`);
      }
    }
    let reportKey: Uint8Array | undefined;
    if (options.reportKey !== undefined) {
      reportKey = typeof options.reportKey === "string" ? new TextEncoder().encode(options.reportKey)
        : options.reportKey instanceof Uint8Array ? Uint8Array.from(options.reportKey) : options.reportKey;
      if (!(reportKey instanceof Uint8Array) || reportKey.length < 32) {
        throw new TypeError("BrainClient: reportKey must be at least 32 bytes");
      }
    }
    const { token, adminToken, connectorToken, verifierToken, reportKey: _key, ...rest } = options;
    this.#token = token;
    this.#adminToken = adminToken;
    this.#connectorToken = connectorToken;
    this.#verifierToken = verifierToken;
    this.#reportKey = reportKey;
    this.options = {
      timeoutMs: 10_000,
      retries: 3,
      maxRetryAfterMs: 5_000,
      backoffMs: 100,
      maxBackoffMs: 2_000,
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
      random: Math.random,
      now: Date.now,
      ...rest,
      baseUrl: options.baseUrl.replace(/\/+$/, ""),
      fetch,
    };
  }

  // ----------------------------------------------------------------------------------------------------- routes

  /** Liveness. It still needs the token. */
  health(): Promise<{ ok: true }> {
    return this.call({ method: "GET", path: "/v1/health", retry: "safe" });
  }

  /** Readiness: the brain's stats and its open episodes. */
  brainInfo(): Promise<BrainInfo> {
    return this.call({ method: "GET", path: this.brainPath(), retry: "safe" });
  }

  /** Execute a deterministic query over FACT and LEARNED neurons. */
  query(spec: QuerySpec = {}): Promise<QueryResult> {
    return this.call({ method: "POST", path: `${this.brainPath()}/query`, body: defined(spec as Record<string, unknown>), retry: "safe" });
  }

  observeKnowledge(event: KnowledgeEvent, options: { subject: string }): Promise<KnowledgeMutation<"candidate">> {
    const body = structuredClone({ event, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/knowledge/observe`, body, retry: "safe" });
  }

  resolveKnowledge(request: KnowledgeRequest, options: { subject: string }): Promise<KnowledgeResolution> {
    const body = structuredClone({ request, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/knowledge/resolve`, body, retry: "safe" });
  }

  knowledgeFeedback(eventId: string, id: string, outcome: KnowledgeOutcome,
    options: { subject: string }): Promise<KnowledgeFeedback> {
    const body = { event_id: eventId, id, outcome, subject: options.subject };
    return this.call({ method: "POST", path: `${this.brainPath()}/knowledge/feedback`, body, retry: "safe" });
  }

  publishKnowledge(id: string, options: { validUntil: number; scope?: KnowledgeScope; supersedes?: string[] }):
    Promise<KnowledgeMutation<"published">> {
    const body = structuredClone(defined({ id, valid_until: options.validUntil, scope: options.scope, supersedes: options.supersedes }));
    return this.admin({ method: "POST", path: `${this.adminPath()}/knowledge/publish`, body });
  }

  revokeKnowledge(id: string): Promise<KnowledgeMutation<"revoked">> {
    return this.admin({ method: "POST", path: `${this.adminPath()}/knowledge/revoke`, body: { id } });
  }

  // ------------------------------------------------------------------------------------------------------ trust
  // Every trust write carries a caller event id, so a retry with the same body is replayed, never applied twice.

  /** Record an answer for a declared key and conditions as a claim. It never becomes trusted by being captured. */
  captureTrust(key: string, claim: { conditions: Record<string, TrustScalar>; answer: TrustValue; origin: TrustOrigin;
    subject: string; eventId: string; weight?: number }): Promise<TrustMutation> {
    const body = structuredClone(defined({ key, conditions: claim.conditions, answer: claim.answer, origin: claim.origin,
      subject: claim.subject, event_id: claim.eventId, weight: claim.weight }));
    return this.call({ method: "POST", path: `${this.brainPath()}/trust/capture`, body, retry: "safe", sign: true });
  }

  /** Same-model verification (E0) or a customer outcome (E4) with the brain token. A weight above 0.25 needs the
   * `reportKey` option (a signed report). E1/E3 go through `verifierEvidence`, E2 through `connectorEvidence`. */
  trustEvidence(id: string, evidence: TrustEvidence, options: { eventId: string; subject: string }): Promise<TrustMutation> {
    const body = structuredClone({ ...evidence, id, event_id: options.eventId, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/trust/evidence`, body, retry: "safe", sign: true });
  }

  /** A source-of-record read (E2) with the connector token. */
  connectorEvidence(id: string, evidence: Extract<TrustEvidence, { kind: "E2" }>,
    options: { eventId: string; subject: string }): Promise<TrustMutation> {
    return this.credential("connector", id, evidence, options);
  }

  /** Grounding (E1) or cross-family verification (E3) with the verifier token. */
  verifierEvidence(id: string, evidence: Extract<TrustEvidence, { kind: "E1" | "E3" }>,
    options: { eventId: string; subject: string }): Promise<TrustMutation> {
    return this.credential("verifier", id, evidence, options);
  }

  /** Resolve before calling a model: trusted (serve `text`), provisional (pass an E0 gate first), clarify, miss or
   * unknown. Exactly one of `question` and `key`. */
  answerTrust(request: { subject: string; question?: string; key?: string; context?: Record<string, TrustScalar | null>;
    episode?: string }): Promise<TrustAnswer> {
    const body = structuredClone(defined({ subject: request.subject, question: request.question, key: request.key,
      context: request.context, episode: request.episode }));
    return this.call({ method: "POST", path: `${this.brainPath()}/trust/answer`, body, retry: "safe" });
  }

  trustClaim(id: string, options: { subject: string }): Promise<TrustClaimView> {
    return this.call({ method: "POST", path: `${this.brainPath()}/trust/claim`, body: { id, subject: options.subject }, retry: "safe" });
  }

  trustStats(): Promise<TrustStats> {
    return this.call({ method: "GET", path: `${this.brainPath()}/trust/stats`, retry: "safe" });
  }

  /** Declare or revise a catalogue key (admin). */
  declareTrustKey(key: string, declaration: TrustKeyDeclaration): Promise<TrustDeclared> {
    const { ttlDays, ...rest } = declaration;
    const body = structuredClone(defined({ key, ...rest, ttl_days: ttlDays }));
    return this.admin({ method: "POST", path: `${this.adminPath()}/trust/keys`, body });
  }

  /** Store a source document by id and revision for E1 grounding checks (admin). */
  groundTrustDocument(id: string, document: { revision: string; text: string; sourceOfRecord?: boolean }): Promise<TrustGrounded> {
    const body = defined({ id, revision: document.revision, text: document.text, source_of_record: document.sourceOfRecord });
    return this.admin({ method: "POST", path: `${this.adminPath()}/trust/documents`, body });
  }

  /** Evidence with the admin token, the only way to submit the optional E5 review override. */
  adminTrustEvidence(id: string, evidence: TrustEvidence, options: { eventId: string; subject: string }): Promise<TrustMutation> {
    const body = structuredClone({ ...evidence, id, event_id: options.eventId, subject: options.subject });
    return this.admin({ method: "POST", path: `${this.adminPath()}/trust/evidence`, body });
  }

  openEpisode(kind: string, options: { context?: Record<string, unknown>; subject?: string } = {}): Promise<Episode> {
    const body = defined({ kind, context: options.context, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/episodes`, body, retry: "busy-only" });
  }

  episode(ep: string): Promise<Episode> {
    return this.call({ method: "GET", path: this.episodePath(ep), retry: "safe" });
  }

  /** Move the episode to the next task in the FACT task graph, lapsing any pending suggestion. */
  advance(ep: string, options: { toTask?: string } = {}): Promise<Episode> {
    const body = defined({ to_task: options.toTask });
    return this.call({ method: "POST", path: `${this.episodePath(ep)}/advance`, body, retry: "safe" });
  }

  /** At most 200, oldest first. */
  async episodes(filters: EpisodeFilters = {}): Promise<Episode[]> {
    const query = new URLSearchParams();
    if (filters.status !== undefined) query.set("status", filters.status);
    if (filters.kind !== undefined) query.set("kind", filters.kind);
    for (const [k, v] of Object.entries(filters.props ?? {})) query.set(`props.${k}`, v);
    const q = query.toString();
    const found = await this.call<{ episodes: Episode[] }>({
      method: "GET", path: `${this.brainPath()}/episodes${q ? `?${q}` : ""}`, retry: "safe",
    });
    return found.episodes;
  }

  record(ep: string, kind: string,
    options: { data?: Record<string, unknown>; mentions?: string[]; idempotencyKey?: string } = {},
  ): Promise<RecordResult> {
    const body = defined({ kind, data: options.data, mentions: options.mentions });
    return this.keyed(`${this.episodePath(ep)}/record`, body, options.idempotencyKey);
  }

  /** At most 200 candidates, or a deterministic `QuerySpec` that discovers candidates in the brain. */
  suggest(ep: string, need: string, candidatesOrQuery: Candidate[] | QuerySpec, options: { for?: string } = {}): Promise<SuggestResult> {
    const body = Array.isArray(candidatesOrQuery)
      ? defined({ need, candidates: candidatesOrQuery, for: options.for })
      : defined({ need, query: candidatesOrQuery, for: options.for });
    return this.call({ method: "POST", path: `${this.episodePath(ep)}/suggest`, body, retry: "safe" });
  }

  /** Throws a BrainError with code "vetoed" (and its item and reason) when a constraint forbids the item. */
  commit(ep: string, item: string, options: { qty?: number; idempotencyKey?: string } = {}): Promise<CommitResult> {
    return this.keyed(`${this.episodePath(ep)}/commit`, defined({ item, qty: options.qty }), options.idempotencyKey);
  }

  /** Withdrawing twice is a no-op. Returns the episode. */
  withdraw(ep: string, commitmentId: string): Promise<Episode> {
    const path = `${this.episodePath(ep)}/commitments/${seg(commitmentId)}/withdraw`;
    return this.call({ method: "POST", path, body: {}, retry: "safe" });
  }

  settle(ep: string, suggestionId: string, outcome: "accepted" | "rejected" | "lapsed",
    options: { idempotencyKey?: string } = {}): Promise<SettleResult> {
    const path = `${this.episodePath(ep)}/suggestions/${seg(suggestionId)}`;
    return this.keyed(path, { outcome }, options.idempotencyKey);
  }

  /** Learns once from the episode; `learned` is what it taught. */
  closeEpisode(ep: string, outcome: string, options: { idempotencyKey?: string } = {}): Promise<CloseResult> {
    return this.keyed(`${this.episodePath(ep)}/close`, { outcome }, options.idempotencyKey);
  }

  // -------------------------------------------------------------------------------------------------- admin: facts

  /** FACT neurons, by type when given, in id order; at most `limit` (the server's default is 200, its most 1000). */
  facts(filters: { type?: string; limit?: number } = {}): Promise<FactList> {
    const query = new URLSearchParams();
    if (filters.type !== undefined) query.set("type", filters.type);
    if (filters.limit !== undefined) query.set("limit", String(filters.limit));
    const q = query.toString();
    return this.admin({ method: "GET", path: `${this.adminPath()}/facts${q ? `?${q}` : ""}` });
  }

  /** One fact with its FACT synapses in both directions: what a client builds candidates and priors from. */
  fact(id: string): Promise<FactWithSynapses> {
    return this.admin({ method: "GET", path: `${this.adminPath()}/facts/${seg(id)}` });
  }

  /** Declare a fact, or replace its props (the answer is the fact as stored). */
  declareFact(id: string, fact: { type: string; props?: Record<string, unknown> }): Promise<Fact> {
    const body = defined({ type: fact.type, props: fact.props });
    return this.admin({ method: "PUT", path: `${this.adminPath()}/facts/${seg(id)}`, body });
  }

  /** Delete a fact; with `cascade` its synapses go too, without it a fact that still has synapses is refused. */
  deleteFact(id: string, options: { cascade?: boolean } = {}): Promise<Deleted> {
    const path = `${this.adminPath()}/facts/${seg(id)}${options.cascade ? "?cascade=true" : ""}`;
    return this.admin({ method: "DELETE", path });
  }

  /** Declare a FACT synapse, or replace its weight (default 1) and props. */
  declareSynapse(src: string, rel: string, dst: string,
    synapse: { weight?: number; props?: Record<string, unknown> } = {}): Promise<Synapse> {
    const body = defined({ weight: synapse.weight, props: synapse.props });
    return this.admin({ method: "PUT", path: this.synapsePath(src, rel, dst), body });
  }

  deleteSynapse(src: string, rel: string, dst: string): Promise<Deleted> {
    return this.admin({ method: "DELETE", path: this.synapsePath(src, rel, dst) });
  }

  // ------------------------------------------------------------------------------------ admin: constraints, signals

  /** Every declared constraint, in id order, each saying whether it is enforced. */
  async constraints(): Promise<Constraint[]> {
    const found = await this.admin<{ constraints: Constraint[] }>({ method: "GET", path: `${this.adminPath()}/constraints` });
    return found.constraints;
  }

  constraint(id: string): Promise<Constraint> {
    return this.admin({ method: "GET", path: `${this.adminPath()}/constraints/${seg(id)}` });
  }

  /** Declare a constraint in the constraint/v1 form, or replace it. `rule.owner` says who acts: a tenant can't
   * change a use case's constraint (BrainError 403 `not_owner`). */
  declareConstraint(id: string, rule: ConstraintRule): Promise<Constraint> {
    return this.admin({ method: "PUT", path: `${this.adminPath()}/constraints/${seg(id)}`, body: defined(rule) });
  }

  /** Delete a constraint as `owner`; idempotent. A tenant can't delete a use case's constraint. */
  deleteConstraint(id: string, options: { owner: Owner }): Promise<Deleted> {
    const path = `${this.adminPath()}/constraints/${seg(id)}?owner=${seg(options.owner)}`;
    return this.admin({ method: "DELETE", path });
  }

  async signals(): Promise<Signal[]> {
    const found = await this.admin<{ signals: Signal[] }>({ method: "GET", path: `${this.adminPath()}/signals` });
    return found.signals;
  }

  /** Declare a learning signal, or replace it. */
  declareSignal(id: string, signal: SignalRule): Promise<Signal> {
    return this.admin({ method: "PUT", path: `${this.adminPath()}/signals/${seg(id)}`, body: defined(signal) });
  }

  deleteSignal(id: string): Promise<Deleted> {
    return this.admin({ method: "DELETE", path: `${this.adminPath()}/signals/${seg(id)}` });
  }

  // ---------------------------------------------------------------------------------------------------- plumbing

  private brainPath(): string {
    return `/v1/brains/${seg(this.options.brain)}`;
  }

  private adminPath(): string {
    return `${this.brainPath()}/admin`;
  }

  private synapsePath(src: string, rel: string, dst: string): string {
    return `${this.adminPath()}/facts/${seg(src)}/synapses/${seg(rel)}/${seg(dst)}`;
  }

  /** Evidence with the connector or verifier token on its own route; safe to retry, as event ids make it replay.
   * Without that token the promise rejects with a TypeError before anything is sent. */
  private credential(which: "connector" | "verifier", id: string, evidence: TrustEvidence,
    options: { eventId: string; subject: string }): Promise<TrustMutation> {
    if ((which === "connector" ? this.#connectorToken : this.#verifierToken) === undefined) {
      return Promise.reject(new TypeError(`BrainClient: this call needs the ${which}Token option`));
    }
    const body = structuredClone({ ...evidence, id, event_id: options.eventId, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/trust/${which}/evidence`, body, retry: "safe",
      token: which });
  }

  /** An admin call: the admin token, no key, and a retry wherever a read would retry (every admin call is safe to
   * repeat). Without an admin token the promise rejects with a TypeError before anything is sent. */
  private admin<T>(call: Omit<Call, "retry" | "token" | "key">): Promise<T> {
    if (this.#adminToken === undefined) {
      return Promise.reject(new TypeError("BrainClient: this call needs the adminToken option"));
    }
    return this.call({ ...call, retry: "safe", token: "admin" });
  }

  private episodePath(ep: string): string {
    return `${this.brainPath()}/episodes/${seg(ep)}`;
  }

  private keyed<T>(path: string, body: Record<string, unknown>, key: string | undefined): Promise<T> {
    return this.call({ method: "POST", path, body, key: key ?? randomUUID(), retry: "safe" });
  }

  private async call<T>(call: Call): Promise<T> {
    const { retries } = this.options;
    for (let attempt = 0; ; attempt++) {
      const outcome = await this.attempt(call);
      if (outcome.ok) return outcome.value as T;
      const { error, retryAfterMs } = outcome;
      // 503: nothing was written. 0 (no answer) and 408 (the body didn't all arrive): only where a retry is safe.
      const lost = error.status === 0 || error.status === 408;
      const retriable = error.status === 503 || (call.retry === "safe" && lost);
      if (!retriable || attempt >= retries) throw error;
      await this.options.sleep(retryAfterMs ?? this.backoff(attempt));
    }
  }

  /** Full jitter: a random wait up to a ceiling that doubles per retry, capped. */
  private backoff(attempt: number): number {
    const ceiling = Math.min(this.options.maxBackoffMs, this.options.backoffMs * 2 ** attempt);
    return Math.round(this.options.random() * ceiling);
  }

  private async attempt(call: Call):
    Promise<{ ok: true; value: unknown } | { ok: false; error: BrainError; retryAfterMs?: number }> {
    const token = call.token === "admin" ? this.#adminToken ?? ""
      : call.token === "connector" ? this.#connectorToken ?? ""
        : call.token === "verifier" ? this.#verifierToken ?? "" : this.#token;
    const headers: Record<string, string> = { Authorization: `Bearer ${token}`, Accept: "application/json" };
    const raw = call.body !== undefined ? JSON.stringify(call.body) : undefined;
    if (raw !== undefined) headers["Content-Type"] = "application/json";
    if (call.key !== undefined) headers["Idempotency-Key"] = call.key;
    if (call.sign && this.#reportKey !== undefined) {
      // HMAC-SHA256 over METHOD\nPATH\nTIMESTAMP\nREQUEST_ID\n + body. A fresh request id per attempt: a retry of a
      // lost reply is a new report, and the event id makes it a replay of the same write on the server.
      const stamp = String(Math.floor(this.options.now() / 1000));
      const requestId = randomUUID();
      const path = new URL(`${this.options.baseUrl}${call.path}`).pathname;
      const mac = createHmac("sha256", this.#reportKey)
        .update(`${call.method}\n${path}\n${stamp}\n${requestId}\n`).update(raw ?? "").digest("hex");
      headers["X-Neurons-Timestamp"] = stamp;
      headers["X-Neurons-Request-Id"] = requestId;
      headers["X-Neurons-Signature"] = `v1=${mac}`;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(new Error("timeout")), this.options.timeoutMs);
    let response: Response;
    let text: string;
    try {
      response = await this.options.fetch(`${this.options.baseUrl}${call.path}`, {
        method: call.method,
        headers,
        signal: controller.signal,
        ...(raw !== undefined ? { body: raw } : {}),
      });
      text = await response.text();
    } catch (cause) {
      const timedOut = controller.signal.aborted;
      const error = timedOut
        ? new BrainError(0, "timeout", `no answer within ${this.options.timeoutMs} ms`, undefined, { cause })
        : new BrainError(0, "unreachable", `the brain server can't be reached: ${String(cause)}`, undefined, { cause });
      return { ok: false, error };
    } finally {
      clearTimeout(timer);
    }
    let body: unknown;
    try {
      body = text ? JSON.parse(text) : undefined;
    } catch {
      body = text;
    }
    if (response.ok) return { ok: true, value: body };
    const fields = typeof body === "object" && body !== null ? (body as Record<string, unknown>) : {};
    const code = typeof fields["code"] === "string" ? fields["code"] : `http_${response.status}`;
    const message = typeof fields["error"] === "string" ? fields["error"] : `HTTP ${response.status}`;
    const error = new BrainError(response.status, code, message, body);
    const seconds = Number(response.headers.get("retry-after"));
    return response.status === 503 && Number.isFinite(seconds) && seconds > 0
      ? { ok: false, error, retryAfterMs: Math.min(seconds * 1000, this.options.maxRetryAfterMs) }
      : { ok: false, error };
  }
}
