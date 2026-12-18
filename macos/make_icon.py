"""Draws the app icon (same design as web/icon.svg) and writes macos/AppIcon.icns.
Needs Pillow, but only to regenerate the icon: AppIcon.icns is committed, so building the app does not need it.

    python3 macos/make_icon.py
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ACCENT = (180, 70, 43, 255)


def draw(size):
    s = size / 64.0
    big = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))  # 4x 超采样，缩小后边缘更平滑
    k = s * 4
    d = ImageDraw.Draw(big)
    R = lambda x0, y0, x1, y1: [x0 * k, y0 * k, x1 * k, y1 * k]  # noqa: E731
    # macOS 图标网格：内容约占 80%，留出边距
    d.rounded_rectangle(R(6, 6, 58, 58), radius=12 * k, fill=ACCENT)
    back = Image.new("RGBA", big.size, (0, 0, 0, 0))
    ImageDraw.Draw(back).rounded_rectangle(R(19, 15, 43, 47), radius=3 * k, fill=(243, 217, 207, 255))
    back = back.rotate(8, center=(31 * k, 31 * k), resample=Image.BICUBIC)
    big.alpha_composite(back)
    d = ImageDraw.Draw(big)
    d.rounded_rectangle(R(22, 16, 46, 48), radius=3 * k, fill=(255, 255, 255, 255))
    d.rounded_rectangle(R(26, 22, 42, 25), radius=1.5 * k, fill=ACCENT)
    for y, w in ((29, 16), (34, 16), (39, 10)):
        d.rounded_rectangle(R(26, y, 26 + w, y + 2.2), radius=1.1 * k, fill=(201, 196, 189, 255))
    d.ellipse(R(36.5, 37.5, 49.5, 50.5), outline=(29, 29, 31, 255), width=int(2.6 * k))
    d.line(R(47, 48, 52, 53), fill=(29, 29, 31, 255), width=int(3.2 * k))
    return big.resize((size, size), Image.LANCZOS)


def main():
    out = HERE / "AppIcon.icns"
    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "AppIcon.iconset"
            iconset.mkdir()
            for base in (16, 32, 128, 256, 512):
                draw(base).save(iconset / f"icon_{base}x{base}.png")
                draw(base * 2).save(iconset / f"icon_{base}x{base}@2x.png")
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    else:
        draw(1024).save(out, sizes=[(16, 16), (32, 32), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    print("wrote", out)


if __name__ == "__main__":
    main()
