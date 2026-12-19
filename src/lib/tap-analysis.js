// Scoring for the tap-along trainer. Pure functions, no DOM: unit-tested in tests/tap-analysis.test.mjs.
// All times are in seconds on one clock (the audio clock); results are reported in milliseconds.

/**
 * Pair each click with the nearest unused tap within ±window seconds.
 * @param {number[]} clicks click times, ascending
 * @param {number[]} taps tap times, ascending (already corrected for latency)
 * @param {number} window largest |tap - click| that still counts
 * @returns {{ click: number, tap: number | null, offset: number | null }[]}
 */
export function matchTaps(clicks, taps, window) {
  const used = new Set();
  return clicks.map((click) => {
    let best = -1;
    let bestDist = Infinity;
    for (let i = 0; i < taps.length; i++) {
      if (used.has(i)) continue;
      const d = Math.abs(taps[i] - click);
      if (d <= window && d < bestDist) {
        best = i;
        bestDist = d;
      }
    }
    if (best < 0) return { click, tap: null, offset: null };
    used.add(best);
    return { click, tap: taps[best], offset: taps[best] - click };
  });
}

function mean(xs) {
  return xs.reduce((a, b) => a + b, 0) / xs.length;
}

function sd(xs) {
  if (xs.length < 2) return 0;
  const m = mean(xs);
  return Math.sqrt(xs.reduce((a, b) => a + (b - m) ** 2, 0) / (xs.length - 1));
}

/**
 * Follow mode: how close the taps were to the clicks.
 * meanMs > 0 means late on average; sdMs is how much the offsets wander.
 */
export function summarizeFollow(clicks, taps, interval) {
  const pairs = matchTaps(clicks, taps, interval * 0.45);
  const offsets = pairs.filter((p) => p.offset !== null).map((p) => p.offset);
  return {
    pairs,
    hits: offsets.length,
    total: clicks.length,
    meanMs: offsets.length ? Math.round(mean(offsets) * 1000) : null,
    sdMs: offsets.length >= 2 ? Math.round(sd(offsets) * 1000) : null,
  };
}

/** Least-squares slope and intercept of y over x. */
function fitLine(xs, ys) {
  const mx = mean(xs);
  const my = mean(ys);
  let num = 0;
  let den = 0;
  for (let i = 0; i < xs.length; i++) {
    num += (xs[i] - mx) * (ys[i] - my);
    den += (xs[i] - mx) ** 2;
  }
  const slope = den ? num / den : 0;
  return { slope, intercept: my - slope * mx };
}

/**
 * Fade mode: the clicks stop at silentFrom; the taps that follow show whether the pulse held.
 * @param {number[]} taps all taps, ascending
 * @param {number} silentFrom time of the first silent beat
 * @param {number} interval seconds per beat set on the metronome
 * @param {number} silentBeats how many taps were asked for after the clicks stopped
 */
export function analyzeFade(taps, silentFrom, interval, silentBeats) {
  const window = taps.filter((t) => t >= silentFrom - interval * 0.45).slice(0, silentBeats + 4);
  if (window.length < 4) return { enough: false, count: window.length };
  // Number each tap by beat. A gap of about two beats is a missed tap; a tiny gap is a double tap.
  const gaps = window.slice(1).map((t, i) => t - window[i]).sort((a, b) => a - b);
  const median = gaps[Math.floor(gaps.length / 2)];
  const own = [window[0]];
  const idx = [0];
  for (const t of window.slice(1)) {
    const g = t - own[own.length - 1];
    if (g < median * 0.5) continue;
    own.push(t);
    idx.push(idx[idx.length - 1] + Math.max(1, Math.round(g / median)));
  }
  if (own.length < 4) return { enough: false, count: own.length };
  const { slope } = fitLine(idx, own);
  const half = Math.floor(own.length / 2);
  const early = fitLine(idx.slice(0, half), own.slice(0, half)).slope;
  const late = fitLine(idx.slice(own.length - half), own.slice(own.length - half)).slope;
  const k0 = Math.round((own[0] - silentFrom) / interval);
  const expectedLast = silentFrom + (k0 + idx[idx.length - 1]) * interval;
  return {
    enough: true,
    count: own.length,
    bpm: Math.round(60 / slope),
    // positive: faster than the metronome
    tempoChangePct: Math.round((interval / slope - 1) * 100),
    // positive: the second half got faster than the first
    accelerationPct: half >= 2 ? Math.round((early / late - 1) * 100) : 0,
    // positive: the last tap arrived before the metronome would have
    aheadMs: Math.round((expectedLast - own[own.length - 1]) * 1000),
    taps: own,
  };
}

/**
 * Latency calibration: taps along with clicks; the average offset is the delay to subtract.
 * Rejects the result if fewer than 8 taps matched or they scatter too much to trust.
 */
export function calibrate(clicks, taps, interval) {
  const offsets = matchTaps(clicks, taps, interval * 0.45)
    .filter((p) => p.offset !== null)
    .map((p) => p.offset)
    .sort((a, b) => a - b);
  if (offsets.length < 8) return { ok: false, reason: 'few', count: offsets.length };
  // drop the most extreme tap on each side
  const kept = offsets.slice(1, -1);
  const latencyMs = Math.round(mean(kept) * 1000);
  const sdMs = Math.round(sd(kept) * 1000);
  if (sdMs > 70) return { ok: false, reason: 'scatter', latencyMs, sdMs, count: offsets.length };
  return { ok: true, latencyMs, sdMs, count: offsets.length };
}
