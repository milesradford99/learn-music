#!/usr/bin/env python3
"""
Deterministic offline audio renderer for learn-music.
Generates MP3 files from pure mathematical synthesis (no external recordings).
Requires: Python 3 standard library + ffmpeg.
"""

from __future__ import annotations

import math
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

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


def main() -> None:
    build_l01_audio()
    print(f"Rendered audio assets into {AUDIO_DIR}")


if __name__ == "__main__":
    main()
