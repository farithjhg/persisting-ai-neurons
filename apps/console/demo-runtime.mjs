import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

const repository = fileURLToPath(new URL('../..', import.meta.url));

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
  await new Promise(resolveExit => {
    const timer = setTimeout(() => { child.kill('SIGKILL'); resolveExit(); }, timeout);
    child.once('exit', () => { clearTimeout(timer); resolveExit(); });
    child.kill();
  });
}

async function startProcess() {
  const directory = mkdtempSync(join(tmpdir(), 'neurons-live-demo-'));
  const token = randomBytes(32).toString('hex');
  const adminToken = randomBytes(32).toString('hex');
  const child = spawn(pythonPath(), ['-u', '-m', 'neurons.server', '--brain', directory, '--name', 'interactive-demo', '--port', '0'], {
    cwd: repository,
    env: childEnvironment(token, adminToken),
    stdio: ['ignore', 'pipe', 'ignore'],
  });
  try {
    const baseUrl = await new Promise((resolveReady, reject) => {
      const timer = setTimeout(() => reject(new Error('Interactive Brain startup timed out.')), 15000);
      const lines = createInterface({ input: child.stdout });
      lines.once('line', line => {
        clearTimeout(timer);
        lines.close();
        try { resolveReady(JSON.parse(line).listening); } catch { reject(new Error('Interactive Brain returned an invalid startup response.')); }
      });
      child.once('error', error => { clearTimeout(timer); reject(error); });
      child.once('exit', () => { clearTimeout(timer); reject(new Error('Interactive Brain exited during startup.')); });
    });
    return {
      directory,
      child,
      connection: { id: 'live-demo', label: 'Interactive demo', brain: 'interactive-demo', base_url: baseUrl, token, adminToken },
    };
  } catch (error) {
    await waitForExit(child);
    await rm(directory, { recursive: true, force: true, maxRetries: 5 });
    throw error;
  }
}

export async function createDemoRuntime() {
  let current = await startProcess();
  let restarting = false;
  return {
    get connection() { return current.connection; },
    async reset() {
      if (restarting) throw new Error('A demo reset is already running.');
      restarting = true;
      const previous = current;
      try {
        current = await startProcess();
        await waitForExit(previous.child);
        await rm(previous.directory, { recursive: true, force: true, maxRetries: 5 });
        return current.connection;
      } finally { restarting = false; }
    },
    async close() {
      const instance = current;
      await waitForExit(instance.child);
      await rm(instance.directory, { recursive: true, force: true, maxRetries: 5 });
    },
  };
}