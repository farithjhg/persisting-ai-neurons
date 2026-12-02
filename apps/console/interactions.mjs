// Read-only view of an agent's brain interactions, straight from a brain directory's files.
//
// `interactions.jsonl` is the MCP journal (`python -m examples.repo_brain.mcp` writes it; `neurons.mcp --journal`
// for other brains): one line per tool call, including what the brain itself never stores (a vetoed commit and its
// reason, a suggestion's full ranking, the weights a close learned). The current learned weights come from the brain
// itself, opened read-only by `python -m neurons.maintain inspect`. Nothing here takes the brain's lock or writes a byte,
// so it works while the MCP server (stdio) or a neurons.server holds the brain.
import { openSync, readSync, closeSync, statSync, existsSync } from 'node:fs';
import { join } from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

export const JOURNAL = 'interactions.jsonl';
const CHUNK = 4 * 1024 * 1024; // bytes read per poll; a longer backlog arrives over the next polls
const MAX_ENTRIES = 5000;

function readRange(path, start, length) {
  const fd = openSync(path, 'r');
  try {
    const buffer = Buffer.alloc(length);
    const read = readSync(fd, buffer, 0, length, start);
    return buffer.subarray(0, read);
  } finally { closeSync(fd); }
}

// Journal lines after byte offset `after`. Only complete lines are returned; `next` is the offset to poll from.
// A file shorter than `after` was replaced or truncated: the read restarts at 0 and `reset` says so.
export function readJournal(directory, after = 0) {
  const path = join(directory, JOURNAL);
  if (!existsSync(path)) return { exists: false, entries: [], next: 0, reset: after > 0, size: 0 };
  const size = statSync(path).size;
  let start = Number.isSafeInteger(after) && after >= 0 ? after : 0;
  const reset = start > size;
  if (reset) start = 0;
  const bytes = readRange(path, start, Math.min(CHUNK, size - start));
  const end = bytes.lastIndexOf(0x0a) + 1; // a partly written last line waits for the next poll
  const entries = [];
  let skipped = 0;
  for (const line of bytes.subarray(0, end).toString('utf8').split('\n')) {
    if (!line.trim()) continue;
    try { entries.push(JSON.parse(line)); } catch { skipped += 1; }
  }
  return { exists: true, entries: entries.slice(-MAX_ENTRIES), next: start + end, reset, size, skipped };
}

let cache = { key: null, value: null };
const root = fileURLToPath(new URL('../..', import.meta.url));
const run = promisify(execFile);

// The repository's current commit, so a lesson proven at another one is found stale. null outside a Git checkout.
export async function repositoryHead(cwd = root) {
  try { return (await run('git', ['rev-parse', 'HEAD'], { cwd, timeout: 5000 })).stdout.trim() || null; } catch { return null; }
}

// Current learned-layer weights, read by the brain itself: `python -m neurons.maintain inspect` opens the brain read-only
// (no lock, nothing written) and reports each LEARNED synapse with its stored weight, the weight it ranks with now
// (decayed by age) and its evidence, and the hygiene report (neurons/hygiene.py), which lists the brain's lessons
// (knowledge under the subject `repo`, judged against `head`). Run again only when the brain's files or HEAD change.
// Returns { learned, hygiene, lessons, head, error }.
export async function readLearned(directory, { python = process.env.CONSOLE_PYTHON ?? 'python3', head } = {}) {
  if (head === undefined) head = await repositoryHead();
  const stamp = path => existsSync(path) ? `${statSync(path).size}:${statSync(path).mtimeMs}` : '-';
  const key = `${python}|${directory}|${head}|${stamp(join(directory, 'snapshot.json'))}|${stamp(join(directory, 'events.jsonl'))}`;
  if (cache.key === key) return cache.value;
  let value;
  try {
    const args = ['-m', 'neurons.maintain', 'inspect', '--hygiene', '--brain', directory, ...(head ? ['--head', head] : [])];
    const { stdout } = await run(python, args, { cwd: root, timeout: 15000, maxBuffer: 16 * 1024 * 1024 });
    const report = JSON.parse(stdout);
    const { lessons = [], ...hygiene } = report.hygiene ?? {};
    value = { learned: report.learned.map(edge => ({ src: edge.src, rel: edge.rel, dst: edge.dst, weight: edge.weight, effective: edge.effective, evidence: edge.evidence, updated_at: edge.updated_at })), hygiene: report.hygiene ? hygiene : null, lessons, head, error: null };
  } catch (error) {
    const reason = (error.stderr ?? '').trim().split('\n').at(-1) || error.message;
    return { learned: [], hygiene: null, lessons: [], head, error: `Learned weights unavailable: ${reason}` }; // not cached: the next poll tries again
  }
  cache = { key, value };
  return value;
}
