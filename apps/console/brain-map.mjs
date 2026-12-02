// The Brain map's data: every neuron, synapse, episode and lesson of a local brain, read by the brain itself.
// `python -m neurons.maintain map` opens the brain read-only (no lock, nothing written). Run again only when the
// brain's files change. Returns { map, error }.
import { statSync, existsSync } from 'node:fs';
import { join } from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const run = promisify(execFile);
const root = fileURLToPath(new URL('../..', import.meta.url));
let cache = { key: null, value: null };

export async function readBrainMap(directory, { python = process.env.CONSOLE_PYTHON ?? 'python3' } = {}) {
  const stamp = path => existsSync(path) ? `${statSync(path).size}:${statSync(path).mtimeMs}` : '-';
  const key = `${python}|${directory}|${stamp(join(directory, 'snapshot.json'))}|${stamp(join(directory, 'events.jsonl'))}`;
  if (cache.key === key) return cache.value;
  let value;
  try {
    const { stdout } = await run(python, ['-m', 'neurons.maintain', 'map', '--brain', directory], { cwd: root, timeout: 15000, maxBuffer: 32 * 1024 * 1024 });
    value = { map: JSON.parse(stdout), error: null };
  } catch (error) {
    const reason = (error.stderr ?? '').trim().split('\n').at(-1) || error.message;
    return { map: null, error: `Brain map unavailable: ${reason}` }; // not cached: the next poll tries again
  }
  cache = { key, value };
  return value;
}
