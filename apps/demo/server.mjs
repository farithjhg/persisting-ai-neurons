/**
 * server.mjs — Express 5 BaaS demo server.
 *
 * Start: npm start
 * Prints: {"listening":"http://127.0.0.1:<port>"} after the server is ready.
 */

import express from 'express';
import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { config as dotenv } from 'dotenv';
import { createDemoRuntime } from '../console/demo-runtime.mjs';
import BrainClient from './brain-client.mjs';
import { createChatHandler } from './chat-handler.mjs';
import { DEMO_SEED, DEMO_TRUST_KEYS } from './seed-data.mjs';

// ── Load environment ──────────────────────────────────────────────────────────

dotenv({ path: '/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.env' });

const __dirname = fileURLToPath(new URL('.', import.meta.url));
const port = Number(process.env.DEMO_PORT ?? 5174);

// ── Runtime/connection state ──────────────────────────────────────────────────

let runtime = null;
let brainClient = null;
let chatHandler = null;

/**
 * Wire up BrainClient and ChatHandler from a connection object.
 * @param {{ base_url: string, brain: string, token: string, adminToken: string }} conn
 */
function wireUp(conn) {
  brainClient = new BrainClient(conn.base_url, conn.brain, conn.token, conn.adminToken);
  chatHandler = createChatHandler({ connection: conn, anthropicKey: process.env.ANTHROPIC_API_KEY });
  chatHandler.setBrainClient(brainClient);
}

// ── Bootstrap ─────────────────────────────────────────────────────────────────

runtime = await createDemoRuntime();
wireUp(runtime.connectionFor('support-demo'));

// ── Express app ───────────────────────────────────────────────────────────────

const app = express();
app.disable('x-powered-by');
app.use(express.json({ limit: '1mb' }));

// ── Routes ────────────────────────────────────────────────────────────────────

/**
 * POST /api/brain/seed
 * Seeds facts, synapses, constraints, and trust keys into the brain.
 */
app.post('/api/brain/seed', async (req, res) => {
  let factsCount = 0;
  let constraintsCount = 0;

  for (const fact of DEMO_SEED.facts) {
    await brainClient.putFact(fact.id, fact.type, fact.props);
    factsCount++;
  }

  for (const syn of DEMO_SEED.synapses) {
    await brainClient.putSynapse(syn.src, syn.rel, syn.dst);
  }

  for (const constraint of DEMO_SEED.constraints) {
    const { id, ...rule } = constraint;
    await brainClient.putConstraint(id, rule);
    constraintsCount++;
  }

  for (const trustKey of DEMO_TRUST_KEYS) {
    try {
      await brainClient.declareTrustKey(trustKey.key, {
        fields: trustKey.fields,
        risk: trustKey.risk,
        patterns: trustKey.patterns,
        template: trustKey.template,
      });
    } catch {
      // declareTrustKey may not be supported on all brain versions — non-fatal
    }
  }

  res.json({ seeded: true, facts_count: factsCount, constraints_count: constraintsCount });
});

/**
 * POST /api/brain/reset
 * Resets the support-demo brain (new empty brain, fresh tokens).
 */
app.post('/api/brain/reset', async (req, res) => {
  const conn = await runtime.reset('support-demo');
  wireUp(conn);
  res.json({ reset: true });
});

/**
 * GET /api/brain/state
 * Returns brain info, facts listing, and constraints count.
 */
app.get('/api/brain/state', async (req, res) => {
  const info = await brainClient.brainInfo();
  const factsResult = await brainClient.facts({ limit: 100 });
  res.json({ info, facts: factsResult, constraints: DEMO_SEED.constraints.length });
});

/**
 * GET /api/brain/constraints
 * Returns full constraints array from DEMO_SEED so the frontend can render rule cards.
 */
app.get('/api/brain/constraints', (req, res) => {
  res.json({ constraints: DEMO_SEED.constraints });
});

/**
 * POST /api/chat
 * Main chat endpoint. Body: { message, episode_id? }
 */
app.post('/api/chat', async (req, res) => {
  const { message, episode_id } = req.body ?? {};
  if (typeof message !== 'string' || !message.trim()) {
    return res.status(400).json({ error: 'message is required.', code: 'validation' });
  }
  const result = await chatHandler.handleChat({ message: message.trim(), episode_id });
  res.status(201).json(result);
});

/**
 * GET /api/trust
 * Returns per-claim trust state array.
 */
app.get('/api/trust', async (req, res) => {
  const claims = await chatHandler.getTrustClaims();
  res.json(claims);
});

/**
 * GET /api/stats
 * Returns aggregate chat stats.
 */
app.get('/api/stats', (req, res) => {
  res.json(chatHandler.getStats());
});

/**
 * POST /api/trust/accept
 * Body: { claim_key }
 */
app.post('/api/trust/accept', async (req, res) => {
  const { claim_key } = req.body ?? {};
  if (typeof claim_key !== 'string' || !claim_key.trim()) {
    return res.status(400).json({ error: 'claim_key is required.', code: 'validation' });
  }
  const result = await chatHandler.submitFeedback({ claim_key: claim_key.trim(), outcome: 'accept' });
  res.json(result);
});

/**
 * POST /api/trust/reject
 * Body: { claim_key }
 */
app.post('/api/trust/reject', async (req, res) => {
  const { claim_key } = req.body ?? {};
  if (typeof claim_key !== 'string' || !claim_key.trim()) {
    return res.status(400).json({ error: 'claim_key is required.', code: 'validation' });
  }
  const result = await chatHandler.submitFeedback({ claim_key: claim_key.trim(), outcome: 'reject' });
  res.json(result);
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
  if (error.startup) console.error('Brain startup failed:', JSON.stringify(error.startup));
  const status =
    error.type === 'entity.too.large' ? 413 :
    error.type === 'entity.parse.failed' ? 400 :
    (error.status >= 400 && error.status < 600) ? error.status :
    error.status === 0 ? 502 : 500;
  const isClientError = status >= 400 && status < 500;
  if (!isClientError) console.error('[server error]', error.message ?? error);
  res.status(status).json({
    error: isClientError ? (error.message ?? 'Bad request.') : 'Brain request failed.',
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
    try { await runtime.close(); } catch (err) { console.error('Runtime close error:', err.message); }
  });
};

process.once('SIGTERM', shutdown);
process.once('SIGINT', shutdown);
