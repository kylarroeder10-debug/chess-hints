#!/usr/bin/env python3
"""
Draw the app icon: a white knight on a near-black rounded tile, matching the
store's black-and-white look. Writes _app/chesshints.ico. The build runs this
if the icon isn't already there, so the icon never has to be stored in the repo.
"""
import os

from PIL import Image, ImageDraw, ImageFont

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_app")
TARGET = os.path.join(APP, "chesshints.ico")


def _font(size):
    for path in (
        r"C:\Windows\Fonts\seguisym.ttf",          # Segoe UI Symbol (Windows)
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    ):
        try:
            f = ImageFont.truetype(path, size)
            if f.getbbox("\u265E")[2] > 0:          # has the chess-knight glyph
                return f
        except Exception:
            pass
    return None


def main():
    sizes = [256, 128, 64, 48, 32, 16]
    imgs = []
    for s in sizes:
        im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pad = max(1, s // 16)
        d.rounded_rectangle([pad, pad, s - pad, s - pad], radius=s // 5, fill=(11, 11, 11, 255))
        f = _font(int(s * 0.72))
        if f:
            bb = d.textbbox((0, 0), "\u265E", font=f)
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            d.text(((s - w) / 2 - bb[0], (s - h) / 2 - bb[1]), "\u265E", font=f, fill=(244, 244, 242, 255))
        else:
            d.ellipse([s * 0.3, s * 0.3, s * 0.7, s * 0.7], fill=(244, 244, 242, 255))
        imgs.append(im)
    imgs[0].save(TARGET, sizes=[(s, s) for s in sizes], append_images=imgs[1:])
    print("Wrote", TARGET)


if __name__ == "__main__":
    main()
