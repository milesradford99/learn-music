import test from 'node:test';
import assert from 'node:assert/strict';
import { matchTaps, summarizeFollow, analyzeFade, calibrate } from '../src/lib/tap-analysis.js';

const grid = (n, interval, from = 0) => Array.from({ length: n }, (_, i) => from + i * interval);

test('matchTaps pairs each click with its nearest tap once', () => {
  const pairs = matchTaps([0, 0.5, 1.0], [0.02, 0.49, 0.51], 0.2);
  assert.deepEqual(pairs.map((p) => p.tap), [0.02, 0.49, null]);
});

test('summarizeFollow reports a steady late tapper', () => {
  const clicks = grid(16, 0.6);
  const taps = clicks.map((c) => c + 0.03);
  const r = summarizeFollow(clicks, taps, 0.6);
  assert.equal(r.hits, 16);
  assert.equal(r.meanMs, 30);
  assert.equal(r.sdMs, 0);
});

test('summarizeFollow ignores taps far from any click', () => {
  const clicks = grid(4, 0.6);
  const r = summarizeFollow(clicks, [0.3, 0.9], 0.6);
  assert.equal(r.hits, 0);
  assert.equal(r.meanMs, null);
});

test('analyzeFade: holding the tempo', () => {
  const interval = 0.6;
  const taps = grid(16, interval, 4.8);
  const r = analyzeFade(taps, 4.8, interval, 16);
  assert.equal(r.enough, true);
  assert.equal(r.bpm, 100);
  assert.equal(r.tempoChangePct, 0);
  assert.equal(r.aheadMs, 0);
});

test('analyzeFade: speeding up, with one missed and one double tap', () => {
  const interval = 0.6;
  const taps = [];
  let t = 4.8;
  for (let i = 0; i < 16; i++) {
    taps.push(t);
    t += interval * (1 - 0.01 * i); // each gap 1% shorter than the last
  }
  taps.splice(6, 1); // missed beat
  taps.splice(3, 0, taps[2] + 0.04); // bounce
  const r = analyzeFade(taps, 4.8, interval, 16);
  assert.equal(r.enough, true);
  assert.ok(r.tempoChangePct > 3, `tempoChangePct ${r.tempoChangePct}`);
  assert.ok(r.accelerationPct > 3, `accelerationPct ${r.accelerationPct}`);
  assert.ok(r.aheadMs > 300, `aheadMs ${r.aheadMs}`);
});

test('analyzeFade needs a few taps', () => {
  assert.equal(analyzeFade([5, 5.6], 4.8, 0.6, 16).enough, false);
});

test('calibrate measures a constant delay and rejects scatter', () => {
  const clicks = grid(12, 0.6, 2.4);
  const ok = calibrate(clicks, clicks.map((c) => c + 0.08), 0.6);
  assert.equal(ok.ok, true);
  assert.equal(ok.latencyMs, 80);
  const wild = clicks.map((c, i) => c + (i % 2 ? 0.15 : -0.12));
  assert.equal(calibrate(clicks, wild, 0.6).ok, false);
  assert.equal(calibrate(clicks, clicks.slice(0, 5), 0.6).reason, 'few');
});
