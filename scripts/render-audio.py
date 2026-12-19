#!/usr/bin/env python3
"""
Deterministic offline audio renderer for learn-music.
Generates MP3 files from pure mathematical synthesis (no external recordings).
Requires: Python 3 standard library + ffmpeg.
Usage: render-audio.py [l01 l02 ...]   render the named levels (default: all)
       render-audio.py --check       parse every score, verify beat timetables (no ffmpeg)
"""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abcparse  # noqa: E402

SAMPLE_RATE = 44100
ROOT_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = ROOT_DIR / "public" / "audio"


def midi_to_freq(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def render_piano_note(
    freq: float,
    duration: float,
    velocity: float = 0.7,
    sample_rate: int = SAMPLE_RATE,
) -> list[float]:
    """Warm additive piano-like tone with natural harmonic decay."""
    n_samples = int(duration * sample_rate)
    out = [0.0] * n_samples
    # Harmonic amplitudes & decay rates (higher partials decay faster)
    partials = [
        (1.0, 1.00, 1.8),
        (2.0, 0.42, 2.8),
        (3.0, 0.22, 4.0),
        (4.0, 0.12, 5.5),
        (5.0, 0.06, 7.2),
        (6.0, 0.03, 9.0),
    ]
    attack_s = 0.008
    release_s = 0.06
    two_pi = 2.0 * math.pi

    for i in range(n_samples):
        t = i / sample_rate
        # Smooth attack and release envelope
        if t < attack_s:
            env = t / attack_s
        elif t > duration - release_s:
            env = max(0.0, (duration - t) / release_s)
        else:
            env = 1.0

        val = 0.0
        for mult, amp, decay in partials:
            f = freq * mult
            if f >= sample_rate * 0.45:
                continue
            val += amp * math.exp(-decay * t) * math.sin(two_pi * f * t)

        out[i] = val * env * velocity * 0.45
    return out


def mix_events(
    events: list[tuple[float, float, float, float]],
    tail: float = 0.5,
) -> list[float]:
    """
    events: list of (start_sec, freq_hz, duration_sec, velocity)
    """
    total_sec = max((s + d for s, _, d, _ in events), default=1.0) + tail
    total_samples = int(total_sec * SAMPLE_RATE)
    buf = [0.0] * total_samples

    for start, freq, dur, vel in events:
        note = render_piano_note(freq, dur, vel)
        offset = int(start * SAMPLE_RATE)
        for i, sample in enumerate(note):
            idx = offset + i
            if idx < total_samples:
                buf[idx] += sample

    # Gentle normalization with headroom
    peak = max((abs(x) for x in buf), default=1.0)
    if peak > 0.92:
        scale = 0.92 / peak
        buf = [x * scale for x in buf]
    return buf


def save_mp3(samples: list[float], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = Path(tmp.name)

    try:
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            frames = bytearray()
            for x in samples:
                clamped = max(-1.0, min(1.0, x))
                frames.extend(struct.pack("<h", int(clamped * 32767)))
            wf.writeframes(bytes(frames))

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(wav_path),
                "-codec:a",
                "libmp3lame",
                "-b:a",
                "128k",
                str(output_path),
            ],
            check=True,
        )
    finally:
        wav_path.unlink(missing_ok=True)


