import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createInterface } from 'node:readline';
import { randomUUID } from 'node:crypto';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { createApp, listen } from '../server.mjs';

export const fakeDemoModel = {
  model: 'test-model',
  async interpret({ question, topicIds, contextIds }) {
    const text = question.toLowerCase();
    const relevant = /sync|cache|offline|slow/.test(text);
    return { relevant, topic_id: relevant ? topicIds[0] : 'none', context_ids: /offline|no network/.test(text) ? contextIds : [], usage: { input_tokens: 12, output_tokens: 4 } };
  },
  async answer({ winner }) { return { text: `Brain selected ${winner.props.name}: ${winner.props.instructions}`, usage: { input_tokens: 16, output_tokens: 8 } }; },
};

export async function fixture({ demoModel = null } = {}) {
  const repo = fileURLToPath(new URL('../../../', import.meta.url));
  const local = resolve(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const python = process.env.PYTHON ?? (existsSync(local) ? local : 'python3');
  const directory = mkdtempSync(join(tmpdir(), 'neurons-console-'));
  const token = randomUUID();
  const adminToken = randomUUID();
  const child = spawn(python, ['-u', '-m', 'neurons.server', '--brain', directory, '--name', 'test', '--port', '0'], { cwd: repo, env: { ...process.env, NEURONS_BRAIN_TOKEN: token, NEURONS_ADMIN_TOKEN: adminToken }, stdio: ['ignore', 'pipe', 'pipe'] });
  let logs = '';
  child.stderr.on('data', chunk => { logs = (logs + chunk.toString()).slice(-2000); });
  let server;
  try {
    const listening = await new Promise((resolveReady, reject) => {
      const timer = setTimeout(() => reject(new Error('Brain startup timed out.')), 15000);
      const lines = createInterface({ input: child.stdout });
      lines.once('line', line => { clearTimeout(timer); lines.close(); try { resolveReady(JSON.parse(line).listening); } catch (error) { reject(error); } });
      child.once('error', error => { clearTimeout(timer); reject(error); });
      child.once('exit', code => { clearTimeout(timer); reject(new Error(`Brain exited: ${code} ${logs}`)); });
    });
    const connection = { id: 'test', label: 'Test Brain', brain: 'test', base_url: listening, token, adminToken };
    const demoRuntime = demoModel ? { connection: { ...connection, id: 'live-demo', label: 'Interactive demo' }, async reset() { return this.connection; } } : null;
    server = await listen(createApp([connection, { ...connection, id: 'other', label: 'Other connection' }], { demoRuntime, demoModel }), 0);
    const url = `http://127.0.0.1:${server.address().port}`;
    const bootstrap = await (await fetch(`${url}/api/bootstrap`)).json();
    return {
      url, token, adminToken, bootstrap,
      client: new BrainClient({ baseUrl: listening, brain: 'test', token, adminToken, retries: 0 }),
      async request(path, body, method = body === undefined ? 'GET' : 'POST') {
        const response = await fetch(`${url}${path}`, { method, headers: { 'Content-Type': 'application/json', 'X-Console-Session': bootstrap.session }, body: body === undefined ? undefined : JSON.stringify(body) });
        return { status: response.status, body: await response.json() };
      },
      async close() {
        server.closeAllConnections();
        await new Promise(resolveClosed => server.close(resolveClosed));
        if (child.exitCode === null) { const exited = new Promise(resolveExit => child.once('exit', resolveExit)); child.kill(); await exited; }
        await rm(directory, { recursive: true, force: true, maxRetries: 5 });
      },
    };
  } catch (error) {
    server?.close();
    if (child.exitCode === null) { const exited = new Promise(resolveExit => child.once('exit', resolveExit)); child.kill(); await exited; }
    await rm(directory, { recursive: true, force: true, maxRetries: 5 });
    throw error;
  }
}