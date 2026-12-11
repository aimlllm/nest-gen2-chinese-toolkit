"""Render a local typography specimen. This is not a device screenshot."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def preview(overlay, output):
    fonts = overlay / "nestlabs/share/fonts"
    regular = lambda size: ImageFont.truetype(str(fonts / "AkkuratNest-Regular.ttf"), size)
    bold = lambda size: ImageFont.truetype(str(fonts / "AkkuratNest-Bold.ttf"), size)
    im = Image.new("RGB", (1000, 938), "#f1f5f9")
    draw = ImageDraw.Draw(im)
    draw.text((48, 32), "NEST GEN 2 / FONT PROBE", font=bold(28), fill="#0f172a")
    draw.text((48, 80), "Offline specimen - device display untested", font=regular(22), fill="#475569")
    examples = [("MODE", "供暖  制冷  关闭"), ("SETTINGS", "设置  风机  语言"),
                ("PAIRING", "手机遥控  获取配对码"), ("FORMAT", "剩余 15 分钟"),
                ("ICONS + DIGITS", "\ue011 取消    72°F / 22°C"),
                ("LOCALE + DATE", "简体中文  星期四  下午")]
    for i, (label, text) in enumerate(examples):
        y = 145 + i * 118
        draw.rounded_rectangle((32, y, 968, y + 100), radius=12, fill="white")
        draw.text((52, y + 12), label, font=regular(16), fill="#64748b")
        draw.text((52, y + 41), text, font=bold(34), fill="#0f172a")
    draw.text((48, 884), "Original Latin glyphs + Nest icons retained. Chinese glyphs appended.", font=regular(18), fill="#475569")
    output.parent.mkdir(parents=True, exist_ok=True)
    im.save(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overlay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    preview(args.overlay, args.output)