def build_l01_audio() -> None:
    l01_dir = AUDIO_DIR / "l01"

    # 1. 220 Hz -> 440 Hz -> both together (2:1 octave demo)
    events_octave = [
        (0.1, 220.0, 1.4, 0.8),
        (1.7, 440.0, 1.4, 0.8),
        (3.4, 220.0, 2.2, 0.72),
        (3.4, 440.0, 2.2, 0.72),
    ]
    save_mp3(mix_events(events_octave), l01_dir / "octave-220-440.mp3")

    # Happy Birthday, first two phrases (melody only; public domain, Hill sisters 1893)
    # In C major: G3 G3 A3 G3 C4 B3 | G3 G3 A3 G3 D4 C4
    # (start_beat, midi_note, dur_beats)
    hb_phrase = [
        (0.0, 55, 0.70),
        (0.75, 55, 0.25),
        (1.0, 57, 1.00),
        (2.0, 55, 1.00),
        (3.0, 60, 1.00),
        (4.0, 59, 1.90),
    ]
    hb_two_phrases = hb_phrase + [
        (6.0, 55, 0.70),
        (6.75, 55, 0.25),
        (7.0, 57, 1.00),
        (8.0, 55, 1.00),
        (9.0, 62, 1.00),
        (10.0, 60, 1.90),
    ]
    beat = 0.48
    pass_beats = 12.8

    # 2. Happy Birthday: low voice -> high voice (+12 semitones, 2:1) -> both together
    events_hb = []
    # Pass 1: low register (male voice range)
    for b, m, d in hb_two_phrases:
        events_hb.append((0.15 + b * beat, midi_to_freq(m), d * beat * 0.95, 0.75))
    # Pass 2: high register (+1 octave, female voice range)
    t2 = 0.15 + pass_beats * beat
    for b, m, d in hb_two_phrases:
        events_hb.append((t2 + b * beat, midi_to_freq(m + 12), d * beat * 0.95, 0.75))
    # Pass 3: both registers together (2:1)
    t3 = t2 + pass_beats * beat
    print(f"happy-birthday-octave: pass 2 at {t2:.2f}s, pass 3 at {t3:.2f}s")
    for b, m, d in hb_two_phrases:
        events_hb.append((t3 + b * beat, midi_to_freq(m), d * beat * 0.95, 0.65))
        events_hb.append((t3 + b * beat, midi_to_freq(m + 12), d * beat * 0.95, 0.65))
    save_mp3(mix_events(events_hb), l01_dir / "happy-birthday-octave.mp3")

    # 3. "去掉它会怎样" - Without 2:1 (high voice slightly sharp: 2.04x instead of 2.0x)
    events_clash = []
    for b, m, d in hb_phrase:
        f_low = midi_to_freq(m)
        f_off = f_low * 2.04  # just off the octave: audible beating against the low note's 2nd partial
        events_clash.append((0.15 + b * beat, f_low, d * beat * 0.95, 0.68))
        events_clash.append((0.15 + b * beat, f_off, d * beat * 0.95, 0.68))
    save_mp3(mix_events(events_clash), l01_dir / "without-octave-clash.mp3")

    # 4. "去掉它会怎样" - With 2:1 (exact octave blend)
    events_blend = []
    for b, m, d in hb_phrase:
        f_low = midi_to_freq(m)
        f_oct = f_low * 2.0
        events_blend.append((0.15 + b * beat, f_low, d * beat * 0.95, 0.68))
        events_blend.append((0.15 + b * beat, f_oct, d * beat * 0.95, 0.68))
    save_mp3(mix_events(events_blend), l01_dir / "with-octave-blend.mp3")


# ---------------------------------------------------------------------------
# Level 2: score-driven audio (scores/l02/*.abc -> mp3 + beat timetable)
# ---------------------------------------------------------------------------

SCORES_DIR = ROOT_DIR / "scores"


class Mixer:
    """Sums mono sample buffers placed at absolute times (seconds)."""

    def __init__(self) -> None:
        self.buf: list[float] = []

    def add(self, start: float, samples: list[float], gain: float = 1.0) -> None:
        offset = max(0, int(round(start * SAMPLE_RATE)))
        end = offset + len(samples)
        if end > len(self.buf):
            self.buf.extend([0.0] * (end - len(self.buf)))
        for i, s in enumerate(samples):
            self.buf[offset + i] += s * gain

    def render(self, tail: float = 0.6) -> list[float]:
        out = self.buf + [0.0] * int(tail * SAMPLE_RATE)
        peak = max((abs(x) for x in out), default=1.0)
        if peak > 0.92:
            scale = 0.92 / peak
            out = [x * scale for x in out]
        return out


def render_click(sample_rate: int = SAMPLE_RATE) -> list[float]:
    """Short wooden metronome tick; every tick is identical (no accents)."""
    n = int(0.045 * sample_rate)
    two_pi = 2.0 * math.pi
    out = []
    for i in range(n):
        t = i / sample_rate
        env = math.exp(-t * 95.0) * min(1.0, t / 0.0015)
        out.append(0.55 * env * (math.sin(two_pi * 1760.0 * t) + 0.45 * math.sin(two_pi * 2650.0 * t)))
    return out


