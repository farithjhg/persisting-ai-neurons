/**
 * test-anthropic.mjs
 *
 * Validates your Anthropic credentials before running the full BaaS demo.
 * Run from apps/demo/:
 *
 *   node test-anthropic.mjs
 *
 * What it checks:
 *   1. ANTHROPIC_API_KEY is present
 *   2. ANTHROPIC_WORKSPACE_ID is present (needed for user-scoped keys)
 *   3. A real API call to claude-haiku-5-5 succeeds
 *
 * If any step fails it prints a clear error and exits with code 1.
 */

import { config as dotenv } from 'dotenv';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import Anthropic from '@anthropic-ai/sdk';

const __dirname = fileURLToPath(new URL('.', import.meta.url));

// Load .env from repo root (same path the server uses)
dotenv({
  path: resolve(__dirname, '../../../../.env'),
});

const RESET  = '\x1b[0m';
const GREEN  = '\x1b[32m';
const RED    = '\x1b[31m';
const YELLOW = '\x1b[33m';
const BOLD   = '\x1b[1m';

function ok(msg)   { console.log(`${GREEN}✓${RESET} ${msg}`); }
function fail(msg) { console.error(`${RED}✗${RESET} ${msg}`); process.exit(1); }
function warn(msg) { console.log(`${YELLOW}⚠${RESET}  ${msg}`); }
function info(msg) { console.log(`  ${msg}`); }

console.log(`\n${BOLD}BaaS Demo — Anthropic credential check${RESET}\n`);

// ── 1. Check ANTHROPIC_API_KEY ─────────────────────────────────────────────

const apiKey = process.env.ANTHROPIC_API_KEY;
if (!apiKey) {
  fail('ANTHROPIC_API_KEY is not set. Add it to .env at the repo root.');
}
ok(`ANTHROPIC_API_KEY found (${apiKey.slice(0, 18)}…)`);

// Detect key type
const isUserKey = apiKey.startsWith('sk-ant-usr');
if (isUserKey) {
  info(`Key type: user-scoped (sk-ant-usr…) — requires ANTHROPIC_WORKSPACE_ID`);
} else {
  info(`Key type: workspace-scoped — no workspace ID header needed`);
}

// ── 2. Check ANTHROPIC_WORKSPACE_ID ────────────────────────────────────────

const workspaceId = process.env.ANTHROPIC_WORKSPACE_ID;
if (isUserKey && !workspaceId) {
  fail(
    'ANTHROPIC_WORKSPACE_ID is missing.\n' +
    '  Your key is user-scoped and requires a workspace ID.\n' +
    '  Find it at: https://console.anthropic.com/ → Settings → Workspaces\n' +
    '  It looks like: wrkspc_01...\n' +
    '  Add to .env:  ANTHROPIC_WORKSPACE_ID=wrkspc_01...'
  );
}
if (workspaceId) {
  ok(`ANTHROPIC_WORKSPACE_ID found (${workspaceId})`);
} else {
  info('ANTHROPIC_WORKSPACE_ID not set (not needed for workspace-scoped keys)');
}

// ── 3. Make a real API call ─────────────────────────────────────────────────

console.log(`\nSending test message to claude-haiku-5-5…`);

const client = new Anthropic({
  apiKey,
  maxRetries: 0,
  ...(workspaceId ? { defaultHeaders: { 'anthropic-workspace-id': workspaceId } } : {}),
});

try {
  const response = await client.messages.create({
    model: 'claude-haiku-5-5',
    max_tokens: 64,
    messages: [{ role: 'user', content: 'Reply with exactly: OK' }],
  });

  const text = response.content?.find(b => b.type === 'text')?.text ?? '';
  ok(`API call succeeded`);
  info(`Model reply: "${text.trim()}"`);
  info(`Input tokens: ${response.usage?.input_tokens ?? '?'}  Output tokens: ${response.usage?.output_tokens ?? '?'}`);

  console.log(`\n${GREEN}${BOLD}All checks passed.${RESET} Your credentials are ready for the BaaS demo.\n`);
  console.log(`Next steps:`);
  console.log(`  1. npm start                          # start the demo server`);
  console.log(`  2. curl -X POST http://127.0.0.1:5174/api/brain/seed -H 'Content-Type: application/json' -d '{}'`);
  console.log(`  3. curl -X POST http://127.0.0.1:5174/api/chat -H 'Content-Type: application/json' -d '{"message":"Can I get a refund?"}'`);
  console.log('');

} catch (err) {
  const body = err.message ?? String(err);

  // Parse out a helpful hint from known error shapes
  if (body.includes('not_found_error') && body.includes('Workspace')) {
    fail(
      `Workspace not found.\n` +
      `  The ANTHROPIC_WORKSPACE_ID "${workspaceId}" does not exist for this API key.\n\n` +
      `  Options:\n` +
      `  A) Fix the workspace ID: go to https://console.anthropic.com/ → Settings → Workspaces\n` +
      `     and copy the correct ID into .env as ANTHROPIC_WORKSPACE_ID=wrkspc_01...\n\n` +
      `  B) Use a workspace-scoped key instead:\n` +
      `     Go to https://console.anthropic.com/ → API Keys → Create Key (scoped to a workspace)\n` +
      `     Replace ANTHROPIC_API_KEY in .env with the new sk-ant-api03-... key\n` +
      `     Remove or leave blank ANTHROPIC_WORKSPACE_ID (not needed for scoped keys)\n\n` +
      `  Raw error: ${body.slice(0, 200)}`
    );
  }

  if (body.includes('authentication_error') || body.includes('invalid_api_key')) {
    fail(
      `Authentication failed — the API key is invalid or revoked.\n` +
      `  Check ANTHROPIC_API_KEY in .env.\n` +
      `  Raw error: ${body.slice(0, 200)}`
    );
  }

  if (body.includes('permission_error') || body.includes('not_found_error')) {
    fail(
      `Permission denied or model not found.\n` +
      `  Your workspace may not have access to claude-haiku-5-5.\n` +
      `  Raw error: ${body.slice(0, 200)}`
    );
  }

  fail(`Unexpected Anthropic error:\n  ${body}`);
}
