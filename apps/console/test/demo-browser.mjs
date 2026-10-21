import assert from 'node:assert/strict';
import { mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { fixture } from './support.mjs';
import { chapters, scenes, duration } from '../public/demo.js';

const recording = JSON.parse(readFileSync(new URL('../public/examples/demo.recording.json', import.meta.url)));
const lab = await fixture();
const screenshots = fileURLToPath(new URL('../test-results/', import.meta.url));
mkdirSync(screenshots, { recursive: true });
const start = index => scenes.slice(0, index).reduce((total, scene) => total + scene.seconds * 1000, 0);
let browser;
let page;
try {
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.clock.install();
  const errors = [];
  const requests = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.text().includes('Content Security Policy')) errors.push(message.text()); });
  await page.goto(lab.url);
  await page.getByText('Connected', { exact: true }).waitFor();
  page.on('request', request => { if (new URL(request.url()).pathname.startsWith('/api/')) requests.push(request.method()); });
  await page.getByRole('button', { name: 'DEMO', exact: true }).click();
  await page.getByRole('button', { name: 'Open guided walkthrough', exact: true }).click();
  const guidedRequestCount = requests.length;
  const dialog = page.getByRole('dialog');
  await page.getByRole('heading', { name: 'Meet Neurons', exact: true }).waitFor();
  assert.ok(await dialog.getByRole('heading', { name: 'Neurons', exact: true }).isVisible());
  assert.equal(await page.locator('.demo-neuron').count(), 0);
  await page.getByText('An empty Brain', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: 'Previous scene', exact: true }).isDisabled(), true);
  await page.screenshot({ path: `${screenshots}/neurons-architecture.png` });
  for (const name of ['Customer', 'Admin / integration', 'Agent / application', 'Optional LLM', 'Brain Server', 'Persistent storage', 'Knowledge', 'Episodes', 'Ranking + constraints', 'Learning']) {
    await page.getByRole('button', { name: `Inspect ${name}`, exact: true }).click();
    await page.getByRole('complementary', { name: 'Component inspection' }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Play demo', exact: true }).count(), 1);
    await page.getByRole('button', { name: 'Close inspection', exact: true }).click();
  }
  await page.getByRole('button', { name: 'Chapter: Setup', exact: true }).click();
  await page.getByRole('button', { name: 'Play demo', exact: true }).click();
  assert.equal(await page.getByRole('button', { name: 'Pause demo', exact: true }).evaluate(node => node === document.activeElement), true);
  await page.clock.runFor(1200);
  const pixels = () => page.locator('.demo-flow-canvas').evaluate(canvas => canvas.toDataURL());
  const moving = await pixels();
  await page.clock.runFor(800);
  assert.notEqual(await pixels(), moving, 'Request packet moves between architecture components');
  assert.equal(await page.locator('.demo-neuron').count(), 0, 'Neurons do not appear before the setup request arrives');
  await page.clock.runFor(3500);
  assert.equal(await page.locator('.demo-neuron').count(), 4);
  await page.getByRole('button', { name: 'Pause demo', exact: true }).click();
  const position = await page.getByLabel('Demo timeline').inputValue();
  const paused = await pixels();
  await page.clock.runFor(15000);
  assert.equal(await page.getByLabel('Demo timeline').inputValue(), position);
  assert.equal(await pixels(), paused);
  await page.getByLabel('Playback speed').selectOption('2');
  await page.getByRole('button', { name: 'Play demo', exact: true }).click();
  await page.clock.runFor(1000);
  await page.getByRole('button', { name: 'Pause demo', exact: true }).click();
  assert.ok(Number(await page.getByLabel('Demo timeline').inputValue()) >= Number(position) + 2000);
  const seek = async (index, progress = 0) => {
    await page.getByLabel('Demo timeline').evaluate((node, value) => { node.value = String(value); node.dispatchEvent(new Event('input', { bubbles: true })); }, start(index) + scenes[index].seconds * 1000 * progress);
    await page.getByRole('heading', { name: scenes[index].title, exact: true }).waitFor();
  };
  for (const [index, scene] of scenes.entries()) {
    await seek(index, 0.85);
    const snapshot = recording.steps.find(step => step.id === scene.after);
    assert.equal(await page.locator('.demo-scene-area').getAttribute('data-state'), scene.after);
    assert.equal(await page.locator('.demo-neuron').count(), snapshot.graph.neurons.length);
    assert.equal(await page.locator('.demo-subtitle').innerText(), scene.caption);
    assert.ok((await page.getByRole('region', { name: 'Memory comparison' }).innerText()).includes('Basic memory + context'));
    if (scene.after === 'constraint') assert.equal(await page.locator('.demo-neuron.vetoed').count(), 1);
    if (index === 13) await page.screenshot({ path: `${screenshots}/neurons-veto.png` });
    if (index === 18) await page.screenshot({ path: `${screenshots}/neurons-learning.png` });
  }
  assert.equal(await page.locator('.demo-score strong').first().innerText(), '0.70');
  assert.equal(await page.locator('.demo-veto').count(), 0);
  assert.equal(await page.locator('.demo-chat-turn').count(), 2);
  await page.getByText('Previous transcript: not supplied', { exact: true }).waitFor();
  await page.getByText('Try restarting the app first.', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: 'Next scene', exact: true }).isDisabled(), true);
  await page.getByRole('button', { name: 'Inspect Neuron: Restart', exact: true }).click();
  await page.getByRole('complementary', { name: 'Component inspection' }).getByText('Neuron / solution', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Close inspection', exact: true }).click();
  await page.locator('.demo-evidence summary').click();
  assert.ok((await page.locator('.demo-evidence pre').innerText()).includes('demo:0002'));
  await page.locator('.demo-evidence summary').click();
  await page.getByLabel('Demo timeline').evaluate((node, value) => { node.value = String(value); node.dispatchEvent(new Event('input', { bubbles: true })); }, duration - 1000);
  await page.getByRole('button', { name: 'Play demo', exact: true }).click();
  await page.clock.runFor(1000);
  await page.getByText('Complete', { exact: true }).waitFor();
  for (const chapter of chapters) {
    await page.getByRole('button', { name: `Chapter: ${chapter.label}`, exact: true }).click();
    assert.equal(await page.getByRole('button', { name: `Chapter: ${chapter.label}`, exact: true }).getAttribute('aria-current'), 'step');
  }
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    await page.getByRole('button', { name: 'Enter fullscreen', exact: true }).click();
    await page.waitForFunction(() => !!document.fullscreenElement);
    await page.getByRole('button', { name: 'Exit fullscreen', exact: true }).click();
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await seek(23, 0.85);
  for (const [width, height] of [[1920, 1080], [1440, 1000], [1024, 768], [390, 844], [360, 800]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    await page.clock.runFor(100);
    await page.locator('.demo-scroll').evaluate(node => { node.scrollTop = 0; });
    assert.equal(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth), true, `Dialog fits ${width}px`);
    assert.equal(await page.locator('.demo-scroll').evaluate(node => node.scrollWidth <= node.clientWidth), true, `Content fits ${width}px`);
    const bounds = await page.locator('.demo-stage').evaluate(node => [...node.querySelectorAll('.demo-component, .demo-brain')].map(element => { const box = element.getBoundingClientRect(); return { name: element.dataset.component, left: box.left, right: box.right, top: box.top, bottom: box.bottom }; }));
    for (const [index, current] of bounds.entries()) for (const other of bounds.slice(index + 1)) assert.ok(current.right <= other.left || other.right <= current.left || current.bottom <= other.top || other.bottom <= current.top, `No overlap between ${current.name} and ${other.name} at ${width}px`);
    for (const canvas of await page.locator('.demo-flow-canvas, .demo-network-canvas').all()) assert.ok(await canvas.evaluate(node => node.getContext('2d').getImageData(0, 0, node.width, node.height).data.filter((value, index) => index % 4 === 3 && value > 0).length > 300), 'Architecture and Neuron connections are nonblank');
    const next = await page.getByRole('button', { name: 'Next scene', exact: true }).boundingBox();
    assert.ok(next.x >= 0 && next.x + next.width <= width && next.y + next.height <= height);
    await page.screenshot({ path: `${screenshots}/neurons-${width}.png` });
    if (width === 390) {
      await page.locator('.demo-brain').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${screenshots}/neurons-mobile-brain.png` });
      await page.locator('.demo-live-state').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${screenshots}/neurons-mobile-state.png` });
    }
  }
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await seek(2, 0.1);
  await page.getByRole('button', { name: 'Play demo', exact: true }).click();
  const still = await pixels();
  await page.clock.runFor(500);
  assert.equal(await pixels(), still, 'Reduced motion disables moving packets');
  await page.keyboard.press('Escape');
  assert.equal(await dialog.count(), 0);
  assert.equal(await page.getByRole('button', { name: 'DEMO', exact: true }).evaluate(node => node === document.activeElement), true);
  assert.equal(requests.length, guidedRequestCount, 'Recorded playback and inspection make no Brain API requests');
  assert.equal((await lab.client.facts()).total, 0);
  assert.equal((await lab.request('/api/brains/test/episodes')).body.episodes.length, 0);
  await page.route('**/examples/demo.recording.json', route => route.fulfill({ status: 503, body: '{}' }));
  await page.reload();
  await page.getByText('Connected', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'DEMO', exact: true }).click();
  await page.getByRole('button', { name: 'Open guided walkthrough', exact: true }).click();
  await page.getByRole('heading', { name: 'Demo unavailable', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Close demo', exact: true }).click();
  await page.unroute('**/examples/demo.recording.json');
  await page.getByRole('button', { name: 'DEMO', exact: true }).click();
  await page.getByRole('button', { name: 'Open guided walkthrough', exact: true }).click();
  await page.getByRole('heading', { name: 'Meet Neurons', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Close demo', exact: true }).click();
  assert.deepEqual(errors, []);
  console.log('PASS: 24 scenes / 6 chapters, architecture and Neuron inspection, timed setup, moving packets, pause/resume/seek/speed, chat, veto, learning, fresh-context reuse, fullscreen, reduced motion, five responsive viewports and zero Brain requests or writes.');
} catch (error) {
  if (page) { await page.screenshot({ path: `${screenshots}/neurons-failure.png` }).catch(() => {}); console.error((await page.locator('body').innerText()).slice(-10000)); }
  throw error;
} finally { await browser?.close(); await lab.close(); }