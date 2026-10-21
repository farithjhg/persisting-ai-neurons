import { test } from 'node:test';
import assert from 'node:assert/strict';
import { captureDemo } from './demo-scenario.mjs';
import { createPlayback, chapters, scenes, duration, sceneState } from '../public/demo.js';
import { readFile } from 'node:fs/promises';

test('continuous video timeline preserves position through pause, speed changes, seeking and completion', () => {
  let queued;
  let clock = 0;
  let changes = 0;
  const playback = createPlayback(() => changes++, { now: () => clock, schedule: callback => { queued = callback; return 1; }, cancel: () => { queued = null; } });
  playback.go(-3);
  assert.equal(playback.state.index, 0);
  playback.toggle();
  clock += 2000;
  queued();
  assert.equal(playback.state.time, 2000);
  playback.pause();
  clock += 30000;
  assert.equal(playback.state.time, 2000);
  assert.equal(queued, null);
  playback.speed(2);
  playback.toggle();
  clock += 1000;
  queued();
  assert.equal(playback.state.time, 4000);
  playback.pause();
  playback.seek(duration - 1000);
  playback.toggle();
  clock += 1000;
  queued();
  assert.equal(playback.state.time, duration);
  assert.equal(playback.state.index, scenes.length - 1);
  assert.equal(playback.state.completed, true);
  assert.equal(playback.state.playing, false);
  assert.equal(queued, null);
  playback.toggle();
  assert.equal(playback.state.index, 0);
  playback.seek(-100);
  assert.equal(playback.state.time, 0);
  playback.seek(NaN);
  assert.equal(playback.state.time, 0);
  playback.dispose();
  assert.equal(queued, null);
  assert.ok(changes > 0);
});

test('published recording matches narration and contains actual evidence for every chapter', async () => {
  const recording = JSON.parse(await readFile(new URL('../public/examples/demo.recording.json', import.meta.url)));
  const step = id => recording.steps.find(entry => entry.id === id);
  assert.equal(recording.schema_version, '2.0');
  assert.equal(recording.steps.length, 11);
  assert.deepEqual([...new Set(scenes.map(scene => scene.chapter))], chapters.map(chapter => chapter.id));
  for (const [index, scene] of scenes.entries()) {
    assert.ok(step(scene.before));
    assert.ok(step(scene.after));
    assert.equal(sceneState(recording, { index, progress: 0.2 }).step.id, scene.before);
    assert.equal(sceneState(recording, { index, progress: 0.8 }).step.id, scene.after);
    if (index > 0) assert.equal(scene.before, scenes[index - 1].after, 'No unexplained state transitions');
  }
  assert.equal(recording.mode, 'recorded');
  assert.equal(step('architecture').graph.neurons.length, 0);
  assert.equal(step('neurons').graph.neurons.length, 4);
  assert.equal(step('connections').graph.synapses.length, 3);
  assert.equal(step('knowledge').status.stats.fact.nodes, 6);
  assert.equal(step('constraint').ranking.vetoed[0].item, 'solution:rebuild');
  assert.equal(step('feedback').status.stats.learned, undefined);
  assert.equal(step('learning').learned[0].delta, 0.2);
  assert.equal(step('new-session').ranking.winner.score, 0.7);
  assert.equal(step('new-session').ranking.vetoed.length, 0);
  for (const step of recording.steps) assert.ok(step.trace.every(entry => entry.status >= 200 && entry.status < 300));
});

test('demo records real constraints and learning across isolated episodes without changing facts', { timeout: 30000 }, async () => {
  const recording = await captureDemo();
  assert.equal(recording.steps.length, 11);
  assert.equal(recording.mode, 'recorded');
  const step = id => recording.steps.find(entry => entry.id === id);
  assert.equal(step('architecture').status.stats.fact?.nodes ?? 0, 0);
  assert.equal(step('neurons').status.stats.fact.nodes, 4);
  assert.equal(step('neurons').status.stats.fact.edges, 0);
  assert.equal(step('connections').status.stats.fact.edges, 3);
  assert.equal(step('knowledge').graph.neurons.length, 6);
  assert.equal(step('knowledge').graph.synapses.length, 3);
  assert.notEqual(step('request').episode.id, step('new-session').episode.id);
  assert.equal(step('learning').episode.status, 'closed');
  assert.ok(recording.steps.every(step => step.trace.length > 0));
  assert.ok(!JSON.stringify(recording).includes('Bearer'));
});