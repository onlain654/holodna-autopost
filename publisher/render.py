"""Малює слайди каруселі «Холодна голова» (1080×1350, JPEG).

Формат поля «Слайди» в Notion: слайди розділені рядком ---
Перший рядок слайда — заголовок, решта — текст під ним.
Перший слайд — темна обкладинка, останній (якщо слайдів 3+) — темний слайд із закликом.
"""
import io
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
NAVY, LIGHT, ACC, ICE = "#0E1B2C", "#F4F7FB", "#3A6EA5", "#8FB8E8"
FONTS = os.path.join(os.path.dirname(__file__), "fonts")
PAD = 96
MAXW = W - 2 * PAD


def _font(name, size, weight):
    f = ImageFont.truetype(os.path.join(FONTS, name), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def _wrap(d, text, fnt, maxw):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split(" "):
            t = (cur + " " + w).strip()
            if not cur or d.textlength(t, font=fnt) <= maxw:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def _fit(d, text, name, weight, start, minimum, max_h, lh=1.15):
    size = start
    while True:
        f = _font(name, size, weight)
        lines = _wrap(d, text, f, MAXW)
        if len(lines) * size * lh <= max_h or size <= minimum:
            return f, lines, int(size * lh)
        size -= 4


def _draw_lines(d, y, lines, fnt, color, lh):
    for ln in lines:
        d.text((PAD, y), ln, font=fnt, fill=color)
        y += lh
    return y


def parse(slides_text):
    blocks = []
    for raw in slides_text.replace("\r", "").split("\n---"):
        raw = raw.strip().strip("-").strip()
        if not raw:
            continue
        lines = raw.split("\n")
        blocks.append((lines[0].strip(), "\n".join(l.strip() for l in lines[1:]).strip()))
    return blocks


def render_slide(i, n, title, body, handle):
    dark = i == 0 or (n >= 3 and i == n - 1)
    bg, fg = (NAVY, "white") if dark else (LIGHT, NAVY)
    sub_c = ICE if i == 0 else ("#C9D6E3" if dark else "#33475B")
    label_c = ICE if dark else ACC
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)

    small = _font("Inter.ttf", 26, "SemiBold")
    d.text((PAD, PAD), "ХОЛОДНА  ГОЛОВА", font=small, fill=label_c)
    cnt = f"{i + 1}/{n}" if n > 1 else ""
    if cnt:
        d.text((W - PAD - d.textlength(cnt, font=small), PAD), cnt, font=small, fill=label_c)

    big = 116 if i == 0 else 84
    tf, tl, tlh = _fit(d, title, "Unbounded.ttf", "Bold", big, 52, 560)
    body_lines, bf, blh = [], None, 0
    if body:
        bf, body_lines, blh = _fit(d, body, "Inter.ttf", "Medium" if i == 0 else "Regular",
                                   52 if i == 0 else 44, 32, 420, 1.38)
    total = len(tl) * tlh + (48 + len(body_lines) * blh if body_lines else 0)
    y = max(PAD + 120, (H - total) // 2 - 20)
    y = _draw_lines(d, y, tl, tf, fg, tlh)
    if body_lines:
        _draw_lines(d, y + 48, body_lines, bf, sub_c, blh)

    foot = _font("Inter.ttf", 28, "Regular")
    d.text((PAD, H - PAD - 30), handle, font=foot, fill="#C9D6E3" if dark else "#4A5D70")
    tail = "Гортай →" if i == 0 and n > 1 else ("Збережи, щоб не забути" if dark and i == n - 1 and n > 1 else "")
    if tail:
        tf2 = _font("Inter.ttf", 28, "SemiBold")
        d.text((W - PAD - d.textlength(tail, font=tf2), H - PAD - 30), tail, font=tf2, fill="white")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def render_slides(slides_text, handle="@holodna.holova"):
    blocks = parse(slides_text)[:10]
    return [render_slide(i, len(blocks), t, b, handle) for i, (t, b) in enumerate(blocks)]
