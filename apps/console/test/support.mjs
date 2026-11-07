import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { BrainClient } from '../../../clients/typescript/src/index.ts';
import { createApp, listen } from '../server.mjs';
import { createDemoRuntime, waitForBrainReady } from '../demo-runtime.mjs';

export const fakeDemoModel = {
  model: 'test-model',
  async interpret({ question, topicIds, contextIds }) {
    const text = question.toLowerCase();
    const relevant = /sync|cache|offline|slow|steak|ribeye|drink|pair|wine|coffee/.test(text);
    const hasContext = /offline|no network|dairy|lactose|milk allergy/.test(text);
    return { relevant, topic_id: relevant ? topicIds[0] : 'none', context_ids: hasContext ? contextIds : [], usage: { input_tokens: 12, output_tokens: 4 } };
  },
  async answer({ winner }) { return { text: `Brain selected ${winner.props.name}: ${winner.props.instructions}`, usage: { input_tokens: 16, output_tokens: 8 } }; },
};

export async function fixture({ demoModel = null, realDemoRuntime = false, clientDemo = false } = {}) {
  const repo = fileURLToPath(new URL('../../../', import.meta.url));
  const local = resolve(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const python = process.env.PYTHON ?? (existsSync(local) ? local : 'python3');
  const directory = mkdtempSync(join(tmpdir(), 'neurons-console-'));
  const waiterDirectory = mkdtempSync(join(tmpdir(), 'neurons-waiter-'));
  const token = randomUUID();
  const adminToken = randomUUID();
  const connectorToken = randomUUID();
  const verifierToken = randomUUID();
  const child = spawn(python, ['-u', '-m', 'neurons.server', '--brain', directory, '--name', 'test', '--port', '0'], { cwd: repo, env: { ...process.env, NEURONS_BRAIN_TOKEN: token, NEURONS_ADMIN_TOKEN: adminToken, NEURONS_CONNECTOR_TOKEN: connectorToken, NEURONS_VERIFIER_TOKEN: verifierToken }, stdio: ['ignore', 'pipe', 'pipe'] });
  const waiterChild = demoModel && !realDemoRuntime ? spawn(python, ['-u', '-m', 'neurons.server', '--brain', waiterDirectory, '--name', 'waiter-demo', '--port', '0'], { cwd: repo, env: { ...process.env, NEURONS_BRAIN_TOKEN: token, NEURONS_ADMIN_TOKEN: adminToken }, stdio: ['ignore', 'pipe', 'pipe'] }) : null;
  let server;
  let demoRuntime;
  try {
    const readiness = await Promise.allSettled([waitForBrainReady(child, { label: 'Test Brain' }),
      ...(waiterChild ? [waitForBrainReady(waiterChild, { label: 'Waiter test Brain' })] : [])]);
    const failure = readiness.find(result => result.status === 'rejected');
    if (failure) throw failure.reason;
    const listening = readiness[0].value;
    const waiterListening = waiterChild ? readiness[1].value : listening;
    const connection = { id: 'test', label: 'Test Brain', brain: 'test', base_url: listening, token, adminToken, connectorToken, verifierToken };
    const supportDemo = { ...connection, id: 'support-demo', label: 'E-commerce & Support Brain', use_case: 'support' };
    const waiterDemo = { id: 'waiter-demo', label: 'Virtual Waiter Brain', use_case: 'waiter', brain: 'waiter-demo', base_url: waiterListening, token, adminToken };
    demoRuntime = realDemoRuntime ? await createDemoRuntime() : demoModel ? {
      connection: supportDemo,
      connections: [supportDemo, waiterDemo],
      connectionFor(id = 'support-demo') { return id === 'waiter-demo' ? waiterDemo : supportDemo; },
      async reset(id = 'support-demo') { return this.connectionFor(id); },
    } : null;
    server = await listen(createApp([connection, { ...connection, id: 'other', label: 'Other connection' }], { demoRuntime, demoModel, clientDemo }), 0);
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
        if (realDemoRuntime) await demoRuntime.close();
        for (const proc of [child, waiterChild].filter(Boolean)) {
          if (proc.exitCode === null) { const exited = new Promise(resolveExit => proc.once('exit', resolveExit)); proc.kill(); await exited; }
        }
        await rm(directory, { recursive: true, force: true, maxRetries: 5 });
        await rm(waiterDirectory, { recursive: true, force: true, maxRetries: 5 });
      },
    };
  } catch (error) {
    server?.close();
    if (realDemoRuntime) await demoRuntime?.close();
    for (const proc of [child, waiterChild].filter(Boolean)) {
      if (proc.exitCode === null) { const exited = new Promise(resolveExit => proc.once('exit', resolveExit)); proc.kill(); await exited; }
    }
    await rm(directory, { recursive: true, force: true, maxRetries: 5 });
    await rm(waiterDirectory, { recursive: true, force: true, maxRetries: 5 });
    throw error;
  }
}