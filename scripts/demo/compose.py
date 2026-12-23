"""A version's feature video made from clips that come with contributions, rather than recorded here (#204).

record.py records a version's scenes from the demo world. When the new features were contributed with their own short
videos (in their pull requests), this joins those instead: a title card, each clip (letterboxed to the app's 1280x800,
with the pull request number in its corner covered, since it's the contributor's fork's numbering), and a closing card.
It writes the same two files as record.py:

    .venv\\Scripts\\python.exe scripts\\demo\\compose.py 0.9.6

frontend/public/whats-new/<version>.webm (the app's) and desktop/dist/whats-new-<version>.mp4 (for the release notes;
not committed). The clips are downloaded from their pinned addresses (VIDEOS). Needs ffmpeg.

The Christmas video for 0.9.6 uses its own artwork and cuts. See compose_0_9_6.py for the fonts and clips.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

if __package__:
    from . import compose_0_9_6
else:
    import compose_0_9_6

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend" / "public" / "whats-new"
W, H, FPS = 1280, 800, 25
BG = "0x0f172a"
BOLD, REGULAR = "C\\:/Windows/Fonts/segoeuib.ttf", "C\\:/Windows/Fonts/segoeui.ttf"

# Areas to cover in a 1920x1080 clip: the "ISSUE n / PR n" label of the light explainers and the "PR n" of the dark ones.
COVER = {"light": (1476, 54, 380, 42, "0xf4f5fa"), "dark": (624, 80, 112, 34, "0x11223c")}

JK = "https://raw.githubusercontent.com/jernejk/WorkStation"
VIDEOS = {
    "0.9.6": {"build": compose_0_9_6.build},
    "0.9.5": {
        "intro": ("What's new in WorkStation 0.9.5", "Improvements from Jernej Kavka"),
        "clips": [
            (f"{JK}/c73719610ce7e398720edc427b2165af73efff14/pr-31.mp4", "light"),  # Needs you on Today (GH#32)
            (f"{JK}/c73719610ce7e398720edc427b2165af73efff14/pr-32.mp4", "light"),  # Page loading (GH#33)
            (f"{JK}/c73719610ce7e398720edc427b2165af73efff14/pr-29.mp4", "dark"),   # Email drafts (GH#30)
            (f"{JK}/c73719610ce7e398720edc427b2165af73efff14/pr-30.mp4", "dark"),   # Start in Copilot (GH#31)
            (f"{JK}/c73719610ce7e398720edc427b2165af73efff14/pr-28.mp4", "light"),  # History retries (GH#29)
        ],
        "credit": "Contributed by Jernej Kavka",
        "outro": ("That's 0.9.5", "Thanks to Jernej Kavka. Everything else is in the full list of changes."),
    },
}


def ff(*args: str) -> None:
    subprocess.run([shutil.which("ffmpeg") or sys.exit("ffmpeg isn't installed: winget install Gyan.FFmpeg"),
                    "-loglevel", "error", "-y", *args], check=True)


def text_file(tmp: Path, name: str, text: str) -> str:
    p = tmp / f"{name}.txt"
    p.write_text(text, encoding="utf-8")
    return str(p).replace("\\", "/").replace(":", "\\:")


def card(tmp: Path, name: str, title: str, sub: str, seconds: float) -> Path:
    """A title card in the app's colours, fading in and out."""
    out = tmp / f"{name}.mp4"
    t, s = text_file(tmp, f"{name}-t", title), text_file(tmp, f"{name}-s", sub)
    fade = f"fade=t=in:st=0:d=0.4,fade=t=out:st={seconds - 0.4}:d=0.4"
    vf = (f"drawtext=fontfile='{BOLD}':textfile='{t}':fontsize=54:fontcolor=white:x=(w-text_w)/2:y=h/2-70,"
          f"drawtext=fontfile='{REGULAR}':textfile='{s}':fontsize=28:fontcolor=0xcbd5e1:x=(w-text_w)/2:y=h/2+10,{fade}")
    ff("-f", "lavfi", "-i", f"color=c={BG}:s={W}x{H}:r={FPS}:d={seconds}", "-vf", vf, "-pix_fmt", "yuv420p",
       "-c:v", "libx264", "-crf", "18", str(out))
    return out


def clip(tmp: Path, i: int, src: Path, cover: str, credit: str) -> Path:
    """One contributed clip: its label covered, scaled into 1280x800, with a credit under it."""
    out = tmp / f"clip{i}.mp4"
    x, y, w, h, colour = COVER[cover]
    c = text_file(tmp, f"credit{i}", credit)
    vf = (f"format=rgb24,drawbox=x={x}:y={y}:w={w}:h={h}:color={colour}:t=fill,scale={W}:720:flags=lanczos,"
          f"pad={W}:{H}:0:20:{BG},"
          f"drawtext=fontfile='{REGULAR}':textfile='{c}':fontsize=18:fontcolor=0x94a3b8:x=w-text_w-24:y=h-30,"
          f"fps={FPS},setsar=1,fade=t=in:st=0:d=0.3")
    ff("-i", str(src), "-an", "-vf", vf, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "18", str(out))
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Join contributed clips into a version's feature video.")
    p.add_argument("version", choices=sorted(VIDEOS))
    p.add_argument("--clips", type=Path, help="0.9.6 only: a folder with the clips already downloaded")
    args = p.parse_args()
    version = args.version
    v = VIDEOS[version]
    if args.clips is not None and "build" not in v:
        p.error(f"--clips is not supported for {version}")
    tmp = Path(tempfile.mkdtemp(prefix="ws-compose-"))
    try:
        if "build" in v:
            for made in v["build"](ff, tmp, OUT, ROOT / "desktop" / "dist", args.clips):
                print(f"  {made.relative_to(ROOT)}  {made.stat().st_size // 1024} KB")
            return
        parts = [card(tmp, "intro", *v["intro"], 3.5)]
        for i, (url, cover) in enumerate(v["clips"]):
            src = tmp / f"src{i}.mp4"
            print(f"  {url.rsplit('/', 1)[-1]}")
            urllib.request.urlretrieve(url, src)
            parts.append(clip(tmp, i, src, cover, v["credit"]))
        parts.append(card(tmp, "outro", *v["outro"], 4))
        inputs = [a for part in parts for a in ("-i", str(part))]
        joined = "".join(f"[{i}:v]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[v]"
        webm, mp4 = OUT / f"{version}.webm", ROOT / "desktop" / "dist" / f"whats-new-{version}.mp4"
        webm.parent.mkdir(parents=True, exist_ok=True)
        mp4.parent.mkdir(parents=True, exist_ok=True)
        ff(*inputs, "-filter_complex", joined, "-map", "[v]", "-an", "-r", str(FPS), "-c:v", "libvpx-vp9", "-b:v", "0",
           "-crf", "38", "-row-mt", "1", "-deadline", "good", "-cpu-used", "2", str(webm))
        ff(*inputs, "-filter_complex", joined, "-map", "[v]", "-an", "-r", str(FPS), "-c:v", "libx264", "-crf", "23",
           "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4))
        print(f"  {webm.relative_to(ROOT)}  {webm.stat().st_size // 1024} KB")
        print(f"  {mp4.relative_to(ROOT)}  {mp4.stat().st_size // 1024} KB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
