import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fixture } from './support.mjs';
import { chapters, scenes, sceneSeconds } from '../public/walkthrough.js';

const lab = await fixture({ realDemoRuntime: true, clientDemo: true });
const screenshots = fileURLToPath(new URL('../test-results/', import.meta.url));
mkdirSync(screenshots, { recursive: true });
let browser;
let page;
try {
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.clock.install();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'warning' || message.text().includes('Content Security Policy')) errors.push(message.text()); });
  await page.goto(lab.url);
  await page.getByRole('heading', { name: 'E-commerce Returns', exact: true }).waitFor();
  await page.waitForFunction(() => document.querySelector('#reuse-message')?.disabled === false);
  assert.equal(await page.getByRole('button', { name: 'Open ranking demo' }).count(), 0, 'Client demo hides the ranking demo');
  const flow = page.getByRole('region', { name: 'Demo flow' });
  const step = () => flow.locator('[aria-current="step"]').innerText();
  const waitStep = label => page.waitForFunction(text => document.querySelector('.reuse-flow [aria-current="step"]')?.textContent === text, label);
  assert.equal(await step(), 'Ask a question');
  const settle = () => page.waitForFunction(() => document.querySelector('#reuse-message')?.disabled === false);
  const chip = async question => {
    const response = page.waitForResponse(item => new URL(item.url()).pathname === '/api/reuse/chat');
    await page.locator('.reuse-chat > .reuse-suggestions').getByRole('button', { name: question, exact: true }).click();
    await response; await settle();
  };
  await chip('Can I return my order?');
  assert.match(await page.locator('.reuse-turn').last().innerText(), /Nothing approved yet for this question/);
  assert.equal(await page.locator('.reuse-turn').last().getByText('Not answerable yet', { exact: true }).count(), 1);
  assert.equal(await step(), 'Acquire evidence');
  await page.locator('#reuse-message').fill('Can I return my order and what is the fee?');
  await page.getByRole('button', { name: 'Send question', exact: true }).click();
  await page.locator('.reuse-turn[data-guidance="unsupported_question"]').waitFor();
  await settle();
  assert.equal(await page.locator('.reuse-turn').last().getByRole('button', { name: 'What is the return window?', exact: true }).count(), 1);
  await page.getByRole('button', { name: 'Acquire evidence', exact: true }).click();
  await waitStep('Approve evidence'); await settle();
  await chip('Can I return my order?');
  assert.match(await page.locator('.reuse-turn').last().innerText(), /acquired but is not approved/);
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Approve evidence', exact: true }).click();
  await waitStep('Ask again: reuse'); await settle();
  await chip('Can I return my order?');
  assert.equal(await page.locator('.reuse-turn').last().getByText('Derived from approved knowledge, then stored', { exact: true }).count(), 1);
  await chip('Can I return my order?');
  assert.equal(await page.locator('.reuse-turn').last().getByText('Answered from approved knowledge', { exact: true }).count(), 1);
  assert.equal(await step(), 'Change a source');
  assert.equal(await page.locator('.reuse-dialog').evaluate(node => !node.querySelector('i[data-lucide]')), true, 'Every DEMO icon renders');
  await page.screenshot({ path: `${screenshots}/neurons-client-demo.png` });
  await page.getByRole('button', { name: 'Close demo', exact: true }).click();
  assert.equal(await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'Chat', exact: true }).count(), 0, 'Client demo hides the legacy chat');
  await page.getByRole('button', { name: 'Knowledge', exact: true }).click();
  await page.getByRole('button', { name: 'Facts', exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: 'Import', exact: true }).count(), 0, 'Client demo hides the legacy sample import');

  const requests = [];
  page.on('request', request => { if (new URL(request.url()).pathname.startsWith('/api/')) requests.push(request.url()); });
  await page.getByRole('button', { name: 'DEMO', exact: true }).click();
  await settle();
  await page.getByRole('button', { name: 'Open guided walkthrough', exact: true }).click();
  const before = requests.length;
  const title = () => page.locator('#walkthrough-scene-title').innerText();
  await page.getByRole('heading', { name: 'How knowledge reuse works', exact: true }).waitFor();
  assert.equal(await title(), scenes[0].title);
  assert.equal(await page.getByRole('button', { name: 'Previous scene', exact: true }).isDisabled(), true);
  for (let index = 1; index < scenes.length; index += 1) {
    await page.getByRole('button', { name: 'Next scene', exact: true }).click();
    assert.equal(await title(), scenes[index].title);
    assert.equal(await page.getByLabel('Scene position').innerText(), `${index + 1} / ${scenes.length}`);
  }
  assert.equal(await page.getByRole('button', { name: 'Next scene', exact: true }).isDisabled(), true);
  for (const chapter of chapters) {
    await page.getByRole('button', { name: `Chapter: ${chapter.label}`, exact: true }).click();
    assert.equal(await title(), scenes.find(scene => scene.chapter === chapter.id).title);
    assert.equal(await page.getByRole('button', { name: `Chapter: ${chapter.label}`, exact: true }).getAttribute('aria-current'), 'step');
  }
  await page.getByRole('button', { name: 'Chapter: Approve', exact: true }).click();
  assert.equal(await page.locator('.walkthrough-item.candidate').count(), 0);
  assert.ok(await page.locator('.walkthrough-item.approved').count() > 0);
  await page.getByRole('button', { name: 'Chapter: Source change', exact: true }).click();
  assert.ok(await page.locator('.walkthrough-item.withdrawn').count() > 0);
  await page.getByRole('button', { name: 'Chapter: The idea', exact: true }).click();
  await page.getByRole('button', { name: 'Play walkthrough', exact: true }).click();
  await page.clock.runFor(sceneSeconds * 1000 + 100);
  assert.equal(await title(), scenes[1].title);
  await page.getByRole('button', { name: 'Pause walkthrough', exact: true }).click();
  await page.clock.runFor(sceneSeconds * 3000);
  assert.equal(await title(), scenes[1].title);
  await page.keyboard.press('ArrowRight');
  assert.equal(await title(), scenes[2].title);
  for (const width of [1440, 1024, 768, 390, 360]) {
    await page.setViewportSize({ width, height: 900 });
    for (const chapter of ['Acquire', 'Reuse', 'Source change']) {
      await page.getByRole('button', { name: `Chapter: ${chapter}`, exact: true }).click();
      assert.equal(await page.locator('.walkthrough-dialog').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Walkthrough overflow at ${width}`);
      assert.equal(await page.locator('.walkthrough-body').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Walkthrough body overflow at ${width}`);
    }
    await page.screenshot({ path: `${screenshots}/neurons-walkthrough-${width}.png` });
  }
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('.walkthrough-dialog').count(), 0);
  assert.equal(requests.length, before, 'The walkthrough sends no requests');
  assert.deepEqual(errors, []);
  console.log(`PASS: client demo mode, guided steps and explained refusals; walkthrough ${scenes.length} scenes / ${chapters.length} chapters, navigation, playback, responsive layouts and zero requests.`);
} catch (error) {
  if (page) { await page.screenshot({ path: `${screenshots}/neurons-failure.png` }).catch(() => {}); console.error((await page.locator('body').innerText()).slice(-6000)); }
  throw error;
} finally { await browser?.close(); await lab.close(); }
