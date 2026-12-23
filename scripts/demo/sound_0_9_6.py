"""The sound of the 0.9.6 Christmas video: the contributed clips' own music, re-arranged, with small bells on top.

All three clips play the same song: D major, 100 beats a minute, bar lines at exactly 0, 2.4, 4.8 ... seconds. So whole
bars can be put in a new order (BARS) without changing speed or pitch, and the joins fall on the beat. The quiet bars sit
under what used to happen, and the full band comes in for what happens now. One bar is only half as long, just before the
fourth present, so that its lid and "Merry Christmas!" both land on the first beat of a bar.

The bells and soft knocks (BELLS) are made here from sine waves, in the key of the bar they fall in. No sound files are
stored or downloaded, and nothing outside the Python standard library and ffmpeg is needed.
"""
from __future__ import annotations

from array import array
from math import cos, exp, pi, sin
from pathlib import Path
from typing import Callable

RATE = 48000
BAR = 2.4
SECONDS = 92.4
JOIN = 0.025  # seconds a bar fades in over the end of the one before, finishing on the beat

# (clip, first bar in the clip, bars). Halves are allowed. The clips' bars count from 0.
BARS: list[tuple[str, float, float]] = [
    ("topics", 0, 5),     #  0.0  opening; the band comes in with the first present (4.8)
    ("pages", 9, 4),      # 12.0  up to the second present (16.8), then quiet: the page is emptied
    ("pages", 15, 3),     # 21.6  build; full band (24.0) while the page stays and comes back
    ("ask", 19, 2),       # 28.8  quiet again (31.2) for the change that said nothing
    ("ask", 5, 2),        # 33.6  build; band (36.0) as it tells you
    ("ask", 9, 8),        # 38.4  up to the third present (40.8), quiet while Ask waits, band (52.8) for Try again
    ("ask", 19, 2),       # 57.6  the connection drops (60.0)
    ("ask", 24, 4),       # 62.4  build; full band (64.8) as Ask goes back for the answer
    ("pages", 28.5, 1.5), # 72.0  the half bar, then the fourth present (73.2)
    ("topics", 7, 2),     # 75.6  Teams: timed out, tried again, carries on
    ("ask", 30, 2),       # 80.4  the stocking
    ("ask", 19, 2),       # 85.2  one last build, and "Merry Christmas!" (87.6)
    ("ask", 33, 1),       # 90.0  the song's own ending
]

# (seconds, kind, notes, seconds between notes, level). Each is within 0.05 s of what it belongs to on screen.
BELLS: list[tuple[float, str, str, float, float]] = [
    (5.10, "lid", "D6 F#6 A6", 0.075, 1.0),              # present 1 opens
    (8.40, "bell", "F#6 B6", 0.075, 0.8),                # the new Topics page is there
    (13.575, "bell", "E6 A6", 0.075, 0.8),               # the new theme's page is there
    (17.70, "lid", "A5 D6 F#6 A6", 0.075, 0.65),         # present 2 opens
    (19.65, "knock", "F#4 D4", 0.15, 0.8),               # the page is emptied
    (29.475, "bell", "E5 A5 C#6 E6", 0.075, 0.9),        # WorkStation is back, and so is the page
    (36.525, "bell", "A5 D6", 0.15, 0.7),                # you're told
    (41.10, "lid", "F#5 A5 D6 F#6 A6", 0.075, 0.65),     # present 3 opens
    (50.25, "bell", "G5 B5 D6 G6", 0.075, 0.5),          # Ask answers
    (57.15, "knock", "B4", 0, 0.9),                      # Try again is pressed
    (57.60, "bell", "C#6 E6 A6", 0.075, 0.9),            # and answers
    (59.25, "knock", "E4 C#4", 0.15, 0.8),               # the connection drops
    (69.30, "bell", "B5 D6 F#6 B6", 0.075, 1.0),         # the answer arrives
    (73.35, "lid", "F#5 A5 D6 E6 F#6 A6", 0.075, 0.7),   # present 4 opens
    (75.00, "bell", "A5", 0, 0.8),                       # load the list
    (76.05, "knock", "D5 B4", 0.15, 0.9),                # timed out
    (77.25, "bell", "B5 D6", 0.15, 0.8),                 # try once more
    (78.45, "bell", "A5 C#6 E6", 0.075, 0.9),            # sync carries on
    (82.65, "bell", "F#6", 0, 0.8),                      # three baubles
    (83.10, "bell", "G6", 0, 0.8),
    (83.55, "bell", "B6", 0, 0.8),
    # The start of Jingle Bells (1857, public domain) under "Merry Christmas!", then one last chord
    (87.60, "tune", "F#6 F#6 F#6", 0.3, 0.75),
    (88.80, "tune", "F#6 F#6 F#6", 0.3, 0.75),
    (90.00, "chord", "D5 A5 D6 F#6", 0.02, 1.1),
]

NOTES = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}

# How each kind sounds: seconds it rings, level, and its overtones as (times the note, level, seconds to fade to a third).
KINDS: dict[str, tuple[float, float, tuple[tuple[float, float, float], ...]]] = {
    "bell": (1.8, 0.085, ((1, 1.0, 0.42), (2, 0.28, 0.24), (3, 0.1, 0.13), (4.02, 0.12, 0.08))),
    "tune": (1.2, 0.15, ((1, 1.0, 0.2), (2, 0.3, 0.14), (3, 0.1, 0.09), (4.02, 0.1, 0.05))),
    "chord": (2.4, 0.07, ((1, 1.0, 1.4), (2, 0.25, 0.45), (3, 0.08, 0.16), (4.02, 0.08, 0.08))),
    "knock": (0.7, 0.17, ((1, 1.0, 0.13), (2, 0.18, 0.06), (3.93, 0.16, 0.03))),
}


