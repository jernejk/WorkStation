"""The WorkStation logo (frontend/public/app-logo.svg: the conductor) drawn with Pillow, for the tray, the program icon and
the Edge extension's icons. Keep the two in step."""

from PIL import Image, ImageChops, ImageDraw

TOP, BOTTOM = (0x5C, 0x8B, 0xF8), (0x26, 0x47, 0xB4)
GOLD, WHITE, VISOR, CAP, BRIM, EYES = (0xEA, 0xA9, 0x2E), (0xF7, 0xF8, 0xFC), (0x0A, 0x11, 0x20), (0x14, 0x1C, 0x33), (0x05, 0x09, 0x0F), (0x62, 0xD2, 0xFF)


def _quad(p0, p1, p2, n=24):
    """Points along a quadratic Bézier curve (as SVG's Q)."""
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]


def logo(size: int = 64) -> Image.Image:
    s = 1024  # drawn large, then scaled down for smooth edges
    k = s / 64

    def pt(x, y):
        return (x * k, y * k)

    def box(x1, y1, x2, y2):
        return (x1 * k, y1 * k, x2 * k, y2 * k)

    # Blue disc, top-left to bottom-right gradient.
    v = Image.linear_gradient("L").resize((s, s))
    mask = ImageChops.add(v, v.transpose(Image.Transpose.ROTATE_90), scale=2)
    img = Image.composite(Image.new("RGB", (s, s), BOTTOM), Image.new("RGB", (s, s), TOP), mask).convert("RGBA")
    disc = Image.new("L", (s, s), 0)
    ImageDraw.Draw(disc).ellipse(box(0.6, 0.6, 63.4, 63.4), fill=255)
    img.putalpha(disc)

    d = ImageDraw.Draw(img)
    d.ellipse(box(0.6, 0.6, 63.4, 63.4), outline=GOLD, width=round(3.6 * k))  # the gold ring

    d.rounded_rectangle(box(11.5, 36, 16, 46), radius=2.2 * k, fill=GOLD)  # ears
    d.rounded_rectangle(box(48, 36, 52.5, 46), radius=2.2 * k, fill=GOLD)
    d.rounded_rectangle(box(14.5, 25.5, 49.5, 54), radius=11 * k, fill=WHITE)  # head
    d.rounded_rectangle(box(18.5, 32, 45.5, 49), radius=7.5 * k, fill=VISOR)  # visor

    w = round(2.7 * k)  # smiling eyes, round-ended
    for x0 in (23, 34.2):
        arc = [pt(x, y) for x, y in _quad((x0, 43.2), (x0 + 3.4, 38.2), (x0 + 6.8, 43.2))]
        d.line(arc, fill=EYES, width=w, joint="curve")
        for x, y in (arc[0], arc[-1]):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=EYES)

    crown = _quad((7.5, 19.5), (32, 1.5), (56.5, 19.5)) + [(52, 23.5), (12, 23.5)]  # cap
    d.polygon([pt(x, y) for x, y in crown], fill=CAP)
    d.rounded_rectangle(box(12, 22.5, 52, 26.8), radius=1 * k, fill=GOLD)  # band
    peak = [(15, 26.6), (49, 26.6)] + _quad((49, 26.6), (45.5, 32.6), (32, 32.6))[1:] + _quad((32, 32.6), (18.5, 32.6), (15, 26.6))[1:]
    d.polygon([pt(x, y) for x, y in peak], fill=BRIM)  # peak
    d.ellipse(box(28, 10.6, 36, 18.6), fill=GOLD)  # badge
    d.ellipse(box(29.8, 12.4, 34.2, 16.8), fill=CAP)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def save_ico(path: str) -> None:
    logo(256).save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    import sys

    save_ico(sys.argv[1])
