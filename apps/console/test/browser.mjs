import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fixture } from './support.mjs';

const lab = await fixture();
let browser;
let page;
const screenshots = fileURLToPath(new URL('../test-results/', import.meta.url));
mkdirSync(screenshots, { recursive: true });
try {
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
  const errors = [];
  const failures = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('response', response => { if (response.status() >= 400 && !response.url().includes('/api/')) failures.push(`${response.status()} ${response.url()}`); });
  await page.goto(lab.url);
  await page.getByText('Connected', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Knowledge', exact: true }).click();
  await page.getByLabel('Knowledge JSON').fill('{ invalid');
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click();
  await page.getByRole('alert').waitFor();
  assert.equal((await lab.client.facts()).total, 0);
  await page.getByRole('button', { name: 'Load example', exact: true }).click();
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click();
  await page.getByRole('button', { name: 'Import knowledge', exact: true }).click();
  await page.getByText('Import complete.', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click();
  await page.getByText('Replace existing declarations', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: 'Import knowledge', exact: true }).isDisabled(), true);
  await page.getByLabel('Knowledge JSON').fill('{}');
  assert.equal(await page.getByRole('button', { name: 'Import knowledge', exact: true }).count(), 0);
  await page.getByRole('button', { name: 'Load example', exact: true }).click();
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click();
  await page.screenshot({ path: `${screenshots}/seed-desktop.png`, fullPage: true });
  await page.getByRole('button', { name: 'Chat', exact: true }).click();
  await page.getByLabel('Message', { exact: true }).fill('sync is slow');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await page.getByText('Close the application and reopen it.', { exact: true }).waitFor();
  await page.reload();
  await page.getByText('Close the application and reopen it.', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Accept answer', exact: true }).click();
  await page.locator('.section').filter({ has: page.getByRole('heading', { name: 'Learning delta', exact: true }) }).getByRole('cell', { name: '0.200', exact: true }).waitFor();
  await page.waitForFunction(() => {
    const canvas = document.querySelector('#evidence-graph');
    if (!canvas) return false;
    const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    return data.filter((value, index) => index % 4 === 3 && value > 0).length > 200;
  });
  await page.screenshot({ path: `${screenshots}/chat-desktop.png`, fullPage: true });
  await page.getByRole('button', { name: 'Requests', exact: true }).click();
  await page.getByText(/\/close$/, { exact: false }).waitFor();
  await page.getByRole('button', { name: 'Episode', exact: true }).click();
  await page.locator('.inspector pre').waitFor();
  await page.getByRole('button', { name: 'Decision', exact: true }).click();
  const downloaded = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export conversation', exact: true }).click();
  assert.equal((await downloaded).suggestedFilename(), 'conversation.json');
  await page.getByLabel('Brain server', { exact: true }).selectOption('other');
  await page.getByRole('heading', { name: 'What is on your mind?' }).waitFor();
  assert.equal(await page.locator('.turn').count(), 0);
  await page.getByLabel('Brain server', { exact: true }).selectOption('test');
  await page.getByText('Close the application and reopen it.', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Interaction profile', exact: true }).click();
  await page.getByLabel('Profile JSON').fill('{}');
  await page.getByRole('button', { name: 'Apply profile', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.dialog-error')?.textContent.length > 0);
  await page.getByRole('button', { name: 'Close profile', exact: true }).click();
  for (const [width, height] of [[1920, 1080], [390, 844], [360, 800]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, `No horizontal overflow at ${width}px`);
    const sendBox = await page.getByRole('button', { name: 'Send message', exact: true }).boundingBox();
    assert.ok(sendBox.width >= 36 && sendBox.x + sendBox.width <= width);
    await page.screenshot({ path: `${screenshots}/chat-${width}.png`, fullPage: true });
  }
  await page.getByRole('button', { name: 'Knowledge', exact: true }).click();
  await page.screenshot({ path: `${screenshots}/seed-mobile.png`, fullPage: true });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  await page.getByRole('button', { name: 'Activity', exact: true }).click();
  await page.locator('.episode-row').first().click();
  await page.locator('.episode-detail pre').waitFor();
  await page.getByRole('button', { name: 'Contracts', exact: true }).click();
  const links = await page.locator('.artifact-actions a[target="_blank"]').evaluateAll(nodes => nodes.map(node => node.href));
  for (const link of links) {
    const response = await fetch(link);
    assert.equal(response.status, 200, link);
    assert.ok(await response.json());
  }
  assert.equal(await page.locator('svg.lucide').count() > 5, true);
  assert.deepEqual(errors, []);
  assert.deepEqual(failures, []);
  console.log('PASS: browser import, replacement guard, chat, learning, traces, Brain isolation, profiles, downloads, episode history, assets, nonblank graph, and 360/390/1440/1920px layouts.');
} catch (error) {
  if (page) {
    await page.screenshot({ path: `${screenshots}/failure.png`, fullPage: true });
    console.error((await page.locator('body').innerText()).slice(-6000));
  }
  throw error;
} finally {
  await browser?.close();
  await lab.close();
}