def _bandpass(samples: list[float], centre: float, q: float) -> list[float]:
    """RBJ biquad band-pass (constant 0 dB peak gain)."""
    w0 = 2.0 * math.pi * centre / SAMPLE_RATE
    alpha = math.sin(w0) / (2.0 * q)
    b0, b1, b2 = alpha, 0.0, -alpha
    a0, a1, a2 = 1.0 + alpha, -2.0 * math.cos(w0), 1.0 - alpha
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for x in samples:
        y = (b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2) / a0
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


def render_crowd_clap(seed: int, people: int = 14) -> list[float]:
    """Many hands clapping together, each a little early or late (deterministic)."""
    import random

    rng = random.Random(seed)
    length = int(0.16 * SAMPLE_RATE)
    out = [0.0] * length
    for _ in range(people):
        jitter = rng.uniform(0.0, 0.028)
        start = int(jitter * SAMPLE_RATE)
        n = int(0.05 * SAMPLE_RATE)
        noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
        burst = _bandpass(noise, rng.uniform(1100.0, 2400.0), 1.1)
        decay = rng.uniform(55.0, 85.0)
        gain = rng.uniform(0.5, 1.0)
        for i, s in enumerate(burst):
            t = i / SAMPLE_RATE
            env = math.exp(-t * decay) * min(1.0, t / 0.0008)
            if start + i < length:
                out[start + i] += s * env * gain
    peak = max(abs(x) for x in out) or 1.0
    return [x / peak * 0.5 for x in out]


def tune_events(tune, beat_to_sec, octave: int = 0, velocity: float = 0.7):
    """Piano events (start_sec, freq, dur_sec, vel) for a parsed tune.

    beat_to_sec maps a position in beats (Q: unit) to seconds, so tempo can drift.
    """
    events = []
    for n in tune.notes:
        b0 = float(n.start / tune.beat_unit)
        b1 = float((n.start + n.length) / tune.beat_unit)
        start = beat_to_sec(b0)
        if n.grace:
            events.append((start, midi_to_freq(n.midi + 12 * octave), 0.07, velocity * 0.55))
            continue
        full = beat_to_sec(b1) - start
        dur = full * (0.5 if n.staccato else 0.92)
        vel = velocity * (1.25 if n.accent else 1.0)
        events.append((start, midi_to_freq(n.midi + 12 * octave), dur, min(vel, 0.95)))
    return events


def add_piano(mixer: Mixer, events, offset: float = 0.0) -> None:
    for start, freq, dur, vel in events:
        mixer.add(offset + start, render_piano_note(freq, dur, vel))


def steady(bpm: float):
    return lambda beats: beats * 60.0 / bpm


def accelerating(bpm_from: float, bpm_to: float, total_beats: float):
    """Tempo rising linearly from bpm_from to bpm_to over total_beats."""
    k = (bpm_to - bpm_from) / total_beats

    def f(beats: float) -> float:
        if abs(k) < 1e-9:
            return beats * 60.0 / bpm_from
        # t(b) = ∫ 60 / (bpm_from + k·x) dx
        return 60.0 / k * math.log((bpm_from + k * beats) / bpm_from)

    return f


def beats_json(beat_times: list[float], bpm: float, duration: float) -> str:
    data = {
        "bpm": bpm,
        "duration": round(duration, 3),
        "beats": [round(t, 3) for t in beat_times],
    }
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


LEAD_IN = 0.25  # seconds of silence before the first beat


def l02_plan():
    """Everything Level 2 renders: {file name: (kind, payload)}. Used by both render and --check."""
    tune = abcparse.parse_file(SCORES_DIR / "l02" / "radetzky-theme.abc")
    bpm = tune.bpm
    n_beats = tune.beat_count()
    pass_len = n_beats * 60.0 / bpm

    # Section 8: the theme twice; second time the whole hall claps on every beat.
    pulse_beats = [LEAD_IN + i * 60.0 / bpm for i in range(2 * n_beats)]
    pulse_duration = LEAD_IN + 2 * pass_len
    return tune, bpm, n_beats, pass_len, pulse_beats, pulse_duration


