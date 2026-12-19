#!/usr/bin/env node
/**
 * Headless-browser smoke test (SCOPE.md acceptance check 7).
 * Run after `npm run build`. Serves dist/ with a small static server, opens the index and every
 * non-draft lesson, and fails on console errors, failed requests, missing audio,
 * a broken string sim, pulse clip or tap trainer, or a Web MIDI widget without a fallback.
 *
 * CHROMIUM_PATH: optional browser binary, for machines with a preinstalled Chromium.
 */

import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PORT = Number(process.env.SMOKE_PORT ?? 4330);
const BASE = (process.env.BASE_PATH ?? (process.env.GITHUB_ACTIONS === 'true' ? '/learn-music' : '')).replace(/\/$/, '');
const ORIGIN = `http://localhost:${PORT}`;

function lessonSlugs() {
  const dir = path.join(ROOT, 'src', 'content', 'lessons');
  return fs
    .readdirSync(dir)
    .filter((f) => /\.mdx?$/.test(f))
    .filter((f) => !/^draft:\s*true\s*$/m.test(fs.readFileSync(path.join(dir, f), 'utf8')))
    .map((f) => f.replace(/\.mdx?$/, ''));
}

const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.svg': 'image/svg+xml', '.mp3': 'audio/mpeg', '.json': 'application/json', '.png': 'image/png' };

// Serve dist/ under BASE the way GitHub Pages does (dir/ -> dir/index.html).
function startServer() {
  const dist = path.join(ROOT, 'dist');
  if (!fs.existsSync(dist)) throw new Error('dist/ not found: run `npm run build` first');
  const server = http.createServer((req, res) => {
    const url = decodeURIComponent(new URL(req.url, ORIGIN).pathname);
    if (!url.startsWith(`${BASE}/`)) {
      res.writeHead(404).end();
      return;
    }
    let file = path.join(dist, url.slice(BASE.length));
    if (!file.startsWith(dist)) {
      res.writeHead(403).end();
      return;
    }
    if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html');
    if (!fs.existsSync(file)) {
      res.writeHead(404).end();
      return;
    }
    const type = TYPES[path.extname(file)] ?? 'application/octet-stream';
    const size = fs.statSync(file).size;
    // Byte ranges, as GitHub Pages serves them: browsers need them to seek in audio
    const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range ?? '');
    if (range) {
      const start = range[1] ? Number(range[1]) : Math.max(0, size - Number(range[2]));
      const end = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
      res.writeHead(206, { 'content-type': type, 'accept-ranges': 'bytes', 'content-range': `bytes ${start}-${end}/${size}`, 'content-length': end - start + 1 });
      fs.createReadStream(file, { start, end }).pipe(res);
      return;
    }
    res.writeHead(200, { 'content-type': type, 'accept-ranges': 'bytes', 'content-length': size });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(PORT, () => resolve(server)));
}

