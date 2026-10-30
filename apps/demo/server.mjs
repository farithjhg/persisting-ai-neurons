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
import { DEMO_SEED, DEMO_TRUST_KEYS, KNOWLEDGE_TEMPLATE } from './seed-data.mjs';
import { connectMongo, getConfig, saveConfig } from './mongo-config.mjs';

// ── Load environment ──────────────────────────────────────────────────────────

dotenv({ path: '/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.env' });

const __dirname = fileURLToPath(new URL('.', import.meta.url));
const port = Number(process.env.DEMO_PORT ?? 5174);

// ── Runtime/connection state ──────────────────────────────────────────────────

let runtime = null;
let brainClient = null;
let chatHandler = null;
let currentAnthropicKey = process.env.ANTHROPIC_API_KEY;

/**
 * Wire up BrainClient and ChatHandler from a connection object.
 * @param {{ base_url: string, brain: string, token: string, adminToken: string }} conn
 * @param {{ anthropicKey?: string, llmModel?: string, brainName?: string, brainDomain?: string }} [cfg]
 */
function wireUp(conn, cfg = {}) {
  const { anthropicKey, llmModel, brainName, brainDomain } = cfg;
  if (anthropicKey !== undefined) currentAnthropicKey = anthropicKey;
  brainClient = new BrainClient(conn.base_url, conn.brain, conn.token, conn.adminToken);
  chatHandler = createChatHandler({
    connection: conn,
    anthropicKey: currentAnthropicKey,
    llmModel,
    brainName,
    brainDomain,
  });
  chatHandler.setBrainClient(brainClient);
}

/**
 * Read the stored brain config from MongoDB (name, domain, llm_model, llm_api_key)
 * and (re)wire the brain client + chat handler with those values. When no config
 * exists, defaults apply: default model literal and a generic system prompt.
 */
async function rewireFromConfig() {
  const config = mongoConnected && db ? await getConfig(db) : null;
  const llmModel = config?.llm_model || '';
  const brainName = config?.name || '';
  const brainDomain = config?.domain || '';
  const anthropicKey = config?.llm_api_key || currentAnthropicKey;
  wireUp(runtime.connectionFor('support-demo'), { anthropicKey, llmModel, brainName, brainDomain });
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

runtime = await createDemoRuntime();
await rewireFromConfig();

// ── Express app ───────────────────────────────────────────────────────────────

const app = express();
app.disable('x-powered-by');
app.use(express.json({ limit: '1mb' }));

// ── Routes ────────────────────────────────────────────────────────────────────

/**
 * validateKnowledgeDoc(doc) — returns { valid: true } or { valid: false, message: string }.
 */
function validateKnowledgeDoc(doc) {
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return { valid: false, message: 'Knowledge document must be a JSON object.' };
  }
  if (!Array.isArray(doc.facts) || doc.facts.length === 0) {
    return { valid: false, message: '`facts` must be a non-empty array.' };
  }
  for (const fact of doc.facts) {
    if (typeof fact.id !== 'string' || !fact.id.trim()) {
      return { valid: false, message: 'Each fact must have a string `id`.' };
    }
    if (typeof fact.type !== 'string' || !fact.type.trim()) {
      return { valid: false, message: `Fact "${fact.id}" must have a string \`type\`.` };
    }
  }
  if (Array.isArray(doc.relationships)) {
    for (const rel of doc.relationships) {
      if (typeof rel.from !== 'string' || typeof rel.rel !== 'string' || typeof rel.to !== 'string') {
        return { valid: false, message: 'Each relationship must have string `from`, `rel`, and `to` fields.' };
      }
    }
  }
  if (Array.isArray(doc.rules)) {
    for (const rule of doc.rules) {
      if (typeof rule.id !== 'string' || !rule.id.trim()) {
        return { valid: false, message: 'Each rule must have a string `id`.' };
      }
      if (typeof rule.check !== 'string' || !rule.check.trim()) {
        return { valid: false, message: `Rule "${rule.id}" must have a string \`check\`.` };
      }
    }
  }
  return { valid: true };
}

/**
 * GET /api/brain/template
 * Returns a template knowledge document the user can fill in and POST to /api/brain/seed.
 */
