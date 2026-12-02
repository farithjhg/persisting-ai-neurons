import express from 'express';
import { randomUUID } from 'node:crypto';
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, resolve } from 'node:path';
import { execFileSync } from 'node:child_process';
import { config as dotenv } from 'dotenv';
import { BrainClient } from '../../clients/typescript/src/index.ts';
import { InputError, previewSeed, importSeed } from './seed.mjs';
import { answer, feedback, readKnowledge, defaultProfile, validateProfile, prepareTrust } from './chat.mjs';
import { assertSchema } from './contracts.mjs';
import { operations, executeOperation } from './operations.mjs';
import { createDemoRuntime } from './demo-runtime.mjs';
import { createAnthropicClient, createAnthropicModel, createLiveChat, defaultDemoModel } from './live-chat.mjs';
import { createReuseChat, inputObject } from './reuse-chat.mjs';
import { readJournal, readLearned, JOURNAL } from './interactions.mjs';
import { readBrainMap } from './brain-map.mjs';

const directory = fileURLToPath(new URL('.', import.meta.url));
const repository = resolve(directory, '../..');
// The brain whose MCP interactions the Interactions view shows: this repository's own shared brain unless configured,
// found where examples/repo_brain/location.py puts it (inside the Git directory every worktree shares).
export function defaultInteractionsBrain() {
  const configured = process.env.CONSOLE_INTERACTIONS_BRAIN ?? process.env.NEURONS_REPO_BRAIN;
  if (configured) return resolve(repository, configured);
  try {
    const common = execFileSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: repository, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    if (common) return join(common, 'neurons', 'repo-brain');
  } catch { /* not a Git checkout */ }
  return resolve(repository, '.neurons/repo-brain');
}

export function loadConnections() {
  dotenv({ path: resolve(repository, '.env'), quiet: true });
  const path = process.env.CONSOLE_CONNECTIONS ?? resolve(directory, 'connections.local.json');
  const configuration = existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : {
    brains: [{ id: 'support', label: process.env.CONSOLE_BRAIN_LABEL ?? 'Support lab', brain: process.env.CONSOLE_BRAIN_NAME ?? 'demo-support', base_url: process.env.CONSOLE_BRAIN_URL ?? 'http://127.0.0.1:8001', token_env: 'NEURONS_BRAIN_TOKEN', admin_token_env: 'NEURONS_ADMIN_TOKEN', connector_token_env: 'NEURONS_CONNECTOR_TOKEN', verifier_token_env: 'NEURONS_VERIFIER_TOKEN' }],
  };
  if (!Array.isArray(configuration.brains) || !configuration.brains.length || configuration.brains.length > 20) throw new InputError('Configure between 1 and 20 Brain connections.');
  const seen = new Set();
  return configuration.brains.map(entry => {
    if (typeof entry.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(entry.id) || seen.has(entry.id)) throw new InputError('Connection IDs must be unique URL-safe names.');
    seen.add(entry.id);
    if (typeof entry.label !== 'string' || !entry.label.trim() || typeof entry.brain !== 'string' || !entry.brain.trim()) throw new InputError('Each connection needs a label and Brain name.');
    const url = new URL(entry.base_url);
    if (url.username || url.password || url.search || url.hash || url.pathname !== '/' || !['http:', 'https:'].includes(url.protocol)) throw new InputError('Brain URLs must be HTTP(S) origins without embedded credentials.');
    if (url.protocol === 'http:' && !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) throw new InputError('Remote Brain connections require HTTPS.');
    const token = process.env[entry.token_env];
    const adminToken = process.env[entry.admin_token_env];
    if (!token || !adminToken || token === adminToken || !/^[!-~]+$/.test(token) || !/^[!-~]+$/.test(adminToken)) throw new InputError(`Configure distinct printable tokens in the environment for connection ${entry.id}.`);
    // Optional trust credentials: without them the connector and verifier routes answer 401/403.
    const connectorToken = entry.connector_token_env ? process.env[entry.connector_token_env] || undefined : undefined;
    const verifierToken = entry.verifier_token_env ? process.env[entry.verifier_token_env] || undefined : undefined;
    const all = [token, adminToken, connectorToken, verifierToken].filter(Boolean);
    if (new Set(all).size !== all.length || !all.every(value => /^[!-~]+$/.test(value))) throw new InputError(`Configure distinct printable trust tokens in the environment for connection ${entry.id}.`);
    return { id: entry.id, label: entry.label, brain: entry.brain, base_url: url.origin, token, adminToken, connectorToken, verifierToken };
  });
}

