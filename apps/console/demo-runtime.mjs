import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

const repository = fileURLToPath(new URL('../..', import.meta.url));

export function waitForBrainReady(child, { timeout = 15000, label = 'Brain' } = {}) {
  const started = performance.now();
  const details = { pid: child.pid ?? null, timeout_ms: timeout, stdout_bytes: 0, stderr_bytes: 0, stderr_kind: null };
  let stderrTail = '';
  const onStderr = chunk => {
    details.stderr_bytes += Buffer.byteLength(chunk);
    stderrTail = (stderrTail + chunk.toString()).slice(-2048);
    const kind = stderrTail.match(/\b(ModuleNotFoundError|ImportError|PermissionError|FileNotFoundError|OSError|RuntimeError|SyntaxError|ValueError|MemoryError|TimeoutError):/);
    if (kind) details.stderr_kind = kind[1];
  };
  child.stderr?.on('data', onStderr);
  child.once('close', () => { child.stderr?.off('data', onStderr); stderrTail = ''; });
  return new Promise((resolveReady, reject) => {
    let settled = false;
    const countStdout = chunk => { details.stdout_bytes += Buffer.byteLength(chunk); };
    child.stdout.on('data', countStdout);
    const lines = createInterface({ input: child.stdout });
    const finish = (reason, message, url) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      lines.close();
      child.stdout.off('data', countStdout);
      child.off('error', onError);
      child.off('exit', onExit);
      if (!reason) return resolveReady(url);
      const startup = { ...details, reason, elapsed_ms: Math.round(performance.now() - started), exit_code: child.exitCode, signal: child.signalCode };
      const error = new Error(`${label} ${message} ${JSON.stringify(startup)}`);
      error.startup = startup;
      reject(error);
    };
    const onError = () => finish('spawn', 'could not start.');
    const onExit = () => finish('exit', 'exited during startup.');
    const timer = setTimeout(() => finish('timeout', 'startup timed out.'), timeout);
    lines.once('line', line => {
      try {
        const url = new URL(JSON.parse(line).listening);
        if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port || url.username || url.password || url.pathname !== '/' || url.search || url.hash) throw new Error();
        finish(null, null, url.origin);
      } catch { finish('invalid', 'returned an invalid startup response.'); }
    });
    child.once('error', onError);
    child.once('exit', onExit);
    if (child.exitCode !== null || child.signalCode !== null) onExit();
  });
}

