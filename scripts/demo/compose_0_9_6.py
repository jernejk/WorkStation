"""The Christmas feature video for 0.9.6 (#204): four presents, made from the clips that came with the contributions.

compose.py joins whole clips. These three each had their own title, numbering and ending, so this takes only the parts
that show WorkStation, and draws one opening, a present for each feature, the Teams scene (which had no clip) and one
ending around them. A caption in the snow under each scene says what to look at, so the video works without its sound.
The artwork is drawn here, as ASS shapes that ffmpeg animates: there are no image files. The music is the clips' own,
re-arranged to fit, with small bells on top (sound_0_9_6.py).

    python3 scripts/demo/compose.py 0.9.6                  downloads the clips from their pinned addresses
    python3 scripts/demo/compose.py 0.9.6 --clips <dir>    uses topics.mp4, pages.mp4 and ask.mp4 in <dir>

Needs an ffmpeg with libass, and the open fonts Open Sans and Kaushan Script. On Debian or Ubuntu (WSL is fine):
apt install ffmpeg fonts-open-sans fonts-kaushanscript. Without the fonts it still works, but the text looks different.
"""
from __future__ import annotations

import hashlib
import random
import sys
import urllib.request
from pathlib import Path
from typing import Callable

if __package__:
    from . import sound_0_9_6 as sound
else:
    import sound_0_9_6 as sound

W, H, FPS = 1280, 800, 30
FADE = 0.4  # seconds each part overlaps the next
SANS, SCRIPT = "Open Sans", "Kaushan Script"

CLIPS = {
    "topics": "https://github.com/user-attachments/assets/d48c80f8-def0-4af1-a721-d99cf5446fde",
    "pages": "https://github.com/user-attachments/assets/d05eb16f-d862-441d-943b-bc6ee2a4ce8e",
    "ask": "https://github.com/user-attachments/assets/836a4da8-10ea-49ea-b8a4-7b28989c6e03",
}
# The scenes are cut by time and the music by bar, so another version of a clip would come out wrong.
SHA256 = {
    "topics": "bff3ad1e8271c4f2be6a9eeb48a11a61fb157e83006bfe81bec843d840a9bed3",
    "pages": "9e5257bb568837c9edc469d2c89099be161b0a741f592b2bd762bb421be3ffb9",
    "ask": "4c4aaccc42b72a00a398f01889d741f42149e60274bd9afcaca7c8cb847e2e89",
}
APP_LIMIT = 4_000_000  # bytes, for the file that ships in the app

WHITE, NAVY, SNOW, TEAL, AMBER, GOLD = "ffffff", "0f2347", "d2e3f4", "3de0d0", "ffb13b", "ffd479"
RED, GREEN, BLUE = "d62839", "2f9e63", "3b82e0"
PRESENTS = [
    (RED, "Topics\\Nopens faster", "The same clicks, timed side by side", "Faster Topics"),
    (GREEN, "Pages catch up\\Nby themselves", "When WorkStation restarts or stops answering", "Pages catch up"),
    (BLUE, "Ask\\Ncarries on", "When the AI model is busy or the connection drops", "Ask carries on"),
    ("8a4fd0", "Teams gets\\Na second try", "When loading your chat list times out", "Teams tries again"),
]

# (clip, from, to, before or now, caption). A "now" scene has the clip's "With this change" label replaced.
SCENES: dict[int, list[tuple[str, float, float, str, str]]] = {
    0: [
        ("topics", 6.0, 12.4, "both", "Topics opens in about a third of the time"),
        ("topics", 15.8, 20.8, "both", "A theme's page opens in about a sixth of the time"),
    ],
    1: [
        ("pages", 9.3, 13.4, "before", "A restart used to empty the page"),
        ("pages", 16.3, 26.1, "now", "Your page stays, and refreshes when WorkStation is back"),
        ("pages", 32.2, 36.2, "before", "A change that failed used to say nothing"),
        ("pages", 41.4, 46.4, "now", "You're told if a change may not have gone through"),
    ],
    2: [
        ("ask", 9.2, 13.2, "before", "A busy AI model used to leave you guessing"),
        ("ask", 16.2, 23.6, "now", "Ask says why you're waiting, then answers"),
        ("ask", 39.3, 45.6, "now", "No answer? Try again asks the same question for you"),
        ("ask", 54.3, 59.7, "before", "A dropped connection used to leave you without the answer"),
        ("ask", 62.2, 71.2, "now", "Ask goes back for your answer when it reconnects"),
    ],
}


