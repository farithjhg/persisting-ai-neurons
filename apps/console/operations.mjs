import { randomUUID } from 'node:crypto';
import { brainOpenApi, assertSchema } from './contracts.mjs';
import { InputError } from './seed.mjs';

// The credential each route takes; GET /v1/health takes none.
const authOf = security => {
  const scheme = Object.keys(security[0] ?? {})[0];
  return { AdminToken: 'admin', ConnectorToken: 'connector', VerifierToken: 'verifier', BrainToken: 'brain' }[scheme] ?? 'none';
};
const tokenOf = (connection, auth) => ({ brain: connection.token, admin: connection.adminToken, connector: connection.connectorToken, verifier: connection.verifierToken })[auth];

export const operations = Object.entries(brainOpenApi.paths).flatMap(([path, methods]) => Object.entries(methods).map(([method, operation]) => ({
  id: operation.operationId, method: method.toUpperCase(), path, summary: operation.summary,
  group: path.includes('/trust/') ? 'trust' : path.endsWith('/query') ? 'query' : path.includes('/knowledge/') ? 'knowledge' : path.includes('/synapses/') ? 'relationships' : path.includes('/admin/facts') ? 'facts' : path.includes('/constraints') ? 'constraints' : path.includes('/signals') ? 'signals' : path.includes('/episodes') ? 'episodes' : 'connection',
  auth: authOf(operation.security), parameters: operation.parameters,
  body_schema: operation.requestBody?.content['application/json'].schema ?? null,
  keyed: operation.parameters.some(parameter => parameter.name === 'Idempotency-Key'),
})));

export function prepareOperation(connection, input) {
  assertSchema('ExecuteInput', input);
  const operation = operations.find(item => item.id === input.operation_id);
  if (!operation) throw new InputError('Unknown operation.', 404);
  const origin = new URL(connection.base_url);
  if (!['http:', 'https:'].includes(origin.protocol) || origin.username || origin.password || origin.search || origin.hash || origin.pathname !== '/') throw new InputError('A configured URL origin is required.');
  const parameters = input.path ?? {};
  const expected = operation.parameters.filter(parameter => parameter.in === 'path' && parameter.name !== 'brain').map(parameter => parameter.name);
  if (Object.keys(parameters).some(key => !expected.includes(key))) throw new InputError('Unknown path parameter. The Brain name comes from the selected connection.');
  for (const key of expected) if (!parameters[key] || parameters[key].length > 512 || ['.', '..'].includes(parameters[key])) throw new InputError(`A non-empty, non-traversing path parameter is required: ${key}`);
  const path = operation.path.replace(/\{([^}]+)\}/g, (_, key) => encodeURIComponent(key === 'brain' ? connection.brain : parameters[key]));
  const url = new URL(path, origin);
  const allowedQueries = operation.parameters.filter(parameter => parameter.in === 'query').map(parameter => parameter.name);
  for (const [key, value] of Object.entries(input.query ?? {})) {
    if (!allowedQueries.includes(key) && !(allowedQueries.includes('props.<key>') && /^props\..+/.test(key))) throw new InputError(`Unknown query parameter: ${key}`);
    url.searchParams.set(key, String(value));
  }
  if (input.raw_body !== undefined && input.body !== undefined) throw new InputError('Use body or raw_body, not both.');
  const body = input.raw_body ?? (input.body === undefined ? undefined : JSON.stringify(input.body));
  if (operation.method === 'GET' && body !== undefined) throw new InputError('GET requests cannot have a body.');
  if (body && Buffer.byteLength(body, 'utf8') > 200000) throw new InputError('The explorer request body is limited to 200 KB.', 413);
  if (operation.method !== 'GET' && input.confirm_write !== true) throw new InputError('Explicit write confirmation is required.', 409);
  if (operation.method === 'PUT' && input.confirm_replace !== true) throw new InputError('PUT may replace existing data; explicit replacement confirmation is required.', 409);
  if (operation.method === 'DELETE' && input.confirm_delete !== true) throw new InputError('Explicit deletion confirmation is required.', 409);
  const auth = !input.auth || input.auth === 'auto' ? operation.auth : input.auth;
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (input.idempotency_key !== undefined) headers['Idempotency-Key'] = input.idempotency_key;
  return { operation, auth, url: url.toString(), path: url.pathname + url.search, headers, body };
}

export async function executeOperation(connection, input, transport = fetch) {
  const prepared = prepareOperation(connection, input);
  const { operation, auth, url, path, headers, body } = prepared;
  // A credential the connection does not hold is simply not sent: the Brain answers 401/403 as it would to anyone.
  const token = auth === 'none' ? undefined : tokenOf(connection, auth);
  const credentials = token ? { Authorization: `Bearer ${token}` } : {};
  const result = {
    id: randomUUID(), brain_id: connection.id, operation_id: operation.id, at: new Date().toISOString(),
    request: { method: operation.method, url, path, auth, headers, body: body ?? null },
    response: { status: 0, headers: {}, body: null, raw_body: '' }, ms: 0, effect: 'unknown',
  };
  const started = performance.now();
  try {
    const response = await transport(url, { method: operation.method, headers: { ...headers, ...credentials }, body, signal: AbortSignal.timeout(10000), redirect: 'error' });
    const raw = await response.text();
    let parsed;
    try { parsed = JSON.parse(raw); } catch { parsed = raw; }
    result.response = { status: response.status, headers: Object.fromEntries([...response.headers].filter(([name]) => ['content-type', 'content-length', 'retry-after', 'date'].includes(name))), body: parsed, raw_body: raw };
    result.effect = operation.method === 'GET' ? 'read' : response.status >= 500 ? 'unknown' : response.ok ? 'acknowledged' : 'rejected';
  } catch {
    result.response.body = { code: 'transport_error', error: 'No complete response. Check the Brain before retrying a mutation.' };
    result.response.raw_body = JSON.stringify(result.response.body);
    if (operation.method === 'GET') result.effect = 'read';
  }
  result.ms = Math.round((performance.now() - started) * 100) / 100;
  return result;
}