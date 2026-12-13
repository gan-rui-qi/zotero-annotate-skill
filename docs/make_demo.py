#!/usr/bin/env python3
"""Render a demo GIF from an annotation plan and a PDF.

Frames are drawn from the same geometry the writer uses, so the animation shows
where highlights actually land -- it is a rendering, not a screen recording.

    python docs/make_demo.py --pdf paper.pdf --plan plan.json --out docs/demo.gif
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import zotero_annotate as za  # noqa: E402

W, H = 1120, 630
M = 48
CARD_H = 392
CARD_Y = 104
CAPTION_Y = 528

BG_TOP = (14, 16, 21)
BG_BOTTOM = (23, 27, 36)
CARD = (250, 250, 248)
INK = (238, 240, 245)
MUTED = (142, 150, 164)
ACCENT = (122, 162, 255)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = FONT_CANDIDATES + [r"C:\Windows\Fonts\msyhbd.ttc"]
    if bold:
        candidates = [r"C:\Windows\Fonts\msyhbd.ttc"] + candidates
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def vertical_gradient(width: int, height: int) -> Image.Image:
    strip = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / max(1, height - 1)
        strip.putpixel((0, y), tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3)))
    return strip.resize((width, height))


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius, fill=255)
    return mask


def drop_shadow(size: tuple[int, int], radius: int, spread: int = 26, alpha: int = 110) -> Image.Image:
    layer = Image.new("RGBA", (size[0] + spread * 2, size[1] + spread * 2), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(
        [spread, spread, spread + size[0], spread + size[1]], radius, fill=(0, 0, 0, alpha)
    )
    return layer.filter(ImageFilter.GaussianBlur(spread / 2.2))


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, current = [], ""
    for char in text:
        trial = current + char
        if draw.textlength(trial, font=font) > width and current:
            lines.append(current)
            current = char
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def header(draw: ImageDraw.ImageDraw, subtitle: str) -> None:
    draw.ellipse([M, 46, M + 10, 56], fill=ACCENT)
    draw.text((M + 20, 40), "zotero-annotate", font=load_font(19, bold=True), fill=INK)
    draw.text((W - M - draw.textlength(subtitle, font=load_font(14)), 44), subtitle,
              font=load_font(14), fill=MUTED)


def wipe(a: Image.Image, b: Image.Image, t: float, feather: int = 4) -> Image.Image:
    """Soft horizontal reveal of b over a, used between page frames."""
    width, height = a.size
    edge = int(width * t)
    ramp = np.clip((edge - np.arange(width)) / feather, 0.0, 1.0)
    mask = Image.fromarray((np.tile(ramp, (height, 1)) * 255).astype(np.uint8))
    return Image.composite(b, a, mask)


def page_card(page, rects, colour: str) -> Image.Image:
    """Crop the page around the highlight and draw it on a white card."""
    card_w = W - 2 * M
    scale = card_w / page.rect.width
    clip_h = CARD_H / scale
    top, bottom = rects[0][1], rects[-1][3]
    centre = (top + bottom) / 2
    y0 = max(0, min(page.rect.height - clip_h, centre - clip_h * 0.40))
    clip = pymupdf.Rect(78, y0, page.rect.width - 28, y0 + clip_h)

    pix = page.get_pixmap(clip=clip, dpi=220)
    crop = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    crop = crop.resize((card_w, CARD_H), Image.LANCZOS)

    sx, sy = card_w / clip.width, CARD_H / clip.height
    boxes = [
        [(x0 - clip.x0) * sx, (y0_ - clip.y0) * sy, (x1 - clip.x0) * sx, (y1 - clip.y0) * sy]
        for x0, y0_, x1, y1 in rects
    ]

    overlay = Image.new("RGBA", crop.size, (0, 0, 0, 0))
    glow = Image.new("RGBA", crop.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(glow)
    colour_rgb = rgb(za.COLORS[colour])
    for box in boxes:
        pen.rounded_rectangle([box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6], 8, fill=colour_rgb + (110,))
    glow = glow.filter(ImageFilter.GaussianBlur(10))

    pen = ImageDraw.Draw(overlay)
    for box in boxes:
        pen.rounded_rectangle(box, 3, fill=colour_rgb + (74,), outline=colour_rgb + (215,), width=2)

    card = Image.alpha_composite(crop.convert("RGBA"), glow)
    card = Image.alpha_composite(card, overlay)
    fade_h = 54
    ramp = Image.new("L", (1, fade_h))
    for i in range(fade_h):
        ramp.putpixel((0, i), int(255 * (i / (fade_h - 1)) ** 1.7))
    white = Image.new("RGBA", (card.width, fade_h), CARD + (255,))
    white.putalpha(ramp.resize((card.width, fade_h)))
    card.paste(white, (0, card.height - fade_h), white)

    card.putalpha(rounded_mask(card.size, 14))

    canvas = Image.new("RGBA", (W, CARD_H + 60), (0, 0, 0, 0))
    shadow = drop_shadow((card_w, CARD_H), 14)
    canvas.paste(shadow, (M - 26, CARD_Y - 26), shadow)
    canvas.paste(card, (M, 0), card)
    return canvas


def blank_layout(total: int) -> Image.Image:
    """Same layout with an empty white card: the dissolve midpoint."""
    image = vertical_gradient(W, H).convert("RGBA")
    card = Image.new("RGBA", (W - 2 * M, CARD_H), CARD + (255,))
    card.putalpha(rounded_mask(card.size, 14))
    canvas = Image.new("RGBA", (W, CARD_H + 60), (0, 0, 0, 0))
    shadow = drop_shadow((W - 2 * M, CARD_H), 14)
    canvas.paste(shadow, (M - 26, CARD_Y - 26), shadow)
    canvas.paste(card, (M, 0), card)
    image.alpha_composite(canvas, (0, CARD_Y))
    draw = ImageDraw.Draw(image)
    header(draw, "demo · Attention Is All You Need")
    gap = 16
    start = W / 2 - (total - 1) * gap / 2
    for i in range(total):
        x = start + i * gap
        draw.ellipse([x - 3, H - 29, x + 3, H - 23], fill=(58, 64, 78))
    return image.convert("RGB")


def frame(page, rects, colour: str, comment: str, label: str, index: int, total: int,
          fade: float = 1.0) -> Image.Image:
    image = vertical_gradient(W, H).convert("RGBA")
    card = page_card(page, rects, colour)
    image.alpha_composite(card, (0, CARD_Y))
    draw = ImageDraw.Draw(image)
    header(draw, "demo · Attention Is All You Need")

    colour_rgb = rgb(za.COLORS[colour])
    pill_text = f"{label} · {colour.upper()}"
    pill_font = load_font(13, bold=True)
    pill_w = draw.textlength(pill_text, font=pill_font) + 26
    draw.rounded_rectangle([M, CAPTION_Y, M + pill_w, CAPTION_Y + 28], 14, fill=colour_rgb)
    draw.text((M + 13, CAPTION_Y + 6), pill_text, font=pill_font, fill=(20, 20, 24))

    body = load_font(19)
    lines = wrap(draw, comment, body, W - 2 * M - pill_w - 22)
    for i, line in enumerate(lines[:2]):
        draw.text((M + pill_w + 18, CAPTION_Y - 1 + i * 27), line, font=body, fill=INK)

    dot_y = H - 26
    gap = 16
    start = W / 2 - (total - 1) * gap / 2
    for i in range(total):
        x = start + i * gap
        if i == index:
            draw.ellipse([x - 5, dot_y - 5, x + 5, dot_y + 5], fill=ACCENT)
        else:
            draw.ellipse([x - 3, dot_y - 3, x + 3, dot_y + 3], fill=(58, 64, 78))
    return image.convert("RGB")


def load_font_mono(size: int) -> ImageFont.FreeTypeFont:
    for path in [
        r"C:\Windows\Fonts\consola.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return load_font(size)


def intro(plan: dict) -> Image.Image:
    image = vertical_gradient(W, H).convert("RGBA")
    draw = ImageDraw.Draw(image)
    header(draw, "demo · Attention Is All You Need")

    reds = sum(1 for a in plan["annotations"] if a.get("color") == "red")
    total = len(plan["annotations"])

    draw.text((M, 150), "把 AI 的阅读结论", font=load_font(40, bold=True), fill=INK)
    draw.text((M, 204), "写回 Zotero 原文", font=load_font(40, bold=True), fill=ACCENT)
    draw.text((M, 282), "JSON 计划  →  逐词定位  →  Zotero 原生高亮", font=load_font(18), fill=MUTED)

    chips = [
        (f"{reds} 条全文重点", za.COLORS["red"]),
        (f"{total - reds} 条章节重点", za.COLORS["yellow"]),
    ]
    x = M
    for text, colour in chips:
        width = draw.textlength(text, font=load_font(15)) + 32
        draw.rounded_rectangle([x, 344, x + width, 376], 16, outline=rgb(colour), width=2)
        draw.text((x + 16, 351), text, font=load_font(15), fill=rgb(colour))
        x += width + 12

    draw.text((M, H - 54), "由真实批注坐标渲染，不是录屏", font=load_font(14), fill=(96, 104, 118))

    panel = [604, 148, W - M, 452]
    draw.rounded_rectangle(panel, 16, fill=(18, 21, 28), outline=(38, 44, 56), width=1)
    draw.text((panel[0] + 20, panel[1] + 14), "plan.json", font=load_font(13), fill=MUTED)

    mono = lambda size: load_font_mono(size)
    cjk = load_font(15)
    key, string, punct, num, ink = (122, 162, 255), (154, 208, 122), (139, 147, 165), (229, 192, 123), INK

    lines = [
        [("{", punct, mono(15))],
        [('  "page"', key, mono(15)), (": ", punct, mono(15)), ("1", num, mono(15))],
        [('  "quote"', key, mono(15)), (": ", punct, mono(15)), ('"dispensing with recurrence"', string, mono(15))],
        [('  "color"', key, mono(15)), (": ", punct, mono(15)), ('"red"', string, mono(15))],
        [('  "comment"', key, mono(15)), (": ", punct, mono(15)), ('"', punct, mono(15)),
         ("核心主张：弃用循环与卷积", ink, cjk), ('"', punct, mono(15))],
        [("}", punct, mono(15))],
    ]
    y = panel[1] + 48
    for parts in lines:
        cursor = panel[0] + 22
        for text, colour, font in parts:
            draw.text((cursor, y), text, font=font, fill=colour)
            cursor += draw.textlength(text, font=font)
        y += 30
    return image.convert("RGB")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--out", default=str(ROOT / "docs" / "demo.gif"))
    parser.add_argument("--max-frames", type=int, default=6)
    parser.add_argument("--pick", default="", help="comma-separated plan indexes to render, in order")
    args = parser.parse_args()

    plan = za.load_plan(Path(args.plan))
    document = pymupdf.open(args.pdf)

    chosen = plan["annotations"]
    if args.pick:
        chosen = [plan["annotations"][int(i)] for i in args.pick.split(",") if i.strip()]
    elif len(chosen) > args.max_frames:
        step = len(chosen) / args.max_frames
        chosen = [plan["annotations"][int(i * step)] for i in range(args.max_frames)]

    frames: list[Image.Image] = [intro(plan)]
    durations: list[int] = [2200]
    index = 0
    for entry in chosen:
        page = document[entry["page"] - 1]
        found = za.locate(page, entry["quote"])
        if not found:
            print(f"skip (not found): {entry['quote'][:40]}", file=sys.stderr)
            continue
        rects, _ = found
        colour = entry.get("color", "yellow")
        shot = frame(page, rects, colour, entry.get("comment", ""), f"p{entry['page']}", index, len(chosen))

        # Shallow dip: enough to mark the switch, not enough to flash.
        if index > 0:
            backdrop = vertical_gradient(W, H).convert("RGB")
            prev = frames[-1].convert("RGB")
            frames.append(Image.blend(prev, backdrop, 0.42))
            durations.append(85)
            frames.append(Image.blend(shot, backdrop, 0.42))
            durations.append(85)
        frames.append(shot)
        durations.append(1500)
        index += 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    frames = [f.quantize(colors=96, method=Image.MEDIANCUT) for f in frames]
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, optimize=True, disposal=2)
    print(f"{out} ({out.stat().st_size // 1024} KB, {len(frames)} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
