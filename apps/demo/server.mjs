/**
 * server.mjs — Express 5 demo server for the Virtual Waiter consult layer.
 *
 * The demo rides the waiter server's Brain-as-a-service consult edge (POST /consult,
 * GET /consult/metrics). It boots a Brunchit-Chueca-seeded examples.waiter_brain.server, proxies
 * guest turns through it, and surfaces the HIT (🧠 Brain, 0 LLM) vs MISS (🤖 LLM, +1)
 * story plus the live metrics (LLM calls per visit + running HIT rate) that trend down
 * as the Brain learns.
 *
 * Start: npm start  (prints {"listening":"http://127.0.0.1:<port>"} once ready)
 */

import express from 'express';
import { resolve } from 'node:path';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { config as dotenv } from 'dotenv';
import { startWaiterServer } from './waiter-server.mjs';
import WaiterClient from './waiter-client.mjs';
import { connectMongo, getConfig, saveConfig } from './mongo-config.mjs';

// ── Load environment ──────────────────────────────────────────────────────────

dotenv({ path: '/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.env' });

const __dirname = fileURLToPath(new URL('.', import.meta.url));
const repoRoot = resolve(__dirname, '../..');
const port = Number(process.env.DEMO_PORT ?? 5174);

// ── Runtime/connection state ──────────────────────────────────────────────────

let waiter = null;         // { baseUrl, consultToken, close }
let waiterClient = null;   // WaiterClient bound to the running waiter server

/**
 * Read the stored brain config from MongoDB. The only consult-relevant override is
 * the model id (llm_model); the api key/workspace come from the parent .env the waiter
 * process already reads. Returns null when Mongo is absent (graceful degradation).
 */
async function readConfig() {
  return (mongoConnected && db) ? await getConfig(db) : null;
}

/**
 * Return false and send a 503 response when MongoDB is unavailable.
 * @param {import('express').Response} res
 * @returns {boolean}
 */
function requireMongo(res) {
  if (!mongoConnected || !db) {
    res.status(503).json({ error: 'MongoDB not configured.', code: 'mongo_unavailable' });
    return false;
  }
  return true;
}

// ── Bootstrap ─────────────────────────────────────────────────────────────────

const { db, connected: mongoConnected } = await connectMongo();

// A stored llm_model (if any) overrides the waiter consult resolver's default model id.
// The api key/workspace come from the parent .env the waiter process reads directly.
const bootConfig = await readConfig();
const consultModel = (typeof bootConfig?.llm_model === 'string' && bootConfig.llm_model.trim())
  ? bootConfig.llm_model.trim()
  : undefined;

waiter = await startWaiterServer({ consultModel });
waiterClient = new WaiterClient(waiter.baseUrl, waiter.consultToken);

// ── Express app ───────────────────────────────────────────────────────────────

const app = express();
app.disable('x-powered-by');
app.use(express.json({ limit: '1mb' }));

// ── Routes ────────────────────────────────────────────────────────────────────

/**
 * GET /api/menu
 * The Brunchit Chueca menu the consult Brain boots seeded with — the Brain Setup panel
 * renders it so the demo visibly starts seeded from the real restaurant (not DEMO_SEED).
 */
app.get('/api/menu', async (req, res) => {
  try {
    const raw = await readFile(resolve(repoRoot, 'docs', 'brunchit-waiter-menu.json'), 'utf-8');
    const menu = JSON.parse(raw);
    const items = Object.entries(menu.items ?? {}).map(([id, it]) => ({
      id,
      name: it.name,
      category: it.category,
      price_eur: it.price_eur,
      description: it.description ?? '',
    }));
    res.json({
      restaurant: menu.restaurant?.name ?? 'Brunchit Chueca',
      items,
      allergens: Object.keys(menu.allergens ?? {}),
      service_flow: (menu.service_flow ?? []).map(([stage]) => stage),
    });
  } catch (err) {
    res.status(500).json({ error: 'Could not read the Brunchit menu.', code: 'menu_unavailable' });
  }
});

/**
 * POST /api/chat
 * One guest turn through the consult edge.
 * Body: { message, visit_id? }
 * Returns: { reply, outcome, llm_calls, reason, vetoed, safe_alternatives, visit_id,
 *            live_state_required }
 */
app.post('/api/chat', async (req, res, next) => {
  const { message, visit_id } = req.body ?? {};
  if (typeof message !== 'string' || !message.trim()) {
    return res.status(400).json({ error: 'message is required.', code: 'validation' });
  }
  try {
    const c = await waiterClient.consult({ message: message.trim(), visit_id });
    res.status(201).json({
      reply: c.answer ?? '',
      outcome: c.outcome,                       // 'HIT' | 'MISS'
      llm_calls: c.llm_calls ?? 0,
      reason: c.reason ?? '',
      vetoed: c.vetoed ?? null,
      safe_alternatives: c.safe_alternatives ?? null,
      visit_id: c.visit_id,
      live_state_required: c.live_state_required ?? false,
    });
  } catch (err) {
    next(err);
  }
});