# ------------------------------------------------------------------ drawing (ASS)


def ts(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def bgr(rgb: str) -> str:
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def poly(*pts: tuple[float, float]) -> str:
    first, *rest = pts
    return f"m {first[0]:.0f} {first[1]:.0f} l " + " ".join(f"{x:.0f} {y:.0f}" for x, y in rest)


def box(x: float, y: float, w: float, h: float, r: float = 0) -> str:
    if not r:
        return poly((x, y), (x + w, y), (x + w, y + h), (x, y + h))
    k, x2, y2 = r * 0.45, x + w, y + h
    return (f"m {x + r:.0f} {y:.0f} l {x2 - r:.0f} {y:.0f} b {x2 - k:.0f} {y:.0f} {x2:.0f} {y + k:.0f} {x2:.0f} {y + r:.0f} "
            f"l {x2:.0f} {y2 - r:.0f} b {x2:.0f} {y2 - k:.0f} {x2 - k:.0f} {y2:.0f} {x2 - r:.0f} {y2:.0f} "
            f"l {x + r:.0f} {y2:.0f} b {x + k:.0f} {y2:.0f} {x:.0f} {y2 - k:.0f} {x:.0f} {y2 - r:.0f} "
            f"l {x:.0f} {y + r:.0f} b {x:.0f} {y + k:.0f} {x + k:.0f} {y:.0f} {x + r:.0f} {y:.0f}")


def oval(cx: float, cy: float, rx: float, ry: float | None = None) -> str:
    ry = rx if ry is None else ry
    a, b = rx * 0.5523, ry * 0.5523
    return (f"m {cx - rx:.1f} {cy:.1f} b {cx - rx:.1f} {cy - b:.1f} {cx - a:.1f} {cy - ry:.1f} {cx:.1f} {cy - ry:.1f} "
            f"{cx + a:.1f} {cy - ry:.1f} {cx + rx:.1f} {cy - b:.1f} {cx + rx:.1f} {cy:.1f} "
            f"{cx + rx:.1f} {cy + b:.1f} {cx + a:.1f} {cy + ry:.1f} {cx:.1f} {cy + ry:.1f} "
            f"{cx - a:.1f} {cy + ry:.1f} {cx - rx:.1f} {cy + b:.1f} {cx - rx:.1f} {cy:.1f}")


class Art:
    """The shapes and text of one part, drawn in the order they're added."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.lines: list[str] = []

    def add(self, tags: str, body: str, start: float = 0, end: float | None = None) -> None:
        end = self.seconds + 0.1 if end is None else end
        self.lines.append(f"Dialogue: {len(self.lines)},{ts(start)},{ts(end)},D,,0,0,0,,{{{tags}}}{body}")

    def shape(self, path: str, colour: str, tags: str = "", start: float = 0, end: float | None = None,
              at: str = "\\pos(0,0)") -> None:
        self.add(f"\\an7{at}\\bord0\\shad0\\1c{bgr(colour)}{tags}\\p1", path + "{\\p0}", start, end)

    def text(self, x: float, y: float, text: str, size: int, colour: str = WHITE, bold: bool = True, align: int = 7,
             tags: str = "", start: float = 0, end: float | None = None, font: str = SANS, rise: bool = False) -> None:
        at = f"\\move({x},{y + 14},{x},{y},0,350)\\fad(300,0)" if rise else f"\\pos({x},{y})"
        self.add(f"\\an{align}{at}\\fn{font}\\fs{size}\\b{int(bold)}\\bord0\\shad0\\1c{bgr(colour)}{tags}", text, start, end)

    def save(self, path: Path) -> None:
        path.write_text(
            f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n"
            "YCbCr Matrix: TV.709\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding\n"
            f"Style: D,{SANS},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(self.lines) + "\n", encoding="utf-8")


def tree(a: Art, x: float, base: float, h: float) -> None:
    a.shape(box(x - h * 0.04, base - h * 0.1, h * 0.08, h * 0.12), "4a2c20")
    for top, bottom, half in ((0.42, 0.08, 0.36), (0.7, 0.34, 0.28), (1.0, 0.62, 0.2)):
        y1, y2, w = base - h * top, base - h * bottom, h * half
        a.shape(poly((x, y1), (x + w, y2), (x + w * 0.45, y2 + h * 0.03), (x, y2), (x - w * 0.45, y2 + h * 0.03), (x - w, y2)), "12463f")
        s = 0.42
        ys = y1 + (y2 - y1) * s
        a.shape(poly((x, y1), (x + w * s, ys), (x + w * 0.2, ys - h * 0.025), (x, ys + h * 0.03), (x - w * 0.2, ys - h * 0.025), (x - w * s, ys)), "eef5ff")


def flake(r: float) -> str:
    """A six-armed snowflake: three thin bars and small branches, as one path."""
    from math import cos, radians, sin

    def bar(x1: float, y1: float, x2: float, y2: float, w: float) -> str:
        dx, dy = x2 - x1, y2 - y1
        n = (dx * dx + dy * dy) ** 0.5
        px, py = -dy / n * w, dx / n * w
        return f"m {x1 + px:.1f} {y1 + py:.1f} l {x2 + px:.1f} {y2 + py:.1f} {x2 - px:.1f} {y2 - py:.1f} {x1 - px:.1f} {y1 - py:.1f}"

    out = []
    for deg in range(0, 360, 60):
        c, s = cos(radians(deg)), sin(radians(deg))
        out.append(bar(0, 0, c * r, s * r, r * 0.07))
        for side in (-50, 50):
            bc, bs = cos(radians(deg + side)), sin(radians(deg + side))
            out.append(bar(c * r * 0.55, s * r * 0.55, c * r * 0.55 + bc * r * 0.33, s * r * 0.55 + bs * r * 0.33, r * 0.06))
    return " ".join(out)


def snow(a: Art, seed: int, count: int = 60) -> None:
    rnd = random.Random(seed)
    ms = int(a.seconds * 1000) + 100
    for i in range(count):
        big = i % 7 == 0
        speed, r = rnd.uniform(28, 62), rnd.uniform(8, 12) if big else rnd.uniform(1.4, 3.4)
        x, y = rnd.uniform(0, W), rnd.uniform(-speed * a.seconds, 690)
        x2, y2 = x + rnd.uniform(-14, 14) * a.seconds / 3, y + speed * a.seconds
        turn = f"\\t(\\frz{rnd.choice((-1, 1)) * int(18 * a.seconds)})" if big else ""
        a.shape(flake(r) if big else oval(0, 0, r), WHITE, f"\\1a&H{rnd.randint(0x40, 0xA0):02X}&{turn}",
                at=f"\\an5\\move({x:.0f},{y:.0f},{x2:.0f},{y2:.0f},0,{ms})")


def lights(a: Art) -> None:
    span = 256
    for i in range(W // span):
        x = i * span
        a.shape(f"m {x} 0 b {x + 80} 24 {x + 176} 24 {x + span} 0 l {x + span} 3 b {x + 176} 28 {x + 80} 28 {x} 3", "1d4a3c")
    colours = ("ff5a5f", "ffd166", "4ade80", "60a5fa")
    for i in range(W // 51 + 1):
        x = 26 + i * 51.2
        t = (x % span) / span
        y, c = 4 * 18 * t * (1 - t) + 3, colours[i % 4]
        blink = "".join(f"\\t({ms},{ms + 500},\\1a&H{'A8' if (n + i) % 2 else '30'}&)" for n, ms in enumerate(range(0, int(a.seconds * 1000), 900)))
        a.shape(oval(x, y + 13, 13, 16), c, f"\\1a&H70&\\blur9{blink}")
        a.shape(box(x - 3, y, 6, 6), "1d4a3c")
        a.shape(oval(x, y + 14, 6, 9), c)
        a.shape(oval(x - 2, y + 11, 1.6, 3), WHITE, "\\1a&H50&")


def backdrop(a: Art, seed: int, trees: bool = True) -> None:
    a.shape(oval(900, 380, 420, 330), "2f6fc4", "\\1a&HA0&\\blur90")
    snow(a, seed)
    a.shape(f"m 0 712 b 260 676 560 726 800 704 b 980 688 1140 676 {W} 700 l {W} {H} 0 {H}", "93b0e0")
    if trees:
        for x, base, h in ((838, 712, 72), (884, 710, 104), (926, 708, 78), (1112, 702, 96), (1158, 700, 140), (1204, 702, 104), (1248, 704, 150)):
            tree(a, x, base, h)
    a.shape(f"m 0 738 b 200 716 420 742 640 728 b 860 716 1080 744 {W} 722 l {W} {H} 0 {H}", "eef4fd")
    lights(a)


def present(a: Art, x: float, base: float, s: float, colour: str, number: str, opens: float | None = None) -> None:
    """A present ``s`` wide standing on ``base``; its lid lifts at ``opens`` seconds."""
    h, lid = s * 0.84, s * 0.2
    top = base - h
    dark = "".join(f"{int(int(colour[i:i + 2], 16) * 0.72):02x}" for i in (0, 2, 4))
    a.shape(oval(x + s / 2, base, s * 0.56, s * 0.05), "7c9bcb", "\\1a&H60&\\blur4")
    if opens is not None:
        a.shape(oval(x + s / 2, top, s * 0.62, s * 0.4), "ffe9a8", "\\1a&H50&\\blur28\\fad(350,0)", start=opens)
    a.shape(box(x, top, s, h, 5), colour)
    a.shape(box(x, top, s, lid * 0.55), dark)
    a.shape(box(x + s * 0.2, top, s * 0.16, h), "f2b84b")
    a.shape(box(x + s * 0.2, top, s * 0.04, h), "ffdc8a")
    a.text(x + s * 0.68, top + h * 0.57, number, int(s * 0.62), align=5)
    # The lid, bow and snow move together: each is drawn around (0, 0), the middle of the lid's lower edge.
    px, py = x + s / 2, top + lid * 0.2
    if opens is None:
        at, turn = f"\\pos({px:.0f},{py:.0f})", ""
    else:
        ms = int(opens * 1000)
        at = f"\\move({px:.0f},{py:.0f},{px + s * 0.03:.0f},{py - s * 0.2:.0f},{ms},{ms + 380})"
        turn = f"\\org({px:.0f},{py:.0f})\\t({ms},{ms + 380},0.6,\\frz7)"
    w = s * 1.1
    for path, c in (
        (box(-w / 2, -lid, w, lid, 5), colour),
        (box(-w / 2, -lid * 0.18, w, lid * 0.18), dark),
        (box(-w / 2 + s * 0.245, -lid, s * 0.17, lid), "f2b84b"),
        (f"m {-w / 2 - 2:.0f} {-lid:.0f} b {-w / 3:.0f} {-lid * 1.55:.0f} {w / 3:.0f} {-lid * 1.55:.0f} {w / 2 + 2:.0f} {-lid:.0f} "
         f"b {w * 0.4:.0f} {-lid * 0.6:.0f} {w * 0.3:.0f} {-lid * 0.95:.0f} {w * 0.16:.0f} {-lid * 0.8:.0f} "
         f"b 0 {-lid * 0.6:.0f} {-w * 0.1:.0f} {-lid * 0.98:.0f} {-w * 0.22:.0f} {-lid * 0.78:.0f} "
         f"b {-w * 0.34:.0f} {-lid * 0.62:.0f} {-w * 0.42:.0f} {-lid * 0.8:.0f} {-w / 2 - 2:.0f} {-lid:.0f}", "f6faff"),
        (oval(-s * 0.33, -lid * 1.7, s * 0.13, s * 0.075), "f2b84b"),
        (oval(-s * 0.11, -lid * 1.7, s * 0.13, s * 0.075), "f2b84b"),
        (oval(-s * 0.33, -lid * 1.7, s * 0.07, s * 0.035), "b97f1c"),
        (oval(-s * 0.11, -lid * 1.7, s * 0.07, s * 0.035), "b97f1c"),
        (oval(-s * 0.22, -lid * 1.6, s * 0.05), "ffdc8a"),
    ):
        a.shape(path, c, turn, at=at)


# ------------------------------------------------------------------ the parts


def opening(a: Art) -> None:
    backdrop(a, 1)
    a.text(82, 116, "OUR CHRISTMAS RELEASE", 26, GOLD, tags="\\fsp5")
    a.text(78, 150, "WorkStation 0.9.6", 88)
    a.text(82, 268, "Four presents to unwrap", 40, "d6e4fb", bold=False)
    a.text(82, 364, "NEW IN SETTINGS", 24, GOLD, tags="\\fsp4", start=0.3, rise=True)
    a.text(82, 405, "Choose ChatGPT or GitHub Copilot", 42, start=0.45, rise=True)
    for i, (colour, _, _, label) in enumerate(PRESENTS):
        x = 84 + i * 186
        present(a, x, 736, 132, colour, str(i + 1))
        a.text(x + 66, 768, label, 23, NAVY, align=5)
    a.text(1240, 768, "Recorded with fictional demo data", 20, NAVY, bold=False, align=6)


def chapter(a: Art, n: int) -> None:
    colour, title, sub, _ = PRESENTS[n]
    backdrop(a, 10 + n)
    present(a, 110, 744, 300, colour, str(n + 1), opens=0.85)
    a.text(500, 262, title, 78)
    a.text(504, 478, sub, 30, "d6e4fb", bold=False)


def teams(a: Art) -> None:
    backdrop(a, 20, trees=False)
    a.text(W / 2, 128, "WorkStation loads your Teams chat list", 44, align=5)
    a.text(W / 2, 186, "A brief gateway timeout no longer marks Teams as out of date", 27, "d6e4fb", bold=False, align=5)
    cards = (("Load the list", "WorkStation asks", BLUE, 0.4), ("Timed out", "No reply in time", "e0912a", 1.4),
             ("Try once more", "The list only", "18a999", 2.6), ("Sync carries on", "Chats come in", GREEN, 3.8))
    w, gap, y, h = 256, 36, 288, 236
    x0 = (W - 4 * w - 3 * gap) / 2
    for i, (title, sub, colour, t) in enumerate(cards):
        x, cx = x0 + i * (w + gap), x0 + i * (w + gap) + w / 2
        fade = "\\fad(300,0)"
        a.shape(box(x - 3, y - 3, w + 6, h + 6, 18), colour, fade, start=t)
        a.shape(box(x, y, w, h, 16), "0c1730", fade, start=t)
        a.shape(f"m {x - 6:.0f} {y + 4} b {x + 40:.0f} {y - 22} {x + 200:.0f} {y - 20} {x + w + 6:.0f} {y + 4} "
                f"b {x + 220:.0f} {y + 18} {x + 190:.0f} {y + 2} {x + 150:.0f} {y + 10} b {x + 100:.0f} {y + 18} {x + 60:.0f} {y} {x - 6:.0f} {y + 4}", "f2f7ff", fade, start=t)
        a.shape(oval(cx, y + 84, 42), colour, fade, start=t)
        c = y + 84
        icon = (
            " ".join(box(cx - 18, c - 16 + k * 13, 36, 6, 3) for k in range(3)),
            box(cx - 3, c - 22, 6, 25, 3) + " " + box(cx - 3, c - 3, 21, 6, 3),
            "",
            poly((cx - 20, c), (cx - 14, c - 6), (cx - 5, c + 4), (cx + 15, c - 16), (cx + 21, c - 10), (cx - 5, c + 16)),
        )[i]
        if icon:
            a.shape(icon, WHITE, fade, start=t)
        else:
            a.shape(oval(cx, c, 21), WHITE, fade, start=t)
            a.shape(oval(cx, c, 15), colour, fade, start=t)
            a.shape(box(cx + 2, c - 26, 26, 20), colour, fade, start=t)
            a.shape(poly((cx, c - 29), (cx + 15, c - 18), (cx, c - 7)), WHITE, fade, start=t)
        a.text(cx, y + 158, title, 31, align=5, tags=fade, start=t)
        a.text(cx, y + 197, sub, 24, "bfd0ec", bold=False, align=5, tags=fade, start=t)
        if i:
            a.shape(poly((x - 26, y + 108), (x - 10, y + 120), (x - 26, y + 132)), WHITE, fade, start=t)
    a.text(W / 2, 612, "It only reads the list again. No message is sent twice.", 32, GOLD, align=5, start=4.6, rise=True)


def extras(a: Art) -> None:
    backdrop(a, 30)
    a.text(82, 116, "TUCKED IN THE STOCKING", 26, GOLD, tags="\\fsp5")
    for i, (title, sub) in enumerate((
        ("Interests and Edge profiles are kept", "Adding one in Settings no longer replaces the others"),
        ("Run now can be pressed again", "Even if it failed the first time"),
        ("Lists load once", "Not twice after you change something"),
    )):
        y, t = 190 + i * 140, 0.25 + i * 0.45
        colour = (RED, GREEN, BLUE)[i]
        a.shape(box(114, y - 4, 16, 12, 3), "f2b84b", "\\fad(300,0)", start=t)
        a.shape(oval(122, y + 38, 32), colour, "\\fad(300,0)", start=t)
        a.shape(oval(111, y + 26, 7, 9), WHITE, "\\1a&H70&\\fad(300,0)", start=t)
        a.text(182, y - 6, title, 42, start=t, rise=True)
        a.text(184, y + 54, sub, 28, "d6e4fb", bold=False, start=t, rise=True)


def ending(a: Art) -> None:
    backdrop(a, 40)
    a.text(76, 250, "Merry Christmas!", 104, GOLD, bold=False, font=SCRIPT, tags="\\fad(250,0)", start=0.1)
    a.text(84, 400, "Enjoy WorkStation 0.9.6", 42, start=0.6, rise=True)
    a.text(84, 464, "The full list of changes is on the About page", 28, "d6e4fb", bold=False, start=0.9, rise=True)
    for i, (colour, *_) in enumerate(PRESENTS):
        present(a, 88 + i * 112, 716 if i % 2 else 724, 78, colour, str(i + 1))


def build(ff: Callable[..., None], tmp: Path, out: Path, dist: Path, clips: Path | None = None) -> tuple[Path, Path]:
    """Make both files, with ``ff`` running ffmpeg; returns the WebM and the MP4."""
    src = {}
    for name, url in CLIPS.items():
        src[name] = (clips or tmp) / f"{name}.mp4"
        if not clips:
            print(f"  downloading {name}")
            urllib.request.urlretrieve(url, src[name])
        if hashlib.sha256(src[name].read_bytes()).hexdigest() != SHA256[name]:
            sys.exit(f"{src[name]} isn't the clip this video was made from")

    parts: list[tuple[Path, float, str]] = []  # file, seconds, how it comes in

    def intermediate(name: str) -> tuple[Path, list[str]]:
        path = tmp / f"{len(parts):02d}-{name}.mp4"
        return path, ["-an", "-r", str(FPS), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", "12",
                      "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(path)]

    def escaped(path: Path) -> str:
        return str(path).replace("\\", "/").replace(":", "\\:")

    def card(name: str, seconds: float, draw: Callable[[Art], None], mascot: tuple[float, int, int, int] | None = None) -> None:
        """A drawn part. ``mascot`` is where to put WorkStation's conductor, cut from the Topics clip: from, x, y, size."""
        a = Art(seconds)
        draw(a)
        ass = tmp / f"{name}.ass"
        a.save(ass)
        path, enc = intermediate(name)
        sky = f"gradients=s={W}x{H}:r={FPS}:d={seconds}:n=2:c0=0x0a1c3e:c1=0x1f4f94:x0=0:y0=0:x1=0:y1={H - 1}:speed=0.00001"
        graph = f"[0:v]format=yuv444p,ass='{escaped(ass)}'"
        inputs = ["-f", "lavfi", "-i", sky]
        if mascot:
            at, x, y, size = mascot
            inputs += ["-ss", str(at), "-t", str(seconds), "-i", str(src["topics"])]
            graph += (f"[s];[1:v]fps={FPS},crop=384:384:1278:328,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)'"
                      f":a='255*clip(191-hypot(X-191.5,Y-191.5),0,1)',scale={size}:{size}:flags=lanczos[m];"
                      f"[s][m]overlay={x}:{y}:eof_action=repeat")
        ff(*inputs, "-filter_complex", graph + ",format=yuv420p[v]", "-map", "[v]", "-t", str(seconds), *enc)
        parts.append((path, seconds, "fade"))

    def scene(name: str, start: float, end: float, kind: str, caption: str, wipe: bool) -> None:
        a = Art(end - start)
        a.shape(box(0, 720, W, 80), SNOW)
        if kind == "both":
            a.shape(box(754, 60, 180, 34), TEAL)
            a.text(757, 77, "WorkStation 0.9.6", 26, "0b1f2a", align=4, tags="\\b600")
        elif kind == "now":
            a.shape(box(149, 27, 144, 30), TEAL)
            a.text(151, 41, "WorkStation 0.9.6", 20, "0b1f2a", align=4, tags="\\b600")
        x = W / 2
        if kind != "both":
            chip, colour, cw = ("BEFORE", AMBER, 118) if kind == "before" else ("NOW", TEAL, 84)
            a.shape(box(72, 738, cw, 40, 9), colour)
            a.text(72 + cw / 2, 757, chip, 25, "0b1f2a", align=5)
            x = 72 + cw + 18
        a.text(x, 756, caption, 32, NAVY, align=5 if kind == "both" else 4)
        ass = tmp / f"scene{len(parts)}.ass"
        a.save(ass)
        path, enc = intermediate(name)
        ff("-ss", str(start), "-t", str(end - start), "-i", str(src[name]), "-vf",
           f"fps={FPS},scale={W}:720:flags=lanczos,pad={W}:{H}:0:0:0x{SNOW},format=yuv444p,ass='{escaped(ass)}',setsar=1,format=yuv420p", *enc)
        parts.append((path, end - start, "wiperight" if wipe else "fade"))

    card("opening", 4.6, opening, mascot=(0.4, 880, 190, 330))
    for n in range(3):
        card(f"present{n + 1}", 2.5, lambda a, n=n: chapter(a, n))
        previous = ""
        for name, start, end, kind, caption in SCENES[n]:
            scene(name, start, end, kind, caption, wipe=(previous, kind) == ("before", "now"))
            previous = kind
    card("present4", 2.5, lambda a: chapter(a, 3))
    card("teams", 8.2, teams)
    card("extras", 5.4, extras)
    card("ending", 5.0, ending, mascot=(25.5, 880, 190, 330))

    inputs = [a for path, *_ in parts for a in ("-i", str(path))]
    graph, last, length = [f"[{i}:v]setpts=PTS-STARTPTS,fps={FPS},settb=1/{FPS}[p{i}]" for i in range(len(parts))], "p0", parts[0][1]
    for i, (_, seconds, how) in enumerate(parts[1:], 1):
        graph.append(f"[{last}][p{i}]xfade=transition={how}:duration={FADE}:offset={length - FADE:.3f}[x{i}]")
        last, length = f"x{i}", length + seconds - FADE
    graph.append(f"[{last}]format=yuv420p[v]")
    master = tmp / "master.mkv"
    colours = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    ff(*inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-r", str(FPS), "-c:v", "libx264", "-preset", "fast", "-crf", "10", *colours, str(master))

    webm, mp4 = out / "0.9.6.webm", dist / "whats-new-0.9.6.mp4"
    webm.parent.mkdir(parents=True, exist_ok=True)
    mp4.parent.mkdir(parents=True, exist_ok=True)
    # Two passes at a set rate, so falling snow can't push the app's file past 4 MB.
    vp9 = ["-an", "-c:v", "libvpx-vp9", "-b:v", f"{int(3_550_000 * 8 / length / 1000)}k", "-row-mt", "1", "-g", "240", "-deadline", "good", *colours]
    log = ["-passlogfile", str(tmp / "vp9")]
    ff("-i", str(master), *vp9, "-cpu-used", "4", "-pass", "1", *log, "-f", "null", "-")
    silent_webm, silent_mp4 = tmp / "silent.webm", tmp / "silent.mp4"
    ff("-i", str(master), *vp9, "-cpu-used", "2", "-auto-alt-ref", "1", "-lag-in-frames", "25", "-pass", "2", *log, str(silent_webm))
    ff("-i", str(master), "-an", "-c:v", "libx264", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k", "-preset", "slow",
       "-pix_fmt", "yuv420p", *colours, str(silent_mp4))

    mix = sound.make(ff, tmp, src)
    sound.add(ff, silent_webm, mix, webm)
    sound.add(ff, silent_mp4, mix, mp4)
    if webm.stat().st_size >= APP_LIMIT:
        sys.exit(f"{webm} is {webm.stat().st_size} bytes: it has to stay under {APP_LIMIT}")
    return webm, mp4