def pitch(note: str) -> float:
    return 440 * 2 ** ((NOTES[note[:-1]] - 9) / 12 + int(note[-1]) - 4)


def tone(kind: str, note: str) -> array:
    seconds, level, partials = KINDS[kind]
    n = int(seconds * RATE)
    out = array("f", bytes(4 * n))
    for times, loud, fade in partials:
        # A damped sine by its recurrence, which is much quicker here than calling sin() for every sample.
        w, r = 2 * pi * pitch(note) * times / RATE, exp(-1 / (fade * RATE))
        a, b = 2 * r * cos(w), r * r
        y1, y2 = 0.0, -sin(w) / r * loud * level
        for i in range(n):
            y = a * y1 - b * y2
            out[i] += y
            y2, y1 = y1, y
    soft, end = int(0.003 * RATE), int(0.2 * RATE)
    for i in range(soft):
        out[i] *= i / soft
    for i in range(end):
        out[n - 1 - i] *= i / end
    return out


def lid(number: int) -> array:
    """The soft, hollow pop of a cardboard lid coming off. Each present is a different size."""
    n = int(0.4 * RATE)
    out = array("f", bytes(4 * n))
    size, phase = (1.0, 1.35, 0.8, 1.15)[number], 0.0
    for i in range(n):
        t = i / RATE
        phase += 2 * pi * size * (150 + 260 * exp(-t / 0.02)) / RATE
        out[i] = min(1, t / 0.002) * (0.3 * sin(phase) * exp(-t / 0.06) + 0.08 * sin(2.3 * phase) * exp(-t / 0.025))
    return out


def bells(path: Path) -> None:
    """Every bell and knock, as 32-bit stereo samples."""
    out = array("f", bytes(8 * int(SECONDS * RATE)))
    made: dict[tuple[str, str], array] = {}

    def add(sound: array, at: float, level: float, pan: float) -> None:
        start = round(at * RATE)
        left, right = level * cos((pan + 1) * pi / 4) * 1.414, level * sin((pan + 1) * pi / 4) * 1.414
        for i in range(min(len(sound), len(out) // 2 - start)):
            out[2 * (start + i)] += left * sound[i]
            out[2 * (start + i) + 1] += right * sound[i]

    lids = 0
    for at, kind, notes, gap, level in BELLS:
        if kind == "lid":
            add(lid(lids), at - 0.05, level, -0.3)  # the lid moves just before the sparkle
            kind, lids = "bell", lids + 1
        names = notes.split()
        for i, note in enumerate(names):
            if (kind, note) not in made:
                made[kind, note] = tone(kind, note)
            pan = 0 if kind == "knock" else -0.3 + 0.6 * i / max(1, len(names) - 1)
            add(made[kind, note], at + i * gap, level * (0.8 + 0.2 * (i + 1) / len(names)), pan)
    path.write_bytes(out.tobytes())


def music(ff: Callable[..., None], tmp: Path, src: dict[str, Path], path: Path) -> None:
    """The clips' bars in their new order, as 32-bit stereo samples."""
    clips: dict[str, array] = {}
    for name in {clip for clip, *_ in BARS}:
        raw = tmp / f"{name}.f32"
        ff("-i", str(src[name]), "-vn", "-ac", "2", "-ar", str(RATE), "-f", "f32le", str(raw))
        clips[name] = array("f")
        clips[name].frombytes(raw.read_bytes())
    out, join = array("f"), round(JOIN * RATE)
    for name, first, count in BARS:
        start, length = round(first * BAR * RATE), round(count * BAR * RATE)
        bars = clips[name][2 * start:2 * (start + length)]
        bars.extend([0.0] * (2 * length - len(bars)))
        if out:
            lead = clips[name][2 * (start - join):2 * start]
            for i in range(join):
                gain = (i + 0.5) / join * pi / 2
                for c in (0, 1):
                    k = 2 * (i - join) + c
                    out[k] = out[k] * cos(gain) + lead[2 * i + c] * sin(gain)
        out.extend(bars)
    path.write_bytes(out.tobytes())


def make(ff: Callable[..., None], tmp: Path, src: dict[str, Path]) -> Path:
    """The finished mix, exactly as long as the video."""
    song, top, mix = tmp / "song.raw", tmp / "bells.raw", tmp / "mix.wav"
    music(ff, tmp, src, song)
    bells(top)
    raw = ["-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i"]
    ff(*raw, str(song), *raw, str(top), "-filter_complex",
       # The bells get a little room, and the song dips slightly under them.
       "[1:a]aecho=0.9:0.9:47|83|131|197:0.16|0.13|0.1|0.07,asplit[b][key];"
       "[0:a][key]sidechaincompress=threshold=0.03:ratio=1.6:attack=8:release=220[s];"
       "[s][b]amix=inputs=2:normalize=0,volume=2.6dB,alimiter=limit=0.78:attack=4:release=60:level=0,"
       f"afade=t=in:d=0.01,afade=t=out:st={SECONDS - 0.9}:d=0.9:curve=qsin,atrim=0:{SECONDS}",
       "-ar", str(RATE), "-c:a", "pcm_s24le", str(mix))
    return mix


def add(ff: Callable[..., None], silent: Path, mix: Path, out: Path) -> None:
    """Put the mix on a finished video, whose picture is copied as it is."""
    # The app's file has to stay under 4 MB, so its sound is small; the release notes' copy has room.
    if out.suffix == ".webm":
        codec = ["-af", "pan=mono|c0=0.5*c0+0.5*c1", "-c:a", "libopus", "-b:a", "34k", "-vbr", "constrained", "-frame_duration", "60"]
    else:
        codec = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    ff("-i", str(silent), "-i", str(mix), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *codec, str(out))