app.get('/api/brain/template', (req, res) => {
  res.json(KNOWLEDGE_TEMPLATE);
});

/**
 * POST /api/brain/seed
 * Seeds facts, synapses/relationships, constraints/rules, and trust keys into the brain.
 * Accepts an optional JSON body with a knowledge document ({ facts, relationships, rules }).
 * Falls back to DEMO_SEED when no facts array is provided.
 */
app.post('/api/brain/seed', async (req, res) => {
  const body = req.body ?? {};
  const useKnowledgeDoc = Array.isArray(body.facts);

  const seeded = { facts: 0, relationships: 0, rules: 0 };
  const errors = [];

  if (useKnowledgeDoc) {
    const validation = validateKnowledgeDoc(body);
    if (!validation.valid) {
      return res.status(400).json({ error: validation.message, code: 'validation' });
    }

    // Seed facts
    for (const fact of body.facts) {
      try {
        // Fold top-level name/description into props so they persist in the
        // brain (which stores type+props only). Explicit props win on collision.
        const props = {
          ...(fact.name ? { name: fact.name } : {}),
          ...(fact.description ? { description: fact.description } : {}),
          ...(fact.props ?? {}),
        };
        await brainClient.putFact(fact.id, fact.type, props);
        seeded.facts++;
      } catch (err) {
        errors.push({ item: fact.id, error: err.message ?? String(err) });
      }
    }

    // Seed relationships
    if (Array.isArray(body.relationships)) {
      for (const rel of body.relationships) {
        try {
          await brainClient.putSynapse(rel.from, rel.rel, rel.to);
          seeded.relationships++;
        } catch (err) {
          errors.push({ item: `${rel.from} → ${rel.to}`, error: err.message ?? String(err) });
        }
      }
    }

    // Seed rules
    if (Array.isArray(body.rules)) {
      // Forward the check-kind operands the brain's constraint engine requires.
      // A `check` with no operands (e.g. a bare `path_hits_record`) is rejected by
      // the brain with HTTP 400 — descriptive policy belongs in an faq fact, not a rule.
      const RULE_META = new Set(['id', 'check', 'on_fail', 'name', 'description']);
      for (const rule of body.rules) {
        try {
          // Everything that isn't rule metadata is a check operand (paths, against,
          // values, allowed, expect, left, op, right, set, min, max, ref, a, b, keys, record).
          const operands = Object.fromEntries(
            Object.entries(rule).filter(([k]) => !RULE_META.has(k)),
          );
          await brainClient.putConstraint(rule.id, {
            shape: rule.check,
            on_fail: rule.on_fail ?? 'refuse',
            owner: 'usecase:support-demo',
            engine: 'constraint/v1',
            ...(rule.name ? { name: rule.name } : {}),
            ...(rule.description ? { description: rule.description } : {}),
            ...operands,
          });
          seeded.rules++;
        } catch (err) {
          errors.push({ item: rule.id, error: err.message ?? String(err) });
        }
      }
    }
  } else {
    // Fallback: DEMO_SEED (backwards compat)
    for (const fact of DEMO_SEED.facts) {
      try {
        await brainClient.putFact(fact.id, fact.type, fact.props);
        seeded.facts++;
      } catch (err) {
        errors.push({ item: fact.id, error: err.message ?? String(err) });
      }
    }
    for (const syn of DEMO_SEED.synapses) {
      try {
        await brainClient.putSynapse(syn.src, syn.rel, syn.dst);
        seeded.relationships++;
      } catch (err) {
        errors.push({ item: `${syn.src} → ${syn.dst}`, error: err.message ?? String(err) });
      }
    }
    for (const constraint of DEMO_SEED.constraints) {
      const { id, ...rule } = constraint;
      try {
        await brainClient.putConstraint(id, rule);
        seeded.rules++;
      } catch (err) {
        errors.push({ item: id, error: err.message ?? String(err) });
      }
    }
  }

  // Always seed DEMO_TRUST_KEYS regardless of mode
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

  res.json({ seeded, errors });
});

/**
 * POST /api/brain/reset
 * Resets the support-demo brain (new empty brain, fresh tokens).
 */
app.post('/api/brain/reset', async (req, res) => {
  await runtime.reset('support-demo');
  await rewireFromConfig();
  res.json({ reset: true });
});

