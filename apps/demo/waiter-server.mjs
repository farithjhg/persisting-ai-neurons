/**
 * waiter-server.mjs — spawn a Brunchit-seeded examples.waiter_brain.server for the demo.
 *
 * The consult edge (POST /consult, GET /consult/metrics) is the Brain-as-a-service
 * surface this demo rides. We launch `python -m examples.waiter_brain.server` with:
 *   --consult-token <generated>   enables the consult edge with its own scoped token
 *   --nlu rules                   the floor waiter stays offline (no LLM per turn);
 *                                 the consult session only pays the model on a MISS
 *   --port 0                      OS-assigned port, read back from the startup line
 *   --brain <tmpdir>              ephemeral event log, cleaned up on close
 *   --menu <brunchit json>        Brunchit Chueca menu seeded into the consult graph
 *
 * The real-vs-fake resolver fallback lives server-side in examples.waiter_brain.server's
 * make_consult_resolver: it prefers the real Anthropic model and, on any failure
 * (missing key, quota, network), logs `[consult] live model unavailable, using
 * counting fallback: <reason>` and resolves the MISS deterministically so the
 * HIT/MISS/metrics story still renders. We pipe the child's stdout/stderr through so
 * that log is visible in the demo console.
 *
 * We reuse demo-runtime's parent-root .venv python + PYTHONPATH resolution but NOT
 * its waitForBrainReady (which demands a strict JSON `{listening}` line): the waiter
 * server prints a human "listening on http://127.0.0.1:<port>" line, so we parse that.
 */

import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

const repository = fileURLToPath(new URL('../..', import.meta.url));

/** Default Brunchit menu seed path (repo-root docs/). */
const BRUNCHIT_MENU = resolve(repository, 'docs', 'brunchit-waiter-menu.json');

/**
 * Resolve the project's venv python. QUIRK: in a git worktree the venv lives at the
 * PARENT repo root (one level above the worktree), not inside it. We try, in order:
 * $PYTHON, the worktree-root .venv, the parent-root .venv, then the system python.
 */
function pythonPath() {
  if (process.env.PYTHON) return process.env.PYTHON;
  const rel = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python';
  // Walk up from the worktree root: the venv may sit here or at an ancestor repo root
  // (a git worktree keeps its venv at the main repo root, e.g. ../../.venv).
  let dir = repository;
  for (let i = 0; i < 4; i++) {
    const candidate = resolve(dir, rel);
    if (existsSync(candidate)) return candidate;
    const parent = resolve(dir, '..');
    if (parent === dir) break;
    dir = parent;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function childEnvironment() {
  // Forward the host env (ANTHROPIC_API_KEY / ANTHROPIC_WORKSPACE_ID let the consult
  // resolver reach the real model; absence just triggers the logged counting fallback)
  // plus PYTHONPATH so `python -m examples.waiter_brain.server` imports from the repo root.
  return { ...process.env, PYTHONPATH: repository };
}

/**
 * Wait for the waiter server's startup line and resolve its base URL.
 * The line looks like: `Virtual waiter listening on http://127.0.0.1:<port> (...)`.
 * @param {import('node:child_process').ChildProcess} child
 * @param {{ timeout?: number }} [opts]
 * @returns {Promise<string>} base url, e.g. 'http://127.0.0.1:53124'
 */
function waitForWaiterReady(child, { timeout = 20000 } = {}) {
  return new Promise((resolveReady, reject) => {
    let settled = false;
    const lines = createInterface({ input: child.stdout });
    const finish = (err, url) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      lines.off('line', onLine);
      child.off('error', onError);
      child.off('exit', onExit);
      if (err) reject(err); else resolveReady(url);
    };
    const onLine = line => {
      // Echo the server's own stdout so its logs stay visible in the demo console.
      process.stdout.write('[waiter] ' + line + '\n');
      const m = line.match(/listening on (http:\/\/127\.0\.0\.1:\d+)/);
      if (m) finish(null, m[1]);
    };
    const onError = () => finish(new Error('Waiter server could not start.'));
    const onExit = code => finish(new Error(`Waiter server exited during startup (code ${code}).`));
    const timer = setTimeout(() => finish(new Error('Waiter server startup timed out.')), timeout);
    lines.on('line', onLine);
    child.once('error', onError);
    child.once('exit', onExit);
  });
}

/**
 * Start a Brunchit-seeded waiter server with the consult edge enabled.
 * @param {{ consultModel?: string, startupTimeout?: number }} [options]
 * @returns {Promise<{ baseUrl: string, consultToken: string, close: () => Promise<void> }>}
 */
export async function startWaiterServer(options = {}) {
  const { consultModel, startupTimeout = 20000 } = options;
  const directory = mkdtempSync(join(tmpdir(), 'waiter-demo-'));
  const consultToken = randomBytes(32).toString('hex');

  const args = [
    '-u', '-m', 'examples.waiter_brain.server',
    '--brain', directory,
    '--port', '0',
    '--nlu', 'rules',
    '--consult-token', consultToken,
    '--menu', BRUNCHIT_MENU,
  ];
  if (consultModel) args.push('--consult-model', consultModel);

  const child = spawn(pythonPath(), args, {
    cwd: repository,
    env: childEnvironment(),
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  child.stdin.on('error', () => {});
  // Surface the server's stderr (where [consult] fallback logs land) in the demo console.
  child.stderr.on('data', chunk => process.stderr.write('[waiter] ' + chunk.toString()));

  const cleanup = async () => {
    try { child.kill('SIGTERM'); } catch { /* already gone */ }
    // Give it a moment to exit, then remove the ephemeral brain directory.
    await new Promise(r => {
      if (child.exitCode !== null || child.signalCode !== null) return r();
      const t = setTimeout(() => { try { child.kill('SIGKILL'); } catch {} r(); }, 3000);
      child.once('exit', () => { clearTimeout(t); r(); });
    });
    await rm(directory, { recursive: true, force: true, maxRetries: 5 }).catch(() => {});
  };

  try {
    const baseUrl = await waitForWaiterReady(child, { timeout: startupTimeout });
    return { baseUrl, consultToken, close: cleanup };
  } catch (err) {
    await cleanup();
    throw err;
  }
}
