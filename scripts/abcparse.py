"""
Minimal ABC 2.1 subset parser for learn-music score sources (scores/**/*.abc).

Covers what the lesson fragments use: header fields (X T C S M L Q K), notes with
accidentals and octave marks, durations (2, /2, 3/2, /), broken rhythm (> <), rests (z x),
chords ([ceg]), ties (-), triplets ((3), grace notes ({g}), decorations (. !>! and other
!...! marks), slurs, bar lines and simple |: :| repeats. Accidentals last until the end of
the bar, for the same pitch in the same octave (ABC 2.1, section 4.2).

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

# Sharps / flats in key signatures, by number of sharps (+) or flats (-)
_SHARP_ORDER = "FCGDAEB"
_FLAT_ORDER = "BEADGCF"
_MAJOR_FIFTHS = {
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
    "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6, "Cb": -7,
}
_MODE_OFFSET = {"": 0, "maj": 0, "ion": 0, "m": -3, "min": -3, "aeo": -3, "dor": -2,
                "phr": -4, "lyd": 1, "mix": -1, "loc": -5}
_LETTER_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


class AbcError(ValueError):
    pass


@dataclass
class Note:
    start: Fraction          # in whole notes from the start of the tune
    length: Fraction         # in whole notes
    midi: int
    staccato: bool = False
    accent: bool = False
    grace: bool = False


@dataclass
class Tune:
    headers: dict[str, str]
    meter: tuple[int, int]
    unit: Fraction                       # L:
    beat_unit: Fraction                  # Q: note value per beat
    bpm: float                           # Q: beats per minute
    notes: list[Note] = field(default_factory=list)
    total: Fraction = Fraction(0)        # whole notes

    def seconds_per_whole(self) -> float:
        return 60.0 / self.bpm / float(self.beat_unit)

    def beat_count(self) -> int:
        return int(self.total / self.beat_unit)


def key_accidentals(key: str) -> dict[str, int]:
    m = re.match(r"^\s*([A-G])([#b]?)\s*([A-Za-z]*)", key)
    if not m:
        raise AbcError(f"unsupported key: {key!r}")
    tonic = m.group(1) + m.group(2)
    mode = m.group(3).lower()[:3]
    if mode not in _MODE_OFFSET:
        raise AbcError(f"unsupported mode: {key!r}")
    # tonic's position as a major key, then shift by mode
    if tonic not in _MAJOR_FIFTHS:
        raise AbcError(f"unsupported key: {key!r}")
    fifths = _MAJOR_FIFTHS[tonic] + _MODE_OFFSET[mode]
    acc = {}
    if fifths > 0:
        for letter in _SHARP_ORDER[:fifths]:
            acc[letter] = 1
    elif fifths < 0:
        for letter in _FLAT_ORDER[: -fifths]:
            acc[letter] = -1
    return acc


def _parse_fraction(text: str) -> Fraction:
    num, _, den = text.partition("/")
    return Fraction(int(num), int(den))


_NOTE_RE = re.compile(r"(\^\^|\^|__|_|=)?([A-Ga-g])([',]*)(\d*)(/*)(\d*)")
_REST_RE = re.compile(r"([zx])(\d*)(/*)(\d*)")


def _length(mult: str, slashes: str, div: str) -> Fraction:
    n = Fraction(int(mult)) if mult else Fraction(1)
    if slashes:
        d = int(div) if div else 2 ** len(slashes)
        n /= d
    return n


def parse(text: str) -> Tune:
    headers: dict[str, str] = {}
    body_lines: list[str] = []
    for raw in text.splitlines():
        line = raw.split("%", 1)[0].rstrip() if not raw.startswith("%abc") else ""
        if not line.strip():
            continue
        hm = re.match(r"^([A-Za-z]):\s*(.*)$", line)
        if hm and not body_lines and hm.group(1) != "|":
            headers[hm.group(1)] = hm.group(2).strip()
            continue
        body_lines.append(line)

    for required in ("X", "T", "M", "L", "K"):
        if required not in headers:
            raise AbcError(f"missing header {required}:")

    meter_txt = headers["M"]
    meter = (4, 4) if meter_txt == "C" else (2, 2) if meter_txt == "C|" else tuple(map(int, meter_txt.split("/")))
    unit = _parse_fraction(headers["L"])
    q = headers.get("Q", "1/4=120")
    qm = re.match(r"^\s*(\d+/\d+)\s*=\s*(\d+(?:\.\d+)?)\s*$", q)
    if not qm:
        raise AbcError(f"unsupported tempo: {q!r}")
    tune = Tune(headers=headers, meter=meter, unit=unit, beat_unit=_parse_fraction(qm.group(1)), bpm=float(qm.group(2)))
    key_acc = key_accidentals(headers["K"])

    body = " ".join(body_lines)
    _parse_body(body, tune, key_acc)
    return tune


def _parse_body(body: str, tune: Tune, key_acc: dict[str, int]) -> None:
    pos = Fraction(0)
    bar_acc: dict[tuple[str, int], int] = {}
    pending_staccato = False
    pending_accent = False
    pending_grace: list[int] = []
    tuplet_left = 0
    tuplet_ratio = Fraction(1)
    broken_next: Fraction | None = None
    last_events: list[Note] = []
    tie_open = False
    repeat_start_index = 0
    repeat_start_pos = Fraction(0)
    i = 0

    def pitch(acc_txt: str | None, letter: str, octs: str) -> int:
        base_letter = letter.upper()
        octave = 4 if letter.isupper() else 5
        octave += octs.count("'") - octs.count(",")
        k = (base_letter, octave)
        if acc_txt is not None:
            bar_acc[k] = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc_txt]
        alter = bar_acc.get(k, key_acc.get(base_letter, 0))
        return 12 * (octave + 1) + _LETTER_SEMITONE[base_letter] + alter

    def place(midis: list[int], length: Fraction) -> None:
        nonlocal pos, pending_staccato, pending_accent, pending_grace, tuplet_left, tuplet_ratio
        nonlocal broken_next, last_events, tie_open
        if tuplet_left:
            length *= tuplet_ratio
            tuplet_left -= 1
        if broken_next is not None:
            length *= broken_next
            broken_next = None
        if pending_grace:
            g_len = Fraction(1, 32)
            for j, gm in enumerate(pending_grace):
                tune.notes.append(Note(pos - g_len * (len(pending_grace) - j), g_len, gm, grace=True))
            pending_grace = []
        if tie_open and last_events and [n.midi for n in last_events] == midis:
            for n in last_events:
                n.length += length
            tie_open = False
        else:
            last_events = [Note(pos, length, m, pending_staccato, pending_accent) for m in midis]
            tune.notes.extend(last_events)
        tie_open = False
        pending_staccato = pending_accent = False
        pos += length

    while i < len(body):
        ch = body[i]
        if ch.isspace():
            i += 1
            continue
        if body.startswith("|:", i):
            bar_acc.clear()
            repeat_start_index, repeat_start_pos = len(tune.notes), pos
            i += 2
            continue
        if body.startswith(":|", i):
            bar_acc.clear()
            segment = tune.notes[repeat_start_index:]
            shift = pos - repeat_start_pos
            for n in segment:
                tune.notes.append(Note(n.start + shift, n.length, n.midi, n.staccato, n.accent, n.grace))
            pos += shift
            i += 2
            if i < len(body) and body[i] == "|":
                i += 1
            repeat_start_index, repeat_start_pos = len(tune.notes), pos
            continue
        if ch in "|]":
            bar_acc.clear()
            i += 1
            continue
        if ch == "[" and i + 1 < len(body) and body[i + 1] == "|":
            i += 2
            continue
        if ch == "!":
            end = body.index("!", i + 1)
            deco = body[i + 1:end]
            if deco in (">", "accent", "emphasis"):
                pending_accent = True
            elif deco == "staccato":
                pending_staccato = True
            i = end + 1
            continue
        if ch == ".":
            pending_staccato = True
            i += 1
            continue
        if ch == "L":
            pending_accent = True
            i += 1
            continue
        if ch == "(":
            m = re.match(r"\((\d)", body[i:])
            if m:
                p = int(m.group(1))
                q = {2: 3, 3: 2, 4: 3, 6: 2}.get(p, 2)
                tuplet_left, tuplet_ratio = p, Fraction(q, p)
                i += 2
            else:
                i += 1
            continue
        if ch == ")":
            i += 1
            continue
        if ch == "-":
            tie_open = True
            i += 1
            continue
        if ch in "><":
            n = 1
            while i + n < len(body) and body[i + n] == ch:
                n += 1
            factor = Fraction(1, 2 ** n)
            if last_events:
                prev_len = last_events[0].length
                new_prev = prev_len * (2 - factor) if ch == ">" else prev_len * factor
                for e in last_events:
                    e.length = new_prev
                pos += new_prev - prev_len
            broken_next = factor if ch == ">" else (2 - factor)
            i += n
            continue
        if ch == "{":
            end = body.index("}", i)
            for m in _NOTE_RE.finditer(body[i + 1:end]):
                pending_grace.append(pitch(m.group(1), m.group(2), m.group(3)))
            i = end + 1
            continue
        if ch == "[":
            end = body.index("]", i)
            inner = body[i + 1:end]
            midis = [pitch(m.group(1), m.group(2), m.group(3)) for m in _NOTE_RE.finditer(inner)]
            first = _NOTE_RE.search(inner)
            inner_len = _length(first.group(4), first.group(5), first.group(6)) if first else Fraction(1)
            m = re.match(r"(\d*)(/*)(\d*)", body[end + 1:])
            outer_len = _length(m.group(1), m.group(2), m.group(3))
            i = end + 1 + len(m.group(0))
            place(midis, tune.unit * inner_len * outer_len)
            continue
        m = _REST_RE.match(body, i)
        if m:
            length = tune.unit * _length(m.group(2), m.group(3), m.group(4))
            if tuplet_left:
                length *= tuplet_ratio
                tuplet_left -= 1
            if broken_next is not None:
                length *= broken_next
                broken_next = None
            pos += length
            last_events = []
            i = m.end()
            continue
        m = _NOTE_RE.match(body, i)
        if m:
            place([pitch(m.group(1), m.group(2), m.group(3))], tune.unit * _length(m.group(4), m.group(5), m.group(6)))
            i = m.end()
            continue
        raise AbcError(f"unexpected character {ch!r} at {i}: …{body[max(0, i - 10):i + 10]}…")

    tune.total = pos
    bar = Fraction(tune.meter[0], tune.meter[1])
    if pos % bar and pos % tune.beat_unit:
        raise AbcError(f"tune length {pos} is not a whole number of beats")


def parse_file(path: Path) -> Tune:
    return parse(path.read_text(encoding="utf8"))