export function resolveAnthropicWorkspaceId(environment, local) {
  const configured = environment?.trim() || local;
  if (!configured) return null;
  if (typeof configured !== 'string' || !/^wrkspc_[A-Za-z0-9_-]{1,160}$/.test(configured)) throw new InputError('ANTHROPIC_WORKSPACE_ID must be a valid workspace ID.');
  return configured;
}

export function loadAnthropicWorkspaceId() {
  const path = resolve(directory, 'anthropic.local.json');
  const local = existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')).workspace_id : null;
  return resolveAnthropicWorkspaceId(process.env.ANTHROPIC_WORKSPACE_ID, local);
}

export function createApp(connections, { demoRuntime = null, anthropic = null, demoModel = null, anthropicWorkspaceIdConfigured = !!process.env.ANTHROPIC_WORKSPACE_ID, clientDemo = false, interactionsBrain = null } = {}) {
  const app = express();
  const session = randomUUID();
  const registry = new Map(connections.map(connection => [connection.id, connection]));
  const liveModelAvailable = !!anthropic || !!demoModel;
  const plans = new Map();
  const conversations = new Map();
  const busy = new Set();
  app.disable('x-powered-by');
  app.use((request, response, next) => {
    const hosts = [`127.0.0.1:${request.socket.localPort}`, `localhost:${request.socket.localPort}`];
    if (!hosts.includes(request.headers.host)) return response.status(403).json({ error: 'Local host required.', code: 'forbidden' });
    const origin = request.headers.origin;
    if (origin && origin !== `http://${request.headers.host}`) return response.status(403).json({ error: 'Same-origin requests only.', code: 'forbidden' });
    response.set({ 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'" });
    if (request.path.startsWith('/api/')) {
      response.set('Cache-Control', 'no-store');
      if (request.path !== '/api/bootstrap' && request.headers['x-console-session'] !== session) return response.status(403).json({ error: 'A local console session is required.', code: 'forbidden' });
    }
    next();
  });
  app.use(express.json({ limit: '1mb' }));
  const connection = id => {
    const demoId = canonicalDemoId(id);
    if (demoId) {
      return typeof demoRuntime.connectionFor === 'function' ? demoRuntime.connectionFor(demoId) : demoRuntime.connection;
    }
    if (!registry.has(id)) throw new InputError('Unknown Brain connection.', 404);
    return registry.get(id);
  };
  const clientFor = (id, trace = []) => {
    const entry = connection(id);
    return new BrainClient({ baseUrl: entry.base_url, brain: entry.brain, token: entry.token, adminToken: entry.adminToken, timeoutMs: 5000, retries: 0,
      fetch: async (input, init) => {
        const start = performance.now();
        const event = { method: init.method, path: new URL(input).pathname, status: 0, complete: false, ms: 0 };
        try {
          const result = await fetch(input, { ...init, redirect: 'error' });
          event.status = result.status;
          return new Proxy(result, { get(target, property) {
            if (property === 'text') return async () => {
              try {
                const body = await target.text();
                event.complete = true;
                return body;
              } finally { event.ms = Math.round((performance.now() - start) * 100) / 100; }
            };
            const value = Reflect.get(target, property, target);
            return typeof value === 'function' ? value.bind(target) : value;
          } });
        } finally {
          event.ms = Math.round((performance.now() - start) * 100) / 100;
          trace.push(event);
        }
      },
    });
  };
  const demoConnect = id => typeof demoRuntime?.connectionFor === 'function' ? demoRuntime.connectionFor(id) : demoRuntime?.connection;
  const liveChat = demoRuntime ? createLiveChat({ clientFor, model: demoModel ?? (anthropic ? createAnthropicModel(anthropic) : null), getConnection: demoConnect }) : null;
  const reuseChat = demoRuntime ? createReuseChat({ clientFor }) : null;
  const endpointKey = entry => {
    const url = new URL(entry.base_url);
    if (['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) url.hostname = '127.0.0.1';
    return `${url.origin}/${entry.brain}`;
  };
  const demoAliases = new Map();
  if (demoRuntime) {
    const demoConnections = demoRuntime.connections ?? [demoRuntime.connection];
    for (const [id, target] of registry) {
      const found = demoConnections.find(entry => endpointKey(entry) === endpointKey(target));
      if (found) demoAliases.set(id, found.id === 'live-demo' ? 'support-demo' : found.id);
    }
    demoAliases.set('live-demo', 'support-demo');
    demoAliases.set('support-demo', 'support-demo');
    demoAliases.set('waiter-demo', 'waiter-demo');
  }
  const canonicalDemoId = id => demoAliases.get(id) ?? null;
  const resetDemo = async brainId => {
    const aliases = new Set([...registry.keys(), 'live-demo', 'support-demo', 'waiter-demo'].filter(id => canonicalDemoId(id) === brainId));
    const result = await demoRuntime.reset(brainId);
    liveChat.reset(brainId);
    reuseChat.reset(brainId);
    for (const [id, conversation] of conversations) if (aliases.has(conversation.brain_id)) conversations.delete(id);
    for (const [id, plan] of plans) if (aliases.has(plan.brain_id)) plans.delete(id);
    return result;
  };
  const exclusive = async (id, action) => {
    if (canonicalDemoId(id)) id = 'demo-workflow';
    if (busy.has(id)) throw new InputError('An operation is already running for this Brain.', 409);
    busy.add(id);
    try { return await action(); } finally { busy.delete(id); }
  };
  const conversationFor = id => {
    const conversation = conversations.get(id);
    if (!conversation) throw new InputError('Conversation is unavailable; start a new one.', 404);
    return conversation;
  };
  const demoBrainsList = () => {
    if (!demoRuntime) return [];
    const list = Array.isArray(demoRuntime.connections) ? demoRuntime.connections : [demoRuntime.connection];
    return list.map(({ id, label, brain, base_url, use_case }) => ({ id, label, brain, base_url, use_case: use_case ?? 'support' }));
  };
  app.get('/api/bootstrap', (request, response) => response.json({ session, brains: connections.map(entry => {
    const demoId = canonicalDemoId(entry.id);
    const current = demoId ? (demoRuntime.connections ?? [demoRuntime.connection]).find(item => (item.id === 'live-demo' ? 'support-demo' : item.id) === demoId) ?? entry : entry;
    return { id: entry.id, label: entry.label, brain: current.brain, base_url: current.base_url };
  }), profile: defaultProfile, reuse_demo: { available: !!reuseChat, source_mode: 'simulated', provider: 'none' }, client_demo: clientDemo,
    live_demo: { available: !!liveChat && liveModelAvailable, model: liveModelAvailable ? process.env.CONSOLE_ANTHROPIC_MODEL || defaultDemoModel : null, workspace_id_configured: anthropicWorkspaceIdConfigured, brains: demoBrainsList() } }));
  app.get('/api/demo/state', async (request, response) => {
    if (!liveChat) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    const brainId = typeof request.query.brain_id === 'string' ? request.query.brain_id : 'support-demo';
    await exclusive('demo-workflow', async () => response.json(await liveChat.state(brainId)));
  });
  app.post('/api/demo/setup', async (request, response) => {
    if (!liveChat) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    const brainId = typeof request.body?.brain_id === 'string' ? request.body.brain_id : 'support-demo';
    await exclusive('demo-workflow', async () => response.json(await liveChat.setup(brainId)));
  });
  app.post('/api/demo/conversations', async (request, response) => {
    if (!liveChat) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    const brainId = typeof request.body?.brain_id === 'string' ? request.body.brain_id : 'support-demo';
    await exclusive('demo-workflow', async () => response.status(201).json(liveChat.newConversation(brainId)));
  });
  app.post('/api/demo/chat', async (request, response) => {
    if (!liveChat) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    if (!liveModelAvailable) throw new InputError('Configure ANTHROPIC_API_KEY to use the live chatbot.', 503);
    assertSchema('DemoChatInput', request.body);
    await exclusive('demo-workflow', async () => response.status(201).json(await liveChat.ask(request.body ?? {})));
  });
  app.post('/api/demo/feedback', async (request, response) => {
    if (!liveChat) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    assertSchema('DemoFeedbackInput', request.body);
    await exclusive('demo-workflow', async () => response.json(await liveChat.feedback(request.body ?? {})));
  });
  app.post('/api/demo/reset', async (request, response) => {
    if (!liveChat || !demoRuntime) throw new InputError('The isolated interactive Brain is unavailable.', 503);
    assertSchema('DemoResetInput', request.body);
    const brainId = canonicalDemoId(request.body?.brain_id ?? 'support-demo');
    if (!brainId) throw new InputError('Choose a configured test Brain.');
    await exclusive('demo-workflow', async () => {
      await resetDemo(brainId);
      response.json(await liveChat.state(brainId));
    });
  });
  // Read-only: the MCP journal and learned weights of a local brain directory. No token, no lock, no write.
  app.get('/api/brain-map', async (request, response) => {
    if (!interactionsBrain) return response.json({ configured: false, map: null });
    response.json({ configured: true, ...(await readBrainMap(interactionsBrain)) });
  });
  app.get('/api/interactions', async (request, response) => {
    if (!interactionsBrain) return response.json({ configured: false, entries: [], learned: [], lessons: [], next: 0 });
    const after = Number(request.query.after ?? 0);
    const journal = readJournal(interactionsBrain, Number.isSafeInteger(after) && after >= 0 ? after : 0);
    response.json({ configured: true, brain: interactionsBrain.startsWith(repository) ? interactionsBrain.slice(repository.length + 1) : interactionsBrain, journal: JOURNAL, ...journal, ...(({ learned, hygiene, lessons, head, error }) => ({ learned, hygiene, lessons, head, learned_error: error }))(await readLearned(interactionsBrain)) });
  });
  app.get('/api/operations', (request, response) => response.json({ operations }));
  for (const [route, method, status] of [['conversations', 'newConversation', 201], ['chat', 'ask', 200], ['feedback', 'feedback', 200]]) {
    app.post(`/api/reuse/${route}`, async (request, response) => {
      if (!reuseChat) throw new InputError('The isolated Brain is unavailable.', 503);
      await exclusive('demo-workflow', async () => response.status(status).json(await reuseChat[method](request.body)));
    });
  }
  for (const operation of ['acquire', 'approve', 'change-source', 'state']) {
    app.post(`/api/reuse/${operation}`, async (request, response) => {
      if (!reuseChat) throw new InputError('The isolated Brain is unavailable.', 503);
      await exclusive('demo-workflow', async () => response.json(await reuseChat.sourceOperation(operation, request.body)));
    });
  }
  for (const operation of ['restart', 'reset']) {
    app.post(`/api/reuse/${operation}`, async (request, response) => {
      if (!reuseChat) throw new InputError('The isolated Brain is unavailable.', 503);
      inputObject(request.body, ['brain_id', 'confirm']);
      const brainId = canonicalDemoId(request.body.brain_id);
      if (!brainId || request.body.confirm !== true) throw new InputError('Choose a test Brain and confirm the lifecycle operation.');
      await exclusive('demo-workflow', async () => {
        const started = performance.now();
        const current = operation === 'reset' ? await resetDemo(brainId) : await demoRuntime.restart(brainId);
        response.json({ brain_id: brainId, brain: current.brain, base_url: current.base_url, operation, cleanup_pending: current.cleanup_pending === true, ms: Math.round((performance.now() - started) * 100) / 100 });
      });
    });
  }
  app.post('/api/brains/:brain/execute', async (request, response) => {
    const entry = connection(request.params.brain);
    await exclusive(['support-demo', 'waiter-demo', 'live-demo'].includes(entry.id) ? 'demo-workflow' : entry.id, async () => response.json(await executeOperation(entry, request.body)));
  });
  app.get('/api/brains/:brain/status', async (request, response) => response.json(await clientFor(request.params.brain).brainInfo()));
  app.get('/api/brains/:brain/knowledge', async (request, response) => {
    const trace = [];
    const client = clientFor(request.params.brain, trace);
    response.json({ facts: await readKnowledge(client), constraints: await client.constraints(), signals: await client.signals(), trace });
  });
  app.get('/api/brains/:brain/episodes', async (request, response) => response.json({ episodes: await clientFor(request.params.brain).episodes() }));
  app.get('/api/brains/:brain/episodes/:episode', async (request, response) => response.json(await clientFor(request.params.brain).episode(request.params.episode)));
  app.post('/api/brains/:brain/seed/preview', async (request, response) => {
    assertSchema('PreviewInput', request.body);
    const id = request.params.brain;
    await exclusive(id, async () => {
      for (const [key, plan] of plans) if (plan.expires_at < Date.now()) plans.delete(key);
      if (plans.size >= 100) throw new InputError('Too many active previews; wait for expiry.', 409);
      const trace = [];
      const preview = await previewSeed(clientFor(id, trace), request.body.seed);
      const plan = { ...preview, id: randomUUID(), expires_at: Date.now() + 600000 };
      plans.set(plan.id, { ...plan, brain_id: id, seed: request.body.seed });
      response.json({ ...plan, trace });
    });
  });
  app.post('/api/brains/:brain/seed/import', async (request, response) => {
    assertSchema('ImportInput', request.body);
    await exclusive(request.params.brain, async () => {
      const plan = plans.get(request.body.preview_id);
      if (!plan || plan.brain_id !== request.params.brain || plan.expires_at < Date.now()) throw new InputError('Preview missing, expired, or bound to another Brain.', 409);
      if (plan.replacements && !request.body.allow_replace) throw new InputError('Replacement approval is required.', 409);
      const trace = [];
      const client = clientFor(plan.brain_id, trace);
      const current = await previewSeed(client, plan.seed);
      if (current.fingerprint !== plan.fingerprint) throw new InputError('Knowledge changed since preview. Preview again.', 409);
      plans.delete(plan.id);
      response.json({ ...await importSeed(client, current, request.body.allow_replace), trace });
    });
  });
  app.post('/api/conversations', async (request, response) => {
    assertSchema('ConversationInput', request.body);
    await exclusive(request.body.brain_id, async () => {
    connection(request.body.brain_id);
    validateProfile(request.body.profile);
    if (conversations.size >= 100) throw new InputError('Session limit reached. Restart the local console to clear its memory.', 409);
    const conversation = { id: randomUUID(), brain_id: request.body.brain_id, profile: request.body.profile, turns: [] };
    // A trust profile's key is declared once, only when the Brain has none by that name (an existing key is kept).
    if (conversation.profile.trust) await prepareTrust(clientFor(request.body.brain_id), conversation);
    conversations.set(conversation.id, conversation);
    response.status(201).json(conversation);
    });
  });
  app.get('/api/brains/:brain/trust', async (request, response) => response.json(await clientFor(request.params.brain).trustStats()));
  app.get('/api/conversations/:conversation', (request, response) => response.json(conversationFor(request.params.conversation)));
  app.post('/api/conversations/:conversation/messages', async (request, response) => {
    assertSchema('MessageInput', request.body);
    const conversation = conversationFor(request.params.conversation);
    await exclusive(conversation.brain_id, async () => {
      if (conversation.turns.length >= 100) throw new InputError('Conversation limit reached. Start a new conversation.', 409);
      if (conversation.turns.some(turn => turn.status === 'answered' && !turn.feedback)) throw new InputError('Accept, reject, or skip the previous answer before continuing.', 409);
      const trace = [];
      const turn = await answer(clientFor(conversation.brain_id, trace), conversation, request.body.message, request.body.records ?? []);
      turn.trace = trace;
      conversation.turns.push(turn);
      response.status(201).json(turn);
    });
  });
  app.post('/api/conversations/:conversation/turns/:turn/feedback', async (request, response) => {
    assertSchema('FeedbackInput', request.body);
    const conversation = conversationFor(request.params.conversation);
    await exclusive(conversation.brain_id, async () => {
      const turn = conversation.turns.find(item => item.id === request.params.turn);
      if (!turn) throw new InputError('Unknown turn.', 404);
      const trace = [];
      try { await feedback(clientFor(conversation.brain_id, trace), turn, request.body.outcome); }
      finally { turn.feedback_trace = [...(turn.feedback_trace ?? []), ...trace]; }
      response.json(turn);
    });
  });
  app.use('/assets/icons', express.static(resolve(directory, 'node_modules/lucide/dist/umd')));
  app.use('/assets/sans', express.static(resolve(directory, 'node_modules/@fontsource/ibm-plex-sans/files')));
  app.use('/assets/mono', express.static(resolve(directory, 'node_modules/@fontsource/ibm-plex-mono/files')));
  app.use(express.static(resolve(directory, 'public')));
  app.use((request, response) => response.status(404).json({ error: 'Route not found.', code: 'not_found' }));
  app.use((error, request, response, next) => {
    if (error.startup) console.error('Brain startup failed:', JSON.stringify(error.startup));
    const status = error.type === 'entity.too.large' ? 413 : error.type === 'entity.parse.failed' ? 400 : error.status >= 400 && error.status < 600 ? error.status : error.status === 0 ? 502 : 500;
    response.status(status).json({ error: error instanceof InputError ? error.message : status === 400 ? 'Invalid JSON.' : status === 413 ? 'Request exceeds 1 MB.' : 'Brain request failed. Check the connection or inspect the episode.', code: error.code ?? (status === 422 ? 'validation' : 'request_failed'), ...(Array.isArray(error.trace) ? { trace: error.trace } : {}) });
  });
  return app;
}

export async function listen(app, port = 5173) {
  for (let attempt = 0; attempt < 20; attempt++) {
    try {
      return await new Promise((resolveServer, reject) => {
        const server = app.listen(port === 0 ? 0 : port + attempt, '127.0.0.1', error => error ? reject(error) : resolveServer(server));
        server.once('error', reject);
      });
    } catch (error) { if (error.code !== 'EADDRINUSE' || port === 0) throw error; }
  }
  throw new Error('No available local console port.');
}

export async function startConsole({ isolatedDemo = false, port = Number(process.env.CONSOLE_PORT ?? 5173) } = {}) {
  let configured = null;
  if (!isolatedDemo) {
    try { configured = loadConnections(); }
    catch (error) {
      // Watching an agent's stdio brain needs no Brain Server: fall back to the disposable demo Brains for the
      // server views and keep the Interactions view on the local brain directory.
      if (!(error instanceof InputError) || !/tokens/.test(error.message)) throw error;
      console.warn(`${error.message} Using disposable demo Brains; the Interactions view still reads the local brain.`);
    }
  }
  const demoRuntime = await createDemoRuntime();
  try {
    const workspaceId = isolatedDemo ? null : loadAnthropicWorkspaceId();
    const anthropic = isolatedDemo ? null : createAnthropicClient(process.env.ANTHROPIC_API_KEY, workspaceId);
    const server = await listen(createApp(configured ?? demoRuntime.connections, { demoRuntime, anthropic, anthropicWorkspaceIdConfigured: !!workspaceId, clientDemo: isolatedDemo, interactionsBrain: isolatedDemo ? null : defaultInteractionsBrain() }), port);
    return { server, demoRuntime };
  }
  catch (error) { await demoRuntime.close(); throw error; }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const isolatedDemo = process.argv.includes('--isolated-demo');
  const { server, demoRuntime } = await startConsole({ isolatedDemo });
  console.log(`Brain console: http://127.0.0.1:${server.address().port}`);
  if (isolatedDemo) console.log('Isolated demo: simulated sources, real Brain APIs, no model provider or private connections.');
  let closing = false;
  const shutdown = () => {
    if (closing) return;
    closing = true;
    server.close(async () => { await demoRuntime.close(); });
  };
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);
  if (isolatedDemo) process.stdin.once('data', shutdown);
}