/**
 * GET /api/brain/state
 * Returns brain info, facts listing, and constraints count.
 */
app.get('/api/brain/state', async (req, res) => {
  const info = await brainClient.brainInfo();
  const factsResult = await brainClient.facts({ limit: 100 });
  let constraintsCount = 0;
  try {
    const cData = await brainClient.constraints();
    const list = Array.isArray(cData) ? cData : Array.isArray(cData?.constraints) ? cData.constraints : [];
    constraintsCount = list.length;
  } catch {
    // non-fatal
  }

  // Build the synapse/edge list so the UI can count connections per fact.
  // facts() carries no embedded synapses, so read each fact's FACT edges via
  // GET /admin/facts/{id} ({ out:[{rel,dst}], in:[{src,rel}] }) and flatten
  // them into { src, rel, dst } entries (deduped). Non-fatal: on failure we
  // return an empty list and the UI simply shows 0 connections.
  const synapses = [];
  try {
    const factList = Array.isArray(factsResult?.facts)
      ? factsResult.facts
      : Array.isArray(factsResult)
        ? factsResult
        : [];
    const seenEdges = new Set();
    const details = await Promise.all(
      factList.map(f => {
        const id = f.id ?? f.fact_id;
        return id ? brainClient.fact(id).catch(() => null) : null;
      }),
    );
    for (let i = 0; i < factList.length; i++) {
      const id = factList[i].id ?? factList[i].fact_id;
      const detail = details[i];
      if (!id || !detail) continue;
      for (const edge of (detail.out ?? [])) {
        const dst = edge.dst;
        const rel = edge.rel;
        if (!dst) continue;
        const key = `${id}|${rel}|${dst}`;
        if (!seenEdges.has(key)) {
          seenEdges.add(key);
          synapses.push({ src: id, rel, dst });
        }
      }
    }
  } catch {
    // non-fatal — leave synapses empty
  }

  res.json({ info, facts: factsResult, constraints: constraintsCount, synapses });
});

/**
 * GET /api/brain/constraints
 * Returns the live constraints currently stored in the brain.
 * Falls back to an empty array (not DEMO_SEED) if the brain call fails.
 */
app.get('/api/brain/constraints', async (req, res) => {
  try {
    const data = await brainClient.constraints();
    // Brain may return { constraints: [...] } or an array directly
    const list = Array.isArray(data) ? data : Array.isArray(data?.constraints) ? data.constraints : [];
    res.json({ constraints: list });
  } catch {
    res.json({ constraints: [] });
  }
});

/**
 * GET /api/config/status
 * Returns MongoDB + brain config status. Never includes llm_api_key.
 */
app.get('/api/config/status', async (req, res) => {
  if (!mongoConnected) {
    return res.json({ status: 'unavailable', message: 'MongoDB not connected' });
  }
  const config = await getConfig(db);
  return res.json({
    status: config ? 'configured' : 'unconfigured',
    has_api_key: !!(config?.llm_api_key),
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
  // Omit llm_api_key and MongoDB _id from the response
  const { llm_api_key: _key, _id, ...safeConfig } = config;
  return res.json(safeConfig);
});

/**
 * POST /api/config
 * Upserts brain config and re-wires chatHandler with the new API key.
 * Body: { name, domain, llm_provider, llm_api_key?, llm_model? }
 * If llm_api_key is absent or empty string, the stored key is preserved.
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

  // Build the config update — only include llm_api_key when the caller provides a non-empty value
  const incoming = {
    brain_id: 'default',
    name: name.trim(),
    domain: domain.trim(),
    llm_provider: llm_provider.trim(),
    llm_model: typeof llm_model === 'string' ? llm_model : '',
  };
  const newKey = typeof llm_api_key === 'string' ? llm_api_key.trim() : '';
  if (newKey) {
    incoming.llm_api_key = newKey;
  }
  // If no new key supplied, preserve whatever is already stored (pass no llm_api_key field)
  await saveConfig(db, incoming);

  // Re-wire chat handler: use new key if provided, else keep currentAnthropicKey
  if (newKey) {
    currentAnthropicKey = newKey;
  }
  // Re-read the stored config (name/domain/model/key) and rewire from it.
  await rewireFromConfig();
  return res.json({ saved: true });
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
