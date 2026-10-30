/**
 * brain-client.mjs — thin fetch wrapper for the Neurons HTTP API.
 * Admin routes use adminToken; brain routes use token.
 */

export default class BrainClient {
  /**
   * @param {string} baseUrl   e.g. 'http://127.0.0.1:8001'
   * @param {string} brain     brain name, e.g. 'interactive-demo'
   * @param {string} token     brain bearer token
   * @param {string} adminToken admin bearer token
   */
  constructor(baseUrl, brain, token, adminToken) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
    this.brain = brain;
    this.token = token;
    this.adminToken = adminToken;
  }

  // ── internal helpers ────────────────────────────────────────────────────────

  #brainUrl(path = '') {
    return `${this.baseUrl}/v1/brains/${encodeURIComponent(this.brain)}${path}`;
  }

  async #request(url, { method = 'GET', body, admin = false } = {}) {
    const bearerToken = admin ? this.adminToken : this.token;
    const headers = {
      'Authorization': `Bearer ${bearerToken}`,
      'Accept': 'application/json',
    };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    const response = await fetch(url, {
      method,
      headers,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      redirect: 'error',
    });
    const text = await response.text();
    let data;
    try { data = JSON.parse(text); } catch { data = { message: text }; }
    if (!response.ok) {
      const err = new Error(data?.message ?? `HTTP ${response.status}`);
      err.status = response.status;
      err.code = data?.code ?? 'request_failed';
      err.message = data?.message ?? `HTTP ${response.status}`;
      throw err;
    }
    return data;
  }

  // ── brain info ───────────────────────────────────────────────────────────────

  brainInfo() {
    return this.#request(this.#brainUrl());
  }

  // ── query ────────────────────────────────────────────────────────────────────

  query(spec) {
    return this.#request(this.#brainUrl('/query'), { method: 'POST', body: spec });
  }

  // ── admin fact routes ────────────────────────────────────────────────────────

  facts({ limit = 100 } = {}) {
    return this.#request(
      `${this.#brainUrl('/admin/facts')}?limit=${limit}`,
      { admin: true },
    );
  }

  fact(id) {
    return this.#request(
      `${this.#brainUrl('/admin/facts')}/${encodeURIComponent(id)}`,
      { admin: true },
    );
  }

  putFact(id, type, props) {
    return this.#request(
      `${this.#brainUrl('/admin/facts')}/${encodeURIComponent(id)}`,
      { method: 'PUT', body: { type, props }, admin: true },
    );
  }

  putSynapse(src, rel, dst, { weight = 1.0 } = {}) {
    return this.#request(
      `${this.#brainUrl('/admin/facts')}/${encodeURIComponent(src)}/synapses/${encodeURIComponent(rel)}/${encodeURIComponent(dst)}`,
      { method: 'PUT', body: { weight }, admin: true },
    );
  }

  putConstraint(id, rule) {
    return this.#request(
      `${this.#brainUrl('/admin/constraints')}/${encodeURIComponent(id)}`,
      { method: 'PUT', body: rule, admin: true },
    );
  }

  constraints() {
    return this.#request(
      this.#brainUrl('/admin/constraints'),
      { admin: true },
    );
  }

  putSignal(id, rule) {
    return this.#request(
      `${this.#brainUrl('/admin/signals')}/${encodeURIComponent(id)}`,
      { method: 'PUT', body: rule, admin: true },
    );
  }

  // ── episodes ─────────────────────────────────────────────────────────────────

  openEpisode(kind, { context = {}, idempotencyKey } = {}) {
    const headers = idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {};
    return this.#request(this.#brainUrl('/episodes'), {
      method: 'POST',
      body: { kind, context },
      ...Object.keys(headers).length ? { extraHeaders: headers } : {},
    });
  }

  record(episodeId, kind, { data = {}, mentions = [], idempotencyKey } = {}) {
    return this.#requestWithIdempotency(
      this.#brainUrl(`/episodes/${encodeURIComponent(episodeId)}/record`),
      { method: 'POST', body: { kind, data, mentions }, idempotencyKey },
    );
  }

  closeEpisode(episodeId, outcome, { idempotencyKey } = {}) {
    return this.#requestWithIdempotency(
      this.#brainUrl(`/episodes/${encodeURIComponent(episodeId)}/close`),
      { method: 'POST', body: { outcome }, idempotencyKey },
    );
  }

  // ── trust ────────────────────────────────────────────────────────────────────

  trustAnswer(req) {
    return this.#request(this.#brainUrl('/trust/answer'), { method: 'POST', body: req });
  }

  trustCapture(key, claim) {
    return this.#request(this.#brainUrl('/trust/capture'), { method: 'POST', body: { key, ...claim } });
  }

  trustEvidence(id, evidence, { idempotencyKey } = {}) {
    return this.#requestWithIdempotency(
      this.#brainUrl('/trust/evidence'),
      { method: 'POST', body: { id, ...evidence }, idempotencyKey },
    );
  }

  trustStats() {
    return this.#request(this.#brainUrl('/trust/stats'));
  }

  // ── admin trust ───────────────────────────────────────────────────────────────

  declareTrustKey(key, decl) {
    return this.#request(
      `${this.#brainUrl('/admin/trust/keys')}`,
      { method: 'POST', body: { key, ...decl }, admin: true },
    );
  }

  /**
   * Submit admin trust evidence (E5 approve/reject) — only admin token may do this.
   * @param {string} id claim id
   * @param {{ kind: 'E5', decision: 'approve'|'reject', event_id: string, subject: string }} evidence
   */
  adminTrustEvidence(id, evidence) {
    return this.#request(
      `${this.#brainUrl('/admin/trust/evidence')}`,
      { method: 'POST', body: { id, ...evidence }, admin: true },
    );
  }

  // ── internal helper with idempotency key ─────────────────────────────────────

  async #requestWithIdempotency(url, { method = 'GET', body, idempotencyKey } = {}) {
    const bearerToken = this.token;
    const headers = {
      'Authorization': `Bearer ${bearerToken}`,
      'Accept': 'application/json',
    };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    const response = await fetch(url, {
      method,
      headers,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      redirect: 'error',
    });
    const text = await response.text();
    let data;
    try { data = JSON.parse(text); } catch { data = { message: text }; }
    if (!response.ok) {
      const err = new Error(data?.message ?? `HTTP ${response.status}`);
      err.status = response.status;
      err.code = data?.code ?? 'request_failed';
      err.message = data?.message ?? `HTTP ${response.status}`;
      throw err;
    }
    return data;
  }
}
