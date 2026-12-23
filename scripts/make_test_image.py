"""Draw the two synthetic vision test images, each with known contents.

    python3 -B scripts/make_test_image.py out_dir

chart.png   bar chart: title "Quarterly Sales (units)", Q1=12 Q2=30 Q3=21 Q4=45 (highest Q4),
            one red circle at the top right
shapes.png  3 red squares, 4 blue circles, 2 green triangles and the text "ORDER 4821"
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BARS = {"Q1": 12, "Q2": 30, "Q3": 21, "Q4": 45}
BAR_COLORS = ["#3b6fb6", "#4c9f70", "#d9a441", "#8a5ab8"]


def chart(out: Path) -> None:
    width, height, base_y, scale = 800, 500, 430, 7
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    big = ImageFont.load_default(size=30)
    small = ImageFont.load_default(size=24)

    draw.text((40, 25), "Quarterly Sales (units)", fill="black", font=big)
    draw.ellipse((700, 20, 760, 80), fill="red")
    draw.line((40, base_y, 760, base_y), fill="black", width=3)

    for i, ((label, value), color) in enumerate(
        zip(BARS.items(), BAR_COLORS, strict=True)
    ):
        x0 = 90 + i * 170
        top = base_y - value * scale
        draw.rectangle((x0, top, x0 + 110, base_y), fill=color)
        draw.text((x0 + 30, top - 34), str(value), fill="black", font=small)
        draw.text((x0 + 35, base_y + 10), label, fill="black", font=small)

    img.save(out)


def shapes(out: Path) -> None:
    img = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(img)
    big = ImageFont.load_default(size=36)
    draw.text((40, 25), "ORDER 4821", fill="black", font=big)
    for i in range(3):
        x = 60 + i * 120
        draw.rectangle((x, 110, x + 80, 190), fill="red")
    for i in range(4):
        x = 60 + i * 120
        draw.ellipse((x, 240, x + 80, 320), fill="blue")
    for i in range(2):
        x = 60 + i * 120
        draw.polygon([(x, 440), (x + 80, 440), (x + 40, 365)], fill="green")
    img.save(out)


def main(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    chart(out_dir / "chart.png")
    shapes(out_dir / "shapes.png")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
