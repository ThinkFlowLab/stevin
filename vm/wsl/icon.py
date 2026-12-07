"""Stevin's icon, vm/wsl/stevin.ico: an integral, the limit of a sum, and the green check of a `proved` mark (the page's
`--proved`, client/style.css) on the page's paper. Sizes 48 to 256 draw all three; 16 to 32 the integral and the check
alone, which is what stays legible there. The glyphs are Latin Modern Math's and Latin Modern Roman's (GUST Font
License, which allows their use in an image), from TeX Live; the .ico is committed, so only a change to the icon runs
this: `uv run python vm/wsl/icon.py`."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LM = Path("/usr/share/texmf/fonts/opentype/public")
MATH, ROMAN = LM / "lm-math/latinmodern-math.otf", LM / "lm/lmroman10-regular.otf"
GREEN, INK, PAPER = (21, 122, 82), (28, 32, 40), (250, 248, 242)
S = 1024                                   # drawn at 1024 and reduced, for smooth edges
OUT = Path(__file__).with_name("stevin.ico")


def check(d: ImageDraw.ImageDraw, box, w: int) -> None:
    x0, y0, x1, y1 = box
    pts = [(x0, y0 + (y1 - y0) * .55), (x0 + (x1 - x0) * .38, y1), (x1, y0)]
    d.line(pts, fill=GREEN, width=w, joint="curve")
    for x, y in (pts[0], pts[2]):
        d.ellipse((x - w // 2, y - w // 2, x + w // 2, y + w // 2), fill=GREEN)


def draw(small: bool) -> Image.Image:
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((24, 24, S - 24, S - 24), radius=180, fill=PAPER, outline=GREEN, width=28)
    if small:
        d.text((270, 500), "∫", font=ImageFont.truetype(str(MATH), 760), fill=INK, anchor="mm")
        check(d, (450, 380, 860, 740), 140)
    else:
        d.text((290, 500), "∫", font=ImageFont.truetype(str(MATH), 600), fill=INK, anchor="mm")
        d.text((650, 230), "lim", font=ImageFont.truetype(str(ROMAN), 130), fill=INK, anchor="mm")
        d.text((650, 410), "∑", font=ImageFont.truetype(str(MATH), 250), fill=INK, anchor="mm")
        check(d, (500, 610, 870, 840), 100)
    return im


def main() -> int:
    if not MATH.exists() or not ROMAN.exists():
        print(f"icon: needs TeX Live's Latin Modern fonts under {LM} (texlive-fonts-extra, fonts-lmodern)")
        return 1
    big, small = draw(False), draw(True)
    sizes = [256, 64, 48, 32, 24, 16]
    images = [(big if n >= 48 else small).resize((n, n), Image.LANCZOS) for n in sizes]
    images[0].save(OUT, format="ICO", sizes=[(n, n) for n in sizes], append_images=images[1:])
    print(f"icon: {OUT} ({OUT.stat().st_size} bytes, {', '.join(map(str, sizes))} px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
