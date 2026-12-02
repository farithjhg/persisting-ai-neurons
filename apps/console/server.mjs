import express from 'express';
import { randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, resolve } from 'node:path';
import { readJournal, readLearned, JOURNAL } from './interactions.mjs';
import { readBrainMap } from './brain-map.mjs';

const directory = fileURLToPath(new URL('.', import.meta.url));
const repository = resolve(directory, '../..');

// The brain the console shows: this repository's own shared brain unless configured, found where
// examples/repo_brain/location.py puts it (inside the Git directory every worktree shares).
export function defaultInteractionsBrain() {
  const configured = process.env.CONSOLE_INTERACTIONS_BRAIN ?? process.env.NEURONS_REPO_BRAIN;
  if (configured) return resolve(repository, configured);
  try {
    const common = execFileSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: repository, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    if (common) return join(common, 'neurons', 'repo-brain');
  } catch { /* not a Git checkout */ }
  return resolve(repository, '.neurons/repo-brain');
}

// Read-only: every route reads the brain directory (journal, learned weights, lessons, map). No token, no lock, no write.
export function createApp({ interactionsBrain = null } = {}) {
  const app = express();
  const session = randomUUID();
  app.disable('x-powered-by');
  app.use((request, response, next) => {
    const hosts = [`127.0.0.1:${request.socket.localPort}`, `localhost:${request.socket.localPort}`];
    if (!hosts.includes(request.headers.host)) return response.status(403).json({ error: 'Local host required.', code: 'forbidden' });
    const origin = request.headers.origin;
    if (origin && origin !== `http://${request.headers.host}`) return response.status(403).json({ error: 'Same-origin requests only.', code: 'forbidden' });
    response.set({ 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'" });
    if (request.path.startsWith('/api/')) {
      response.set('Cache-Control', 'no-store');
      if (request.method !== 'GET') return response.status(405).json({ error: 'The console is read-only.', code: 'method_not_allowed' });
      if (request.path !== '/api/bootstrap' && request.headers['x-console-session'] !== session) return response.status(403).json({ error: 'A local console session is required.', code: 'forbidden' });
    }
    next();
  });
  const brainLabel = () => interactionsBrain && (interactionsBrain.startsWith(repository) ? interactionsBrain.slice(repository.length + 1) : interactionsBrain);
  app.get('/api/bootstrap', (request, response) => response.json({ session, brain: brainLabel() }));
  app.get('/api/brain-map', async (request, response) => {
    if (!interactionsBrain) return response.json({ configured: false, map: null });
    response.json({ configured: true, ...(await readBrainMap(interactionsBrain)) });
  });
  app.get('/api/interactions', async (request, response) => {
    if (!interactionsBrain) return response.json({ configured: false, entries: [], learned: [], lessons: [], next: 0 });
    const after = Number(request.query.after ?? 0);
    const journal = readJournal(interactionsBrain, Number.isSafeInteger(after) && after >= 0 ? after : 0);
    response.json({ configured: true, brain: brainLabel(), journal: JOURNAL, ...journal, ...(({ learned, hygiene, lessons, head, error }) => ({ learned, hygiene, lessons, head, learned_error: error }))(await readLearned(interactionsBrain)) });
  });
  app.use('/assets/icons', express.static(resolve(directory, 'node_modules/lucide/dist/umd')));
  app.use('/assets/sans', express.static(resolve(directory, 'node_modules/@fontsource/ibm-plex-sans/files')));
  app.use('/assets/mono', express.static(resolve(directory, 'node_modules/@fontsource/ibm-plex-mono/files')));
  app.use(express.static(resolve(directory, 'public')));
  app.use((request, response) => response.status(404).json({ error: 'Route not found.', code: 'not_found' }));
  app.use((error, request, response, next) => response.status(500).json({ error: 'Reading the brain failed.', code: 'request_failed' }));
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

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const server = await listen(createApp({ interactionsBrain: defaultInteractionsBrain() }), Number(process.env.CONSOLE_PORT ?? 5173));
  console.log(`Brain console: http://127.0.0.1:${server.address().port}`);
  const shutdown = () => server.close();
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);
}