def build_l02_audio() -> None:
    l02 = AUDIO_DIR / "l02"
    tune, bpm, n_beats, pass_len, pulse_beats, pulse_duration = l02_plan()
    click = render_click()

    # 1. Section 4: the same tick at 60 and then 120 beats per minute.
    m = Mixer()
    for i in range(8):
        m.add(LEAD_IN + i * 1.0, click)
    t2 = LEAD_IN + 8 * 1.0 + 1.0
    for i in range(16):
        m.add(t2 + i * 0.5, click)
    print(f"metronome-60-120: 120 bpm starts at {t2:.2f}s")
    save_mp3(m.render(), l02 / "metronome-60-120.mp3")

    # 2. Section 8: Radetzky theme alone, then again with the crowd clapping every beat.
    m = Mixer()
    events = tune_events(tune, steady(bpm), velocity=0.72)
    add_piano(m, events, LEAD_IN)
    add_piano(m, events, LEAD_IN + pass_len)
    for i in range(n_beats):
        m.add(LEAD_IN + pass_len + i * 60.0 / bpm - 0.006, render_crowd_clap(seed=200 + i), gain=1.0)
    print(f"radetzky-pulse: claps start at {LEAD_IN + pass_len:.2f}s")
    save_mp3(m.render(), l02 / "radetzky-pulse.mp3")
    (l02 / "radetzky-pulse.beats.json").write_text(beats_json(pulse_beats, bpm, pulse_duration), encoding="utf8")

    # 3. Section 7, without a shared beat: low voice steady, high voice keeps speeding up.
    m = Mixer()
    add_piano(m, tune_events(tune, steady(bpm), octave=-1, velocity=0.62), LEAD_IN)
    add_piano(m, tune_events(tune, accelerating(bpm, bpm * 1.25, n_beats), octave=0, velocity=0.62), LEAD_IN)
    save_mp3(m.render(), l02 / "without-shared-beat.mp3")

    # 4. Section 7, with a shared beat: both voices on the same tick.
    m = Mixer()
    add_piano(m, tune_events(tune, steady(bpm), octave=-1, velocity=0.62), LEAD_IN)
    add_piano(m, tune_events(tune, steady(bpm), octave=0, velocity=0.62), LEAD_IN)
    for i in range(n_beats):
        m.add(LEAD_IN + i * 60.0 / bpm, click, gain=0.7)
    save_mp3(m.render(), l02 / "with-shared-beat.mp3")


def check_scores() -> int:
    """Parse every score and confirm committed beat timetables match the scores (no ffmpeg needed)."""
    failures = 0
    for path in sorted(SCORES_DIR.rglob("*.abc")):
        try:
            tune = abcparse.parse_file(path)
            if not tune.notes:
                raise abcparse.AbcError("no notes")
            print(f"PASS  {path.relative_to(ROOT_DIR)} ({len(tune.notes)} notes, {tune.beat_count()} beats)")
        except (abcparse.AbcError, ValueError) as err:
            failures += 1
            print(f"FAIL  {path.relative_to(ROOT_DIR)}: {err}")
    _, bpm, _, _, pulse_beats, pulse_duration = l02_plan()
    expected = beats_json(pulse_beats, bpm, pulse_duration)
    json_path = AUDIO_DIR / "l02" / "radetzky-pulse.beats.json"
    if not json_path.exists() or json_path.read_text(encoding="utf8") != expected:
        failures += 1
        print(f"FAIL  {json_path.relative_to(ROOT_DIR)} is out of date: run `npm run audio -- l02`")
    return failures


BUILDERS = {"l01": build_l01_audio, "l02": build_l02_audio}


def main() -> None:
    args = sys.argv[1:]
    if args == ["--check"]:
        sys.exit(1 if check_scores() else 0)
    for name in args or list(BUILDERS):
        BUILDERS[name]()
    print(f"Rendered audio assets into {AUDIO_DIR}")


if __name__ == "__main__":
    main()
