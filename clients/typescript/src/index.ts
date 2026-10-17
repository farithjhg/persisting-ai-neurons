// A client for the neurons HTTP episode API (`python -m neurons.server`), for Node.js 18.15 or later.
//
// One method per route. An error answer throws a BrainError carrying the server's status, code and, for a veto, the
// item and the reason. Each request has a timeout. A request is retried, with exponential backoff and full jitter,
// only on 503 (honouring Retry-After, up to a cap), a timeout, a connection error or a 408, and only where a retry
// can't do anything twice: reads, suggest and withdraw, and record/commit/settle/close, which always send an
// Idempotency-Key (generated when the caller gives none) and send the same key on every retry. open is retried on 503
// only, since the server writes nothing before answering 503 but a lost answer may hide an episode that was opened.

import { randomUUID } from "node:crypto";

export type Fetch = (input: string | URL | Request, init?: RequestInit) => Promise<Response>;

export interface BrainClientOptions {
  /** Where the server listens, e.g. "http://127.0.0.1:8000". */
  baseUrl: string;
  /** The brain's name in the URL (the server's --name, or its directory's base name). */
  brain: string;
  /** The brain token (the server's NEURONS_BRAIN_TOKEN). */
  token: string;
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
  method: "GET" | "POST";
  path: string;
  body?: Record<string, unknown>;
  key?: string;
  retry: RetryPolicy;
}

const seg = encodeURIComponent;

/** Drop the keys whose value is undefined, so an absent option is absent on the wire. */
function defined(body: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined));
}

export class BrainClient {
  /** The settings in use, without the token (kept private, so logging a client never prints it). */
  readonly options: Readonly<Omit<Required<BrainClientOptions>, "token">>;
  readonly #token: string;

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
    const { token, ...rest } = options;
    this.#token = token;
    this.options = {
      timeoutMs: 10_000,
      retries: 3,
      maxRetryAfterMs: 5_000,
      backoffMs: 100,
      maxBackoffMs: 2_000,
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
      random: Math.random,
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

  openEpisode(kind: string, options: { context?: Record<string, unknown>; subject?: string } = {}): Promise<Episode> {
    const body = defined({ kind, context: options.context, subject: options.subject });
    return this.call({ method: "POST", path: `${this.brainPath()}/episodes`, body, retry: "busy-only" });
  }

  episode(ep: string): Promise<Episode> {
    return this.call({ method: "GET", path: this.episodePath(ep), retry: "safe" });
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

  /** At most 200 candidates. A vetoed candidate is listed, not thrown. */
  suggest(ep: string, need: string, candidates: Candidate[], options: { for?: string } = {}): Promise<SuggestResult> {
    const body = defined({ need, candidates, for: options.for });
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

  // ---------------------------------------------------------------------------------------------------- plumbing

  private brainPath(): string {
    return `/v1/brains/${seg(this.options.brain)}`;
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
    const headers: Record<string, string> = { Authorization: `Bearer ${this.#token}`, Accept: "application/json" };
    if (call.body !== undefined) headers["Content-Type"] = "application/json";
    if (call.key !== undefined) headers["Idempotency-Key"] = call.key;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(new Error("timeout")), this.options.timeoutMs);
    let response: Response;
    let text: string;
    try {
      response = await this.options.fetch(`${this.options.baseUrl}${call.path}`, {
        method: call.method,
        headers,
        signal: controller.signal,
        ...(call.body !== undefined ? { body: JSON.stringify(call.body) } : {}),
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