async function checkPage(browser, url, { noMidi = false } = {}) {
  const errors = [];
  const page = await browser.newPage();
  if (noMidi) {
    await page.addInitScript(() => {
      delete Navigator.prototype.requestMIDIAccess;
    });
  }
  page.on('console', (m) => m.type() === 'error' && errors.push(`console: ${m.text()}`));
  page.on('pageerror', (e) => errors.push(`page error: ${e.message}`));
  page.on('response', (r) => r.status() >= 400 && errors.push(`HTTP ${r.status()}: ${r.url()}`));

  const res = await page.goto(url, { waitUntil: 'networkidle' });
  if (!res || !res.ok()) errors.push(`page returned ${res?.status()}`);

  // Every audio clip must be fetchable
  for (const src of await page.$$eval('audio', (els) => els.map((a) => a.currentSrc || a.src))) {
    const r = await page.request.get(src);
    if (!r.ok()) errors.push(`audio ${r.status()}: ${src}`);
  }

  // String sim: starts at the open string (no spoiler) and reacts to the slider
  for (const sim of await page.$$('[data-string-sim]')) {
    const ratio = await sim.$eval('[data-out="ratio"]', (e) => e.textContent?.trim());
    if (ratio !== '1.00 : 1') errors.push(`string sim should start at 1.00 : 1, got "${ratio}"`);
    await sim.$eval('input[type=range]', (el) => {
      el.value = '0.5';
      el.dispatchEvent(new Event('input'));
    });
    const status = await sim.$eval('[data-out="status"]', (e) => e.textContent ?? '');
    if (!status.includes('2:1')) errors.push(`string sim at 1/2 should report 2:1, got "${status}"`);
    await sim.$eval('[data-action="pluck-both"]', (b) => b.click());
  }

  // Pulse clip: one light per beat in the timetable; seeking lights the right beat
  for (const clip of await page.$$('[data-pulse-clip]')) {
    const { dots, beats } = await clip.evaluate((el) => ({
      dots: el.querySelectorAll('.pulse-dot').length,
      beats: JSON.parse(el.getAttribute('data-beats') || '[]'),
    }));
    if (!beats.length || dots !== beats.length) errors.push(`pulse clip: ${dots} lights for ${beats.length} beats`);
    const k = Math.min(9, beats.length - 1);
    const shown = await clip.evaluate(async (el, t) => {
      const audio = el.querySelector('audio');
      if (audio.readyState < 1) await new Promise((r) => audio.addEventListener('loadedmetadata', r, { once: true }));
      await new Promise((r) => {
        audio.addEventListener('seeked', r, { once: true });
        audio.currentTime = t;
      });
      return el.querySelector('[data-out="beat"]').textContent.trim();
    }, beats[k] + 0.05);
    if (shown !== `第 ${k + 1} 拍`) errors.push(`pulse clip at beat ${k + 1} shows "${shown}"`);
  }

  // Tap trainer: starts, takes taps from the pad and the space bar, stops cleanly
  for (const tt of await page.$$('[data-tap-trainer]')) {
    await tt.$eval('[data-action="start"]', (b) => b.click());
    if (await tt.$eval('[data-action="tap"]', (b) => b.disabled)) errors.push('tap trainer: pad still disabled after start');
    await page.waitForTimeout(600);
    await tt.$eval('[data-action="tap"]', (b) => b.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })));
    await page.keyboard.press('Space');
    await tt.$eval('[data-action="stop"]', (b) => b.click());
    const status = await tt.$eval('[data-out="status"]', (e) => e.textContent ?? '');
    if (!status.includes('已停止')) errors.push(`tap trainer: unexpected status after stop "${status}"`);
  }

  // Web MIDI widgets ([data-midi]) must show [data-midi-fallback] where the API is missing (Safari)
  if (noMidi) {
    for (const w of await page.$$('[data-midi]')) {
      const fb = await w.$('[data-midi-fallback]');
      if (!fb || !(await fb.isVisible())) errors.push('Web MIDI widget has no visible fallback without requestMIDIAccess');
    }
  }

  await page.close();
  return errors;
}

async function main() {
  const server = await startServer();
  let failed = 0;
  try {
    const browser = await chromium.launch(
      process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}
    );
    const urls = [`${ORIGIN}${BASE}/`, ...lessonSlugs().map((s) => `${ORIGIN}${BASE}/lessons/${s}/`)];
    for (const url of urls) {
      for (const noMidi of [false, true]) {
        const errors = await checkPage(browser, url, { noMidi });
        const label = `${url.replace(ORIGIN, '')}${noMidi ? ' (no Web MIDI)' : ''}`;
        if (errors.length) {
          failed += errors.length;
          console.error(`FAIL  ${label}`);
          for (const e of errors) console.error(`  - ${e}`);
        } else {
          console.log(`PASS  ${label}`);
        }
      }
    }
    await browser.close();
  } finally {
    server.close();
  }
  if (failed) {
    console.error(`\nSmoke test failed with ${failed} error(s).`);
    process.exit(1);
  }
  console.log('\nSmoke test passed.');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
