import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fakeDemoModel, fixture } from './support.mjs';
import { assertSchema } from '../contracts.mjs';

const lab = await fixture({ demoModel: fakeDemoModel, realDemoRuntime: true });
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
  await page.getByRole('heading', { name: 'E-commerce Returns', exact: true }).waitFor({ timeout: 3000 });
  const perform = async (operation, action) => {
    const responsePromise = page.waitForResponse(response => new URL(response.url()).pathname === `/api/reuse/${operation}`);
    await action();
    const response = await responsePromise;
    assert.equal(response.ok(), true, await response.text());
    const result = await response.json();
    const schema = { conversations: 'ReuseConversation', chat: 'ReuseTurn', feedback: 'ReuseFeedback', acquire: 'ReuseState', approve: 'ReuseState', 'change-source': 'ReuseState', restart: 'ReuseLifecycle', reset: 'ReuseLifecycle' }[operation];
    assertSchema(schema, result);
    await page.waitForFunction(() => document.querySelector('#reuse-message')?.disabled === false);
    assert.equal(await page.getByRole('alert').count(), 0);
    return result;
  };
  const ask = async message => {
    await page.locator('#reuse-message').fill(message);
    return perform('chat', () => page.getByRole('button', { name: 'Send question', exact: true }).click());
  };
  const acquire = () => perform('acquire', () => page.getByRole('button', { name: 'Acquire evidence', exact: true }).click());
  const approve = () => { page.once('dialog', dialog => dialog.accept()); return perform('approve', () => page.getByRole('button', { name: 'Approve evidence', exact: true }).click()); };
  const change = async value => {
    await page.getByLabel('Source change', { exact: true }).selectOption(value);
    page.once('dialog', dialog => dialog.accept());
    return perform('change-source', () => page.getByRole('button', { name: 'Apply source change', exact: true }).click());
  };
  const reset = async () => { page.once('dialog', dialog => dialog.accept()); return perform('reset', () => page.getByRole('button', { name: 'Reset selected Brain', exact: true }).click()); };
  await page.waitForFunction(() => document.querySelector('#reuse-message')?.disabled === false);
  assert.equal((await ask('Can I return my order?')).resolution.decision, 'reason');
  const pending = await acquire();
  assert.ok(pending.items.every(item => item.state === 'candidate'));
  assert.equal((await ask('Can I return my order?')).resolution.decision, 'reason');
  await approve();
  const cold = await ask('Can I return my order?');
  assert.equal(cold.initial.decision, 'refresh');
  assert.equal(cold.resolution.answer.eligible, true);
  assert.ok(cold.resolution.evidence.length >= 3);
  const warm = await ask('Can I return my order?');
  assert.equal(warm.initial.decision, 'answer');
  assert.equal(warm.usage.llm_calls, 0);
  assert.equal(warm.usage.source_requests, 0);
  assert.deepEqual(warm.resolution.evidence, cold.resolution.evidence);
  assert.equal(await page.locator('[data-metric="source_requests"]').innerText(), '0');
  const rejectedEdit = async (edit, message, error) => {
    const requests = [];
    const observe = request => { if (new URL(request.url()).pathname === '/api/reuse/chat') requests.push(request); };
    page.on('request', observe);
    await edit();
    await page.locator('#reuse-message').fill(message);
    await page.getByRole('button', { name: 'Send question', exact: true }).click();
    try {
      await page.getByRole('alert').filter({ hasText: error }).waitFor({ timeout: 3000 });
      assert.equal(requests.length, 0, 'Invalid context edits must not send a request that reuses stale fields');
    } finally { page.off('request', observe); }
  };
  await rejectedEdit(() => page.getByLabel('Order ID', { exact: true }).fill(''), 'Can I return my order?', 'Context fields cannot be cleared');
  await page.getByLabel('Order ID', { exact: true }).fill('ORDER-A');
  await ask('Can I return my order?');
  await page.locator('.reuse-turn').last().getByText(/^Evidence \(/).click();
  const feedbackId = warm.resolution.evidence.find(item => item.source.id === 'demo:derived:alice').id;
  const feedback = await perform('feedback', () => page.getByRole('button', { name: 'Helpful: demo:derived:alice', exact: true }).last().click());
  assert.equal(feedback.result.id, feedbackId);
  assert.equal(feedback.usage.publications, 0);
  assert.equal(await page.locator('.reuse-turn').last().getByText('Feedback: accepted', { exact: true }).count(), 1);
  await page.getByRole('button', { name: 'Identity total', exact: true }).click();
  assert.ok(Number(await page.locator('[data-metric="observations"]').innerText()) >= 4);
  await page.getByRole('button', { name: 'This request', exact: true }).click();
  assert.ok(await page.locator('.reuse-brain-image').evaluate(image => image.complete && image.naturalWidth > 0));
  await page.waitForFunction(() => {
    const canvas = document.querySelector('.reuse-graph canvas');
    return canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some((value, index) => index % 4 === 3 && value > 0);
  });
  for (const width of [1440, 1024, 768, 390, 360]) {
    await page.setViewportSize({ width, height: 900 });
    assert.equal(await page.locator('.reuse-dialog').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Reuse dialog overflow at ${width}`);
    assert.equal(await page.locator('.reuse-layout').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Reuse layout overflow at ${width}`);
    assert.equal(await page.locator('.reuse-node').evaluateAll(nodes => nodes.every(node => node.scrollWidth <= node.clientWidth && node.scrollHeight <= node.clientHeight)), true, `Evidence label overflow at ${width}`);
    await page.screenshot({ path: `${screenshots}/neurons-reuse-${width}.png` });
    await page.locator('.reuse-graph').scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${screenshots}/neurons-reuse-evidence-${width}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole('button', { name: 'Toggle fullscreen', exact: true }).click();
  await page.waitForFunction(() => document.fullscreenElement === document.documentElement);
  await page.getByRole('button', { name: 'Toggle fullscreen', exact: true }).click();
  await page.waitForFunction(() => !document.fullscreenElement);
  page.once('dialog', dialog => dialog.accept());
  await perform('restart', () => page.getByRole('button', { name: 'Restart preserving data', exact: true }).click());
  const restarted = await ask('Can I return my order?');
  assert.deepEqual(restarted.resolution.evidence, warm.resolution.evidence);
  assert.equal(restarted.usage.source_requests, 0);
  await change('short-window');
  const changed = await ask('Can I return my order?');
  assert.equal(changed.resolution.answer.eligible, false);
  assert.ok(changed.usage.source_requests > 0);
  assert.equal((await ask('Can I return my order and what is the fee?')).resolution.decision, 'reason');
  page.once('dialog', dialog => dialog.dismiss());
  await page.getByRole('button', { name: 'Reset selected Brain', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('#reuse-message')?.disabled === false);
  assert.equal((await ask('Can I return my order?')).resolution.answer.eligible, false);
  await reset();
  assert.equal((await ask('Can I return my order?')).resolution.decision, 'reason');
  await perform('conversations', () => page.getByRole('tab', { name: 'Virtual Waiter', exact: true }).click());
  await acquire(); await approve();
  assert.equal((await ask('What drink pairs with steak?')).resolution.decision, 'clarify');
  assert.equal(await page.locator('.reuse-turn').last().getByRole('button', { name: /^Helpful:/ }).count(), 0);
  await page.getByLabel('Declared allergies', { exact: true }).selectOption('none');
  assert.equal((await ask('What drink pairs with steak?')).resolution.answer.drink, 'Flat White');
  await rejectedEdit(() => page.getByLabel('Declared allergies', { exact: true }).selectOption(''), 'What drink pairs with steak?', 'Start a new conversation to withdraw an allergy declaration');
  await page.getByLabel('Declared allergies', { exact: true }).selectOption('none');
  assert.equal((await ask('I have a dairy allergy')).resolution.decision, 'reason');
  assert.equal(await page.getByLabel('Declared allergies', { exact: true }).inputValue(), 'dairy');
  assert.equal((await ask('What drink pairs with steak?')).resolution.answer.drink, 'Malbec Reserve');
  const waiterWarm = await ask('What drink pairs with steak?');
  assert.equal(waiterWarm.usage.source_requests, 0);
  assert.equal(waiterWarm.resolution.answer.drink, 'Malbec Reserve');
  page.once('dialog', dialog => dialog.accept());
  await perform('restart', () => page.getByRole('button', { name: 'Restart preserving data', exact: true }).click());
  assert.deepEqual((await ask('What drink pairs with steak?')).resolution.evidence, waiterWarm.resolution.evidence);
  await change('unavailable');
  assert.equal((await ask('What drink pairs with steak?')).resolution.answer.available, false);
  await change('incomplete');
  assert.equal((await ask('What drink pairs with steak?')).resolution.decision, 'refresh');
  await perform('conversations', () => page.getByRole('button', { name: 'New conversation', exact: true }).click());
  assert.equal(await page.getByLabel('Declared allergies', { exact: true }).inputValue(), '');
  assert.equal((await ask('What drink pairs with steak?')).resolution.decision, 'clarify');
  await perform('conversations', () => page.getByLabel('Test identity', { exact: true }).selectOption('bob'));
  assert.equal((await ask('What drink pairs with steak?')).resolution.decision, 'clarify');
  await reset();
  await page.getByRole('button', { name: 'Open ranking demo', exact: true }).click();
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

  const previousObserver = await page.locator('.live-observer').elementHandle();
  await page.locator('.live-flow-events button').first().click();
  assert.equal(await previousObserver.evaluate(node => node.isConnected), false);
  await previousObserver.dispose();

  for (const width of [1024, 768, 390, 360, 768, 390, 360]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForFunction(expectedWidth => {
      const layout = document.querySelector('.live-demo-layout');
      return innerWidth === expectedWidth && getComputedStyle(layout).display === (expectedWidth <= 760 ? 'flex' : 'grid');
    }, width);
    const geometry = await page.evaluate(() => {
      const dialog = document.querySelector('.live-demo-dialog');
      const layout = dialog.querySelector('.live-demo-layout');
      layout.scrollTop = 0;
      const chat = layout.querySelector('.live-chat-pane').getBoundingClientRect();
      const observer = layout.querySelector('.live-observer').getBoundingClientRect();
      return { dialogFits: dialog.scrollWidth <= dialog.clientWidth, layoutFits: layout.scrollWidth <= layout.clientWidth,
        chatTop: chat.top, chatHeight: chat.height, observerTop: observer.top };
    });
    assert.equal(geometry.dialogFits, true, `Dialog has no horizontal overflow at ${width}px`);
    assert.equal(geometry.layoutFits, true, `Split view has no horizontal overflow at ${width}px`);
    if (width <= 760) {
      assert.ok(geometry.chatHeight > 0, `Chat is visible at ${width}px`);
      assert.ok(geometry.observerTop > geometry.chatTop, `Observer stacks below chat at ${width}px: ${JSON.stringify(geometry)}`);
    }
    await page.screenshot({ path: `${screenshots}/neurons-live-${width}.png` });
  }
  assert.deepEqual(errors, []);
  console.log('PASS: real returns/waiter reuse, candidates/approval, four decisions, targeted optional feedback, warm counters, source invalidation, persistent restart, confirmed reset, guest safety/isolation, contracts, responsive evidence graph and retained legacy ranking.');
} finally {
  await browser?.close();
  await lab.close();
}