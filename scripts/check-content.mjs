#!/usr/bin/env node
/**
 * Automated content and compliance checks for learn-music (see SCOPE.md).
 * Runs with Node.js built-ins only (no extra dependencies).
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const LESSONS_DIR = path.join(ROOT, 'src', 'content', 'lessons');
const PUBLIC_DIR = path.join(ROOT, 'public');
const COMPONENTS_DIR = path.join(ROOT, 'src', 'components');
const AUDIO_SCRIPT = path.join(ROOT, 'scripts', 'render-audio.py');
const SCORES_DIR = path.join(ROOT, 'scores');

const REQUIRED_SECTIONS = [
  '1. 上一级解决不了的',
  '2. 场景与问题',
  '3. 他是怎么想到的',
  '4. 这一级解决了什么',
  '5. 代价：还解决不了的',
  '6. 其他探索与取舍',
  '7. 去掉它会怎样',
  '8. 听一听',
  '9. 动手做',
  '10. 今天的音乐里',
  '11. 练习',
  '12. 出处',
];

const FORBIDDEN_META_WORDS = [
  '本系列',
  '本教程',
  '本文将',
  '我们将',
  '后面会',
  '稍后',
  '别担心',
  '恭喜',
  '你已经',
  '技能',
  '下一级',
];

/** Minimal YAML frontmatter parser for our known schema */
function parseFrontmatter(raw) {
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!match) {
    throw new Error('Missing or malformed YAML frontmatter');
  }
  const fmText = match[1];
  const body = match[2];

  const data = {
    level: null,
    title: '',
    conceptsTaught: [],
    conceptsUsed: [],
    fragments: [],
  };

  const lines = fmText.split(/\r?\n/);
  let currentListKey = null;
  let currentFragment = null;

  for (const line of lines) {
    if (!line.trim() || line.trim().startsWith('#')) continue;

    // Top-level key
    const topMatch = line.match(/^([A-Za-z0-9_]+):\s*(.*)$/);
    if (topMatch) {
      const [, key, val] = topMatch;
      currentFragment = null;
      if (val === '[]') {
        data[key] = [];
        currentListKey = null;
      } else if (val === '') {
        currentListKey = key;
        if (!Array.isArray(data[key])) data[key] = [];
      } else {
        currentListKey = null;
        const cleaned = val.replace(/^["']|["']$/g, '');
        if (key === 'level') data.level = Number(cleaned);
        else data[key] = cleaned;
      }
      continue;
    }

    // List item under fragments
    if (currentListKey === 'fragments') {
      const fragStart = line.match(/^\s+-\s+([A-Za-z0-9_]+):\s*(.*)$/);
      if (fragStart) {
        currentFragment = {};
        const [, k, v] = fragStart;
        currentFragment[k] = v.replace(/^["']|["']$/g, '');
        data.fragments.push(currentFragment);
        continue;
      }
      const fragProp = line.match(/^\s+([A-Za-z0-9_]+):\s*(.*)$/);
      if (fragProp && currentFragment) {
        const [, k, v] = fragProp;
        const cleaned = v.replace(/^["']|["']$/g, '');
        currentFragment[k] = k === 'deathYear' ? Number(cleaned) : cleaned;
        continue;
      }
    }

    // Simple string list item
    if (currentListKey) {
      const itemMatch = line.match(/^\s+-\s+(.*)$/);
      if (itemMatch) {
        data[currentListKey].push(itemMatch[1].replace(/^["']|["']$/g, '').trim());
      }
    }
  }

  return { data, body };
}

function checkLessonFile(filePath) {
  const rel = path.relative(ROOT, filePath);
  const raw = fs.readFileSync(filePath, 'utf8');
  const errors = [];

  let parsed;
  try {
    parsed = parseFrontmatter(raw);
  } catch (err) {
    return { rel, level: 999, errors: [`Frontmatter error: ${err.message}`], data: null };
  }

  const { data, body } = parsed;

  // 1. Check 12 required H2 headings in exact order
  const h2Matches = [...body.matchAll(/^##\s+(.+)$/gm)].map((m) => ({
    heading: m[1].trim(),
    index: m.index,
  }));

  if (h2Matches.length !== REQUIRED_SECTIONS.length) {
    errors.push(
      `Expected ${REQUIRED_SECTIONS.length} H2 sections, found ${h2Matches.length}: ${h2Matches.map((h) => h.heading).join(' | ')}`
    );
  }

  for (let i = 0; i < REQUIRED_SECTIONS.length; i++) {
    const expected = REQUIRED_SECTIONS[i];
    const actual = h2Matches[i]?.heading;
    if (actual !== expected) {
      errors.push(`Section ${i + 1} mismatch: expected "${expected}", got "${actual ?? '(missing)'}"`);
    }
  }

  // Check sections 4, 5, 6 are not wrapped inside <Reveal> or <details>
  for (const secIdx of [3, 4, 5]) {
    const start = h2Matches[secIdx]?.index;
    const end = h2Matches[secIdx + 1]?.index ?? body.length;
    if (start !== undefined) {
      const slice = body.slice(start, end);
      if (/<(Reveal|details)\b/i.test(slice)) {
        errors.push(`Section "${REQUIRED_SECTIONS[secIdx]}" must not contain a collapsible <Reveal>/<details> block`);
      }
    }
  }

  // 2. Check meta-discourse words in prose (strip import lines)
  const proseOnly = body.replace(/^import\s+.*$/gm, '');
  for (const word of FORBIDDEN_META_WORDS) {
    if (proseOnly.includes(word)) {
      errors.push(`Forbidden meta-discourse word found: "${word}"`);
    }
  }

  // 3. Copyright check on fragments
  for (const frag of data.fragments) {
    if (frag.status !== 'pd' && frag.status !== 'ref') {
      errors.push(`Fragment "${frag.id}" has invalid status "${frag.status}" (must be "pd" or "ref")`);
    }
    if (frag.status === 'pd') {
      if (!frag.composer || !frag.deathYear) {
        errors.push(`Public-domain fragment "${frag.id}" must declare both composer and deathYear`);
      }
    }
    if (frag.status === 'ref' && frag.audio) {
      errors.push(`Reference-only fragment "${frag.id}" must not include audio`);
    }
    if (frag.status === 'ref' && frag.score) {
      errors.push(`Reference-only fragment "${frag.id}" must not include a score`);
    }
    if (frag.score) {
      const scorePath = path.join(ROOT, frag.score);
      if (!scorePath.startsWith(SCORES_DIR + path.sep) || !fs.existsSync(scorePath)) {
        errors.push(`Fragment "${frag.id}" score not found under scores/: ${frag.score}`);
      }
    }
    if (frag.status === 'ref') {
      const usedBy = new RegExp(`<[A-Z][A-Za-z]*[^>]*\\bfragment=["']${frag.id}["']`);
      if (usedBy.test(body)) {
        errors.push(`Reference-only fragment "${frag.id}" must not be attached to an audio or score component`);
      }
    }
    if (frag.audio) {
      const audioDiskPath = path.join(PUBLIC_DIR, frag.audio.replace(/^\//, ''));
      if (!fs.existsSync(audioDiskPath) || fs.statSync(audioDiskPath).size === 0) {
        errors.push(`Fragment "${frag.id}" audio file missing or empty: ${frag.audio}`);
      }
    }
  }

  // 4. Verify all <AudioClip src="..." /> exist on disk
  for (const m of body.matchAll(/<AudioClip[\s\S]*?src=["']([^"']+)["']/g)) {
    const src = m[1];
    if (!src.startsWith('http')) {
      const audioDiskPath = path.join(PUBLIC_DIR, src.replace(/^\//, ''));
      if (!fs.existsSync(audioDiskPath) || fs.statSync(audioDiskPath).size === 0) {
        errors.push(`<AudioClip> audio file missing or empty: ${src}`);
      }
    }
  }

  // 5. Cited claims check: if "有据" appears, section 12 must have citations
  if (body.includes('有据')) {
    const sec12Start = h2Matches[11]?.index;
    const sec12 = sec12Start !== undefined ? body.slice(sec12Start) : '';
    const hasCitationBullet = /^\s*-\s+.+/m.test(sec12);
    if (!hasCitationBullet) {
      errors.push('Lesson contains "有据" claims but Section 12 (出处) has no citation list items');
    }
  }

  return { rel, level: data.level ?? 999, errors, data };
}

function main() {
  if (!fs.existsSync(LESSONS_DIR)) {
    console.error(`Lessons directory not found: ${LESSONS_DIR}`);
    process.exit(1);
  }

  const files = fs
    .readdirSync(LESSONS_DIR)
    .filter((f) => f.endsWith('.md') || f.endsWith('.mdx'))
    .map((f) => path.join(LESSONS_DIR, f));

  if (files.length === 0) {
    console.error('No lesson files found.');
    process.exit(1);
  }

  const results = files.map(checkLessonFile).sort((a, b) => a.level - b.level);

  // Concept ledger across lessons in level order
  const taughtSoFar = new Set();
  for (const res of results) {
    if (!res.data) continue;
    for (const c of res.data.conceptsTaught) {
      taughtSoFar.add(c);
    }
    for (const used of res.data.conceptsUsed) {
      if (!taughtSoFar.has(used)) {
        res.errors.push(`Concept ledger violation: "${used}" is used before being taught`);
      }
    }
  }

  // Component text shown on lesson pages must also avoid meta-discourse words
  const globalErrors = [];
  for (const f of fs.readdirSync(COMPONENTS_DIR).filter((n) => n.endsWith('.astro'))) {
    const text = fs.readFileSync(path.join(COMPONENTS_DIR, f), 'utf8');
    for (const word of FORBIDDEN_META_WORDS) {
      if (text.includes(word)) globalErrors.push(`src/components/${f}: forbidden meta-discourse word "${word}"`);
    }
  }

  // Every audio file must be produced by the repo's render script (no outside recordings)
  const audioScript = fs.readFileSync(AUDIO_SCRIPT, 'utf8');

  // Every score source: our own engraving of a public-domain work, with composer and source edition,
  // and rendered by the audio script (it parses them all with `render-audio.py --check`)
  const walkScores = (dir) =>
    fs.existsSync(dir)
      ? fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
          e.isDirectory() ? walkScores(path.join(dir, e.name)) : e.name.endsWith('.abc') ? [path.join(dir, e.name)] : []
        )
      : [];
  for (const file of walkScores(SCORES_DIR)) {
    const rel = path.relative(ROOT, file);
    const text = fs.readFileSync(file, 'utf8');
    for (const field of ['X', 'T', 'C', 'S', 'M', 'L', 'Q', 'K']) {
      if (!new RegExp(`^${field}:\\s*\\S`, 'm').test(text)) globalErrors.push(`${rel}: missing ${field}: header`);
    }
    if (!audioScript.includes(`"${path.basename(file)}"`)) {
      globalErrors.push(`${rel} is not rendered by scripts/render-audio.py`);
    }
  }
  const audioRoot = path.join(PUBLIC_DIR, 'audio');
  const walk = (dir) =>
    fs.existsSync(dir)
      ? fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
          e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]
        )
      : [];
  for (const file of walk(audioRoot)) {
    const name = path.basename(file);
    if (!audioScript.includes(`"${name}"`)) {
      globalErrors.push(`${path.relative(ROOT, file)} is not produced by scripts/render-audio.py`);
    }
  }

  let totalErrors = globalErrors.length;
  for (const err of globalErrors) console.error(`FAIL  ${err}`);
  for (const res of results) {
    if (res.errors.length === 0) {
      console.log(`PASS  ${res.rel} (L${res.level}: ${res.data?.title ?? ''})`);
    } else {
      console.error(`FAIL  ${res.rel}`);
      for (const err of res.errors) {
        console.error(`  - ${err}`);
      }
      totalErrors += res.errors.length;
    }
  }

  if (totalErrors > 0) {
    console.error(`\nChecks failed with ${totalErrors} error(s).`);
    process.exit(1);
  }

  console.log(`\nAll checks passed (${results.length} lesson(s) verified).`);
}

main();