function pythonPath() {
  const local = resolve(repository, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  return process.env.PYTHON ?? (existsSync(local) ? local : process.platform === 'win32' ? 'python' : 'python3');
}

function childEnvironment(token, adminToken) {
  const names = ['PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'VIRTUAL_ENV'];
  const environment = Object.fromEntries(names.filter(name => process.env[name]).map(name => [name, process.env[name]]));
  return { ...environment, PYTHONPATH: repository, NEURONS_BRAIN_TOKEN: token, NEURONS_ADMIN_TOKEN: adminToken };
}

async function waitForExit(child, timeout = 5000) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  await new Promise((resolveExit, reject) => {
    let forced = false;
    const timer = setTimeout(() => { forced = true; child.kill('SIGKILL'); }, timeout);
    const deadline = setTimeout(() => { clearTimeout(timer); reject(new Error('Brain exit could not be confirmed; directory retained.')); }, timeout * 2);
    child.once('exit', code => {
      clearTimeout(timer); clearTimeout(deadline);
      if (forced || code !== 0) reject(new Error('Brain did not shut down cleanly; directory retained.'));
      else resolveExit();
    });
    child.stdin.write('stop\n');
  });
}

const DEMO_BRAINS = [
  { id: 'support-demo', name: 'interactive-demo', label: 'E-commerce & Support Brain', use_case: 'support' },
  { id: 'waiter-demo', name: 'waiter-demo', label: 'Virtual Waiter Brain', use_case: 'waiter' },
];

async function startProcess(spec, previous, owned, options) {
  const directory = previous?.directory ?? mkdtempSync(join(tmpdir(), `neurons-${spec.id}-`));
  const token = previous?.connection.token ?? randomBytes(32).toString('hex');
  const adminToken = previous?.connection.adminToken ?? randomBytes(32).toString('hex');
  const bootstrap = 'import sys, threading, signal\nfrom neurons.server import main\ndef stop():\n    sys.stdin.readline()\n    signal.raise_signal(signal.SIGTERM)\nthreading.Thread(target=stop, daemon=True).start()\nmain()';
  const child = options.spawnProcess(pythonPath(), ['-u', '-c', bootstrap, '--brain', directory, '--name', spec.name, '--port', '0'], {
    cwd: repository,
    env: childEnvironment(token, adminToken),
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const instance = { directory, child, spec, connection: { id: spec.id, label: spec.label, use_case: spec.use_case, brain: spec.name, base_url: null, token, adminToken } };
  owned.add(instance);
  child.stdin.on('error', () => {});
  try {
    const baseUrl = await waitForBrainReady(child, { timeout: options.startupTimeout, label: 'Interactive Brain' });
    instance.connection.base_url = baseUrl;
    return instance;
  } catch (error) {
    try { await waitForExit(child, options.exitTimeout); } catch {}
    throw error;
  }
}

export async function createDemoRuntime(configuration = {}) {
  const options = { spawnProcess: spawn, startupTimeout: 15000, exitTimeout: 5000, ...configuration };
  const instances = new Map();
  const owned = new Set();
  const stopped = instance => instance.child.exitCode !== null || instance.child.signalCode !== null;
  const stopOwned = async directory => {
    for (const instance of owned) if (!directory || instance.directory === directory) await waitForExit(instance.child, options.exitTimeout);
  };
  const removeStopped = async directory => {
    const matching = [...owned].filter(instance => instance.directory === directory);
    if (matching.some(instance => !stopped(instance))) throw new Error('A Brain writer may still be running; directory retained.');
    await rm(directory, { recursive: true, force: true, maxRetries: 5 });
    for (const instance of matching) owned.delete(instance);
  };
  const closeOwned = async () => {
    const errors = [];
    for (const instance of owned) {
      try { await waitForExit(instance.child, options.exitTimeout); } catch (error) { errors.push(error); }
    }
    for (const directory of new Set([...owned].map(instance => instance.directory))) {
      try { await removeStopped(directory); } catch (error) { errors.push(error); }
    }
    if (errors.length) throw new AggregateError(errors, 'Some demo resources require cleanup.');
  };
  try {
    for (const spec of DEMO_BRAINS) instances.set(spec.id, await startProcess(spec, null, owned, options));
  } catch (error) {
    try { await closeOwned(); } catch (cleanup) { error.cleanup = cleanup; error.cleanupRuntime = closeOwned; }
    throw error;
  }
  const restarting = new Set();
  const resolveId = id => (!id || id === 'live-demo') ? 'support-demo' : id;
  return {
    get connection() { return instances.get('support-demo').connection; },
    get connections() { return [...instances.values()].map(item => item.connection); },
    connectionFor(id = 'support-demo') {
      const target = instances.get(resolveId(id));
      if (!target) throw new Error(`Unknown demo Brain: ${id}`);
      if (target.child.exitCode !== null || target.child.signalCode !== null) throw new Error('Brain is stopped; retry restart or reset.');
      return target.connection;
    },
    async restart(id = 'support-demo') {
      const key = resolveId(id);
      const previous = instances.get(key);
      if (!previous) throw new Error(`Unknown demo Brain: ${id}`);
      if (restarting.has(key)) throw new Error('A demo lifecycle operation is already running.');
      restarting.add(key);
      try {
        await stopOwned(previous.directory);
        const next = await startProcess(previous.spec, previous, owned, options);
        instances.set(key, next);
        return next.connection;
      } finally { restarting.delete(key); }
    },
    async reset(id = 'support-demo') {
      const key = resolveId(id);
      const previous = instances.get(key);
      if (!previous) throw new Error(`Unknown demo Brain: ${id}`);
      if (restarting.has(key)) throw new Error('A demo reset is already running.');
      restarting.add(key);
      try {
        await stopOwned(previous.directory);
        const next = await startProcess(previous.spec, null, owned, options);
        instances.set(key, next);
        try { await removeStopped(previous.directory); }
        catch { next.connection.cleanup_pending = true; }
        return next.connection;
      } finally { restarting.delete(key); }
    },
    async close() { await closeOwned(); },
  };
}