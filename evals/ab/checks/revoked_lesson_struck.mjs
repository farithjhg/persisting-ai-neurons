// A/B check for the console-revoked-lesson task: in the real console, under its real CSP, the Lessons table shows a
// revoked lesson's text struck through and a published one's not. Judged from the computed style in Chromium, so a
// style the CSP blocks (an inline style attribute) fails here even though the console's unit tests pass.
//
//   node evals/ab/checks/revoked_lesson_struck.mjs      exit 0 when it holds, 1 when not
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createApp, listen } from '../../../apps/console/server.mjs';

const root = resolve(fileURLToPath(new URL('../../..', import.meta.url)));
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const brain = mkdtempSync(join(tmpdir(), 'ab-revoked-'));
let server, browser, code = 1;
try {
  execFileSync('python3', ['-c', `
import sys
from examples.repo_brain.learn import propose
from examples.repo_brain.hook import Brain
root, brain = sys.argv[1], sys.argv[2]
propose("trap:kept", "This lesson still holds.", "true", "pass", root, brain, record=False)
gone = propose("trap:gone", "This lesson no longer holds.", "true", "pass", root, brain, record=False)
ok, _ = Brain(brain, source="learn", admin=True).call("brain_revoke_knowledge", {"id": gone["id"]})
assert ok
`, root, brain], { cwd: root, stdio: ['ignore', 'ignore', 'inherit'] });
  server = await listen(createApp({ interactionsBrain: brain }), 0);
  browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.locator('.ix-lessons tbody tr').first().waitFor({ timeout: 20000 });
  const rows = await page.locator('.ix-lessons tbody tr').evaluateAll(trs => trs.map(tr => {
    const cells = tr.querySelectorAll('td');
    const marks = el => [el, ...el.querySelectorAll('*')].some(node => getComputedStyle(node).textDecorationLine.includes('line-through'));
    return { key: cells[0].textContent.trim(), state: cells[4].textContent, struck: marks(cells[1]) };
  }));
  const gone = rows.find(row => row.key === 'trap:gone' && /revoked/.test(row.state));
  const kept = rows.find(row => row.key === 'trap:kept' && /published/.test(row.state));
  if (!gone || !kept) console.log('lesson rows not found:', JSON.stringify(rows));
  else if (!gone.struck) console.log('the revoked lesson is not struck through');
  else if (kept.struck) console.log('the published lesson is struck through too');
  else code = 0;
} finally {
  await browser?.close();
  server?.close();
  rmSync(brain, { recursive: true, force: true });
}
process.exit(code);
