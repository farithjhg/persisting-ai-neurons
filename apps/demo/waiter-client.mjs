/**
 * waiter-client.mjs — thin fetch wrapper for the waiter server's consult edge.
 *
 * Targets the waiter server's UNVERSIONED routes (NOT /v1/brains):
 *   POST /consult          { visit_id?, message }  -> one consult turn (the Consult dict)
 *   GET  /consult/metrics                          -> aggregate + per-visit LLM metrics
 *
 * All requests send `Authorization: Bearer <consult token>`. Error handling mirrors
 * brain-client.mjs: a non-2xx response throws an Error carrying { status, code, message }.
 */

export default class WaiterClient {
  /**
   * @param {string} baseUrl       e.g. 'http://127.0.0.1:53124'
   * @param {string} consultToken  the scoped consult bearer token
   */
  constructor(baseUrl, consultToken) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
    this.consultToken = consultToken;
  }

  async #request(path, { method = 'GET', body } = {}) {
    const headers = {
      'Authorization': `Bearer ${this.consultToken}`,
      'Accept': 'application/json',
    };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const response = await fetch(`${this.baseUrl}${path}`, {
      method,
      headers,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      redirect: 'error',
    });
    const text = await response.text();
    let data;
    try { data = JSON.parse(text); } catch { data = { message: text }; }
    if (!response.ok) {
      const err = new Error(data?.error ?? data?.message ?? `HTTP ${response.status}`);
      err.status = response.status;
      err.code = data?.code ?? 'request_failed';
      err.message = data?.error ?? data?.message ?? `HTTP ${response.status}`;
      throw err;
    }
    return data;
  }

  /**
   * Run one consult turn. When visit_id is omitted the server opens a visit and
   * returns its id, so the caller can keep subsequent turns on the same visit.
   * @param {{ message: string, visit_id?: string, table?: string }} param0
   */
  consult({ message, visit_id, table }) {
    const body = { message };
    if (visit_id) body.visit_id = visit_id;
    if (table) body.table = table;
    return this.#request('/consult', { method: 'POST', body });
  }

  /** Read the aggregate + per-visit consult metrics. */
  metrics() {
    return this.#request('/consult/metrics', { method: 'GET' });
  }
}