/**
 * GET /api/metrics
 * Proxies GET /consult/metrics: aggregate HIT rate + LLM-per-visit trend the UI charts.
 */
app.get('/api/metrics', async (req, res, next) => {
  try {
    res.json(await waiterClient.metrics());
  } catch (err) {
    next(err);
  }
});

/**
 * GET /api/config/status
 * Returns MongoDB + model-override status. Never includes the api key.
 */
app.get('/api/config/status', async (req, res) => {
  if (!mongoConnected) {
    return res.json({ status: 'unavailable', message: 'MongoDB not connected' });
  }
  const config = await getConfig(db);
  return res.json({
    status: config ? 'configured' : 'unconfigured',
    name: config?.name ?? null,
    domain: config?.domain ?? null,
    llm_provider: config?.llm_provider ?? null,
    llm_model: config?.llm_model ?? null,
  });
});

/**
 * GET /api/config
 * Returns the full brain config (minus llm_api_key).
 */
app.get('/api/config', async (req, res) => {
  if (!requireMongo(res)) return;
  const config = await getConfig(db);
  if (!config) {
    return res.status(404).json({ error: 'No config found.', code: 'not_found' });
  }
  const { llm_api_key: _key, _id, ...safeConfig } = config;
  return res.json(safeConfig);
});

/**
 * POST /api/config
 * Upserts brain config. Only the llm_model override takes effect on the NEXT restart of
 * the waiter server (the model id is a process launch arg). Body:
 * { name, domain, llm_provider, llm_api_key?, llm_model? }
 */
app.post('/api/config', async (req, res) => {
  if (!requireMongo(res)) return;
  const { name, domain, llm_provider, llm_api_key, llm_model } = req.body ?? {};
  if (typeof name !== 'string' || !name.trim()) {
    return res.status(400).json({ error: 'name is required.', code: 'validation' });
  }
  if (typeof domain !== 'string' || !domain.trim()) {
    return res.status(400).json({ error: 'domain is required.', code: 'validation' });
  }
  if (typeof llm_provider !== 'string' || !llm_provider.trim()) {
    return res.status(400).json({ error: 'llm_provider is required.', code: 'validation' });
  }
  const incoming = {
    brain_id: 'default',
    name: name.trim(),
    domain: domain.trim(),
    llm_provider: llm_provider.trim(),
    llm_model: typeof llm_model === 'string' ? llm_model : '',
  };
  const newKey = typeof llm_api_key === 'string' ? llm_api_key.trim() : '';
  if (newKey) incoming.llm_api_key = newKey;
  await saveConfig(db, incoming);
  return res.json({ saved: true, note: 'Model override applies on the next server start.' });
});

// ── Static assets ─────────────────────────────────────────────────────────────

app.use('/assets/icons', express.static(resolve(__dirname, 'node_modules/lucide/dist/umd')));
app.use('/assets/sans', express.static(resolve(__dirname, 'node_modules/@fontsource/ibm-plex-sans/files')));
app.use('/assets/mono', express.static(resolve(__dirname, 'node_modules/@fontsource/ibm-plex-mono/files')));
app.use(express.static(resolve(__dirname, 'public')));

// ── 404 fallback ──────────────────────────────────────────────────────────────

app.use((req, res) => {
  res.status(404).json({ error: 'Route not found.', code: 'not_found' });
});

// ── Error handler (4-arg, Express 5 convention) ───────────────────────────────

// eslint-disable-next-line no-unused-vars
app.use((error, req, res, next) => {
  const status =
    error.type === 'entity.too.large' ? 413 :
    error.type === 'entity.parse.failed' ? 400 :
    (error.status >= 400 && error.status < 600) ? error.status :
    error.status === 0 ? 502 : 500;
  const isClientError = status >= 400 && status < 500;
  if (!isClientError) console.error('[server error]', error.message ?? error);
  res.status(status).json({
    error: isClientError ? (error.message ?? 'Bad request.') : 'Consult request failed.',
    code: error.code ?? (status === 422 ? 'validation' : 'request_failed'),
  });
});

// ── Listen ────────────────────────────────────────────────────────────────────

const server = app.listen(port, '127.0.0.1', () => {
  console.log(JSON.stringify({ listening: 'http://127.0.0.1:' + server.address().port }));
});

server.on('error', err => {
  console.error('Server error:', err.message);
  process.exit(1);
});

// ── Graceful shutdown ─────────────────────────────────────────────────────────

let closing = false;
const shutdown = async () => {
  if (closing) return;
  closing = true;
  server.close(async () => {
    try { await waiter?.close(); } catch (err) { console.error('Waiter close error:', err.message); }
  });
};

process.once('SIGTERM', shutdown);
process.once('SIGINT', shutdown);
