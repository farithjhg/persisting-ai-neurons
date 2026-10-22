import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fakeDemoModel, fixture } from './support.mjs';

const lab = await fixture({ demoModel: fakeDemoModel });
const screenshots = fileURLToPath(new URL('../test-results/', import.meta.url));
mkdirSync(screenshots, { recursive: true });
let browser;
try {
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(lab.url);
  await page.getByText('Connected', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'DEMO', exact: true }).click();
  await page.getByRole('heading', { name: 'Start with an empty Brain.' }).waitFor();
  assert.equal(await page.locator('.live-empty-graph').count(), 1);
  await page.getByRole('button', { name: 'Enter fullscreen' }).click();
  await page.waitForFunction(() => document.fullscreenElement === document.documentElement);
  await page.getByRole('button', { name: 'Exit fullscreen' }).click();
  await page.waitForFunction(() => !document.fullscreenElement);
  await page.screenshot({ path: `${screenshots}/neurons-live-empty.png` });

  await page.getByRole('button', { name: 'Set up sample knowledge' }).click();
  await page.getByRole('button', { name: /Restart isolated Brain/ }).waitFor();
  assert.equal(await page.locator('.live-neuron').count(), 7);
  assert.equal(await page.locator('.live-map-node-state').filter({ hasText: 'Ready' }).count(), 7);
  assert.ok(await page.locator('.live-brain-backdrop').evaluate(image => image.complete && image.naturalWidth > 0));
  assert.ok(await page.locator('.live-brain-connections').evaluate(canvas => canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some((value, index) => index % 4 === 3 && value > 0)));
  assert.ok((await page.locator('.live-trace').innerText()).includes('Brain setup'));
  await page.locator('.live-flow-events button').first().click();
  assert.ok(await page.locator('[data-live-component="admin"]').evaluate(node => node.classList.contains('is-current')));
  await page.screenshot({ path: `${screenshots}/neurons-live-setup.png` });

  await page.locator('#live-message').fill("Synchronization is slow and I'm offline. What can I try?");
  await page.locator('#live-message').press('Enter');
  await page.getByText('Brain selected Restart the application: Close the application and reopen it.', { exact: true }).waitFor();
  assert.ok((await page.locator('.live-trace').innerText()).includes('Anthropic / Interpret question'));
  assert.ok((await page.locator('.live-trace').innerText()).includes('/suggest'));
  assert.ok((await page.locator('.live-trace').innerText()).includes('solution:restart-app'));
  assert.ok(!(await page.locator('.live-trace').innerText()).includes('%3A'));
  assert.ok(await page.locator('.live-flow-events button').count() > 2);
  await page.locator('.live-flow-events button').first().click();
  assert.equal(await page.locator('.live-flow-events button').first().getAttribute('aria-current'), 'step');
  await page.getByRole('button', { name: 'Replay flow' }).click();
  await page.getByRole('button', { name: 'Pause flow' }).waitFor();
  await page.getByRole('button', { name: 'Pause flow' }).click();
  assert.equal(await page.locator('[data-neuron="issue:slow-sync"]').getAttribute('data-used-count'), '1');
  assert.equal(await page.locator('[data-neuron="constraint:environment"]').getAttribute('data-used-count'), '1');
  await page.locator('.live-citations summary').filter({ hasText: 'Brain ranking and constraints' }).click();
  assert.equal(await page.locator('.live-veto').count(), 1);
  await page.screenshot({ path: `${screenshots}/neurons-live-veto.png` });

  await page.getByRole('button', { name: 'Helpful', exact: true }).click();
  await page.getByText(/Learned: issue:slow-sync -> solution:restart-app \+0.2/).waitFor();
  await page.getByRole('button', { name: 'New conversation' }).click();
  await page.getByRole('heading', { name: 'Ask the support Brain' }).waitFor();
  assert.equal(await page.locator('[data-neuron="issue:slow-sync"]').getAttribute('data-used-count'), '1');
  assert.equal(await page.locator('[data-neuron="issue:slow-sync"] .live-map-node-state').innerText(), 'Used before');
  await page.locator('#live-message').fill('Sync is still slow. What should I try first?');
  await page.locator('#live-message').press('Enter');
  await page.getByText('Brain selected Restart the application: Close the application and reopen it.', { exact: true }).last().waitFor();
  await page.locator('.live-citations summary').filter({ hasText: 'Brain ranking and constraints' }).last().click();
  assert.ok((await page.locator('.live-ranked').first().innerText()).includes('score 0.70'));
  assert.equal(await page.locator('.live-veto').count(), 0);
  assert.equal(await page.locator('[data-neuron="issue:slow-sync"]').getAttribute('data-used-count'), '2');
  assert.equal(await page.locator('[data-neuron="solution:restart-app"]').getAttribute('data-used-count'), '2');
  assert.equal(await page.locator('[data-neuron="environment:offline"]').getAttribute('data-used-count'), '1');
  assert.equal(await page.locator('[data-neuron="signal:accepted"]').getAttribute('data-used-count'), '1');
  await page.locator('[data-neuron="issue:slow-sync"]').click();
  assert.equal(await page.locator('.live-neuron-usage strong').innerText(), '2');
  assert.ok((await page.locator('.live-neuron-usage').innerText()).includes('interactions in this demo'));
  assert.equal(await page.locator('.live-neuron-history li').count(), 2);
  await page.screenshot({ path: `${screenshots}/neurons-live-reuse.png` });

  // Switch to the second Brain Server (Virtual Waiter) inside DEMO
  await page.getByRole('button', { name: 'Brain: Virtual Waiter', exact: true }).click();
  await page.getByRole('heading', { name: 'Start with an empty Brain.' }).waitFor();
  assert.equal(await page.locator('.live-empty-graph').count(), 1);
  await page.getByRole('button', { name: 'Set up sample knowledge' }).click();
  await page.getByRole('heading', { name: 'Ask the Virtual Waiter Brain' }).waitFor();
  assert.equal(await page.locator('.live-neuron').count(), 8);
  await page.locator('#live-message').fill('I have a dairy allergy. What drink pairs with the Ribeye Steak?');
  await page.locator('#live-message').press('Enter');
  await page.getByText('Brain selected Malbec Reserve: Serve a glass of the Malbec Reserve with the Ribeye Steak.', { exact: true }).waitFor();
  assert.equal(await page.locator('[data-neuron="dish:ribeye-steak"]').getAttribute('data-used-count'), '1');
  assert.equal(await page.locator('[data-neuron="constraint:allergens"]').getAttribute('data-used-count'), '1');

  for (const width of [1024, 768, 390, 360]) {
    await page.setViewportSize({ width, height: 900 });
    await page.locator('.live-demo-layout').evaluate(node => node.scrollTop = 0);
    assert.equal(await page.locator('.live-demo-dialog').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Dialog has no horizontal overflow at ${width}px`);
    assert.equal(await page.locator('.live-demo-layout').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Split view has no horizontal overflow at ${width}px`);
    if (width <= 760) assert.ok(await page.locator('.live-observer').evaluate(node => node.getBoundingClientRect().top > document.querySelector('.live-chat-pane').getBoundingClientRect().top));
    await page.screenshot({ path: `${screenshots}/neurons-live-${width}.png` });
  }
  assert.deepEqual(errors, []);
  console.log('PASS: isolated empty state, real setup traces, free-text interaction, Brain constraint, explicit learning/reuse, and responsive live observability layout.');
} finally {
  await browser?.close();
  await lab.close();
}