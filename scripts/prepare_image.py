"""Get the pictures for the next post in a queue, before it is published.

A post starts with one or more `image:` lines. One line = a single picture,
2 to 20 lines = a swipeable carousel. Each line is:

  image: SOURCE
  image: SOURCE | HEADLINE
  image: SOURCE | HEADLINE | small line

SOURCE can be:
  images/my-picture.jpg     your own file in the repo
  https://...               a public picture link
  find Neil Young concert   a FREE picture from Wikimedia Commons (adds credit)
  ai a stormy sea at dawn   an AI picture (needs OPENAI_API_KEY, costs money)
  card                      no photo (dark background)

With a HEADLINE, a news-style card is made: the photo fills the frame, a dark
fade at the bottom, the DIM label and the headline in bold capitals.
Put *stars* around words to highlight them: *SPIRITED AWAY* WON AN OSCAR.
Without a headline, `card` draws a "Did you know?" card from the post text.

If a picture can't be found or made, a card is drawn instead, so a post never
goes out without its pictures. The lines are then rewritten to the real files
or links, so the publish step and the log show exactly what is used.
"""
import base64
import io
import math
import os
import re
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

QUEUE = Path(os.environ.get("QUEUE_FILE") or "posts/queue.txt")
SEP = "\n---\n"
IMAGES = Path("images")
FONTS = Path("fonts")
UA = {"User-Agent": "DIM-threads-autoposter/1.0 (GitHub Actions; personal use)"}
LIMIT = 500

BG, GOLD, CREAM = (14, 17, 22), (232, 176, 75), (245, 235, 221)


# ---------- queue helpers ----------
def load():
    raw = QUEUE.read_text(encoding="utf-8").replace("\r\n", "\n") if QUEUE.exists() else ""
    return [p.strip() for p in raw.split(SEP) if p.strip()]


def save(posts):
    QUEUE.write_text(SEP.join(posts) + ("\n" if posts else ""), encoding="utf-8")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "image"


def plain(text):
    """Text a card can draw: no emoji, no hashtag lines."""
    text = "".join(ch for ch in text if ord(ch) <= 0xFFFF and not 0xFE00 <= ord(ch) <= 0xFE0F
                   and not 0x2600 <= ord(ch) <= 0x27BF)
    lines = [l for l in text.split("\n") if not l.strip().startswith("#")]
    return re.sub(r"[ \t]+", " ", "\n".join(lines)).strip()


# ---------- 1. find a free picture on Wikimedia Commons ----------
def find(query, caption):
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 15,
            "prop": "imageinfo", "iiprop": "url|mime|extmetadata", "iiurlwidth": 1440,
        })
        r.raise_for_status()
        pages = sorted(r.json().get("query", {}).get("pages", {}).values(),
                       key=lambda p: p.get("index", 99))
    except Exception as e:
        print(f"Wikimedia search failed: {e}")
        return None

    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "").strip()
        low = lic.lower()
        public = "public domain" in low or low.startswith(("pd", "cc0"))
        if not (public or low.startswith("cc by")):
            continue  # not clearly free to reuse
        url = info.get("thumburl") or info.get("url")
        if public:
            credit = "📷 Wikimedia Commons (public domain)"
        else:
            author = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip()
            credit = f"📷 {author[:50] or 'Unknown author'}, {lic}, via Wikimedia Commons"
        if len(caption) + len(credit) + 2 > LIMIT:
            if public:
                credit = ""
            else:
                continue  # credit is required but would not fit
        print(f"Found: {p.get('title')} ({lic})")
        return url, credit
    print("No free picture found for this search.")
    return None


# ---------- 2. generate with an AI model (optional) ----------
def ai(prompt, name):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        print("No OPENAI_API_KEY secret set, so AI pictures are off.")
        return None
    try:
        r = requests.post(
            "https://api.openai.com/v1/images/generations", timeout=240,
            headers={"Authorization": f"Bearer {key}"},
            json={"model": os.environ.get("OPENAI_IMAGE_MODEL") or "gpt-image-1",
                  "prompt": prompt + ". No text, no letters, no logos, no watermark.",
                  "size": "1024x1536", "n": 1})
        if not r.ok:
            print(f"AI image failed: {r.status_code} {r.text[:300]}")
            return None
        data = r.json()["data"][0]
        raw = (base64.b64decode(data["b64_json"]) if data.get("b64_json")
               else requests.get(data["url"], timeout=60).content)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        out = IMAGES / f"{name}-ai.jpg"
        IMAGES.mkdir(exist_ok=True)
        img.save(out, "JPEG", quality=90)
        return out
    except Exception as e:
        print(f"AI image failed: {e}")
        return None


# ---------- 3. draw a DIM fact card ----------
def font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def wrap(draw, text, fnt, width):
    lines = []
    for para in text.split("\n"):
        words, line = para.split(), ""
        for w in words:
            test = f"{line} {w}".strip()
            if draw.textlength(test, font=fnt) <= width:
                line = test
            else:
                if line:
                    lines.append(line)
                line = w
        lines.append(line)
    return lines


def card(title, body, name):
    W, H, M = 1080, 1350, 110
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.ellipse((W / 2 - 82, 68, W / 2 + 82, 232), outline=GOLD, width=4)
    d.text((W / 2, 150), "DIM", font=font("DejaVuSerif-Bold.ttf", 46), fill=CREAM, anchor="mm")
    d.text((W / 2, H - 80), "DIVE INTO MASTERPIECES", font=font("DejaVuSans-Bold.ttf", 26),
           fill=GOLD, anchor="mm")

    size = 92
    while True:  # shrink the headline until it fits in 3 lines
        tf = font("DejaVuSerif-Bold.ttf", size)
        tl = wrap(d, title, tf, W - 2 * M)[:3]
        if len(wrap(d, title, tf, W - 2 * M)) <= 3 or size <= 50:
            break
        size -= 6
    th = int(size * 1.25)
    bf = font("DejaVuSans.ttf", 42)
    bl = [l for l in wrap(d, body, bf, W - 2 * M) if l][:7] if body else []
    bh = 64

    # stack: label 50, gap 60, title, gap 50, wave 40, gap 60, body
    total = 50 + 60 + th * len(tl) + 50 + 40 + (60 + bh * len(bl) if bl else 0)
    top, bottom = 280, H - 170
    y = top + max(0, (bottom - top - total) // 2)

    d.text((W / 2, y + 25), "DID YOU KNOW?", font=font("DejaVuSans-Bold.ttf", 40), fill=GOLD, anchor="mm")
    y += 50 + 60
    for line in tl:
        d.text((W / 2, y + th // 2), line, font=tf, fill=CREAM, anchor="mm")
        y += th
    y += 50
    pts = [(150 + x, y + 20 + 18 * math.sin(x / 38)) for x in range(0, 781, 4)]
    d.line(pts, fill=GOLD, width=6)
    y += 40 + 60
    for line in bl:
        d.text((W / 2, y + bh // 2), line, font=bf, fill=CREAM, anchor="mm")
        y += bh

    IMAGES.mkdir(exist_ok=True)
    out = IMAGES / f"{name}-card.png"
    img.save(out)
    return out


def card_text(caption, title_override):
    text = plain(caption)
    sentences = re.split(r"(?<=[.!?])\s+", text.replace("\n", " ").strip())
    title = title_override or sentences[0]
    body_parts = sentences[1:] if not title_override else sentences
    body = ""
    for s in body_parts:
        if len(body) + len(s) > 230:
            break
        body = f"{body} {s}".strip()
    body = body.strip()
    if body and body[-1] not in ".!?":
        body += "."
    return title.strip(), body


# ---------- 4. news-style headline card ----------
RED = (229, 57, 53)


def cover(img, W, H):
    img = img.convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((int(img.width * scale + 0.5), int(img.height * scale + 0.5)), Image.LANCZOS)
    left = (img.width - W) // 2
    top = max(0, min((img.height - H) // 3, img.height - H))  # keep faces (upper part)
    return img.crop((left, top, left + W, top + H))


def headline_card(photo, headline, sub, out, swipe=False):
    W, H, M = 1080, 1350, 70
    img = cover(photo, W, H) if photo else Image.new("RGB", (W, H), (22, 26, 34))

    # dark fade over the bottom part so the text is always readable
    fade = Image.new("L", (1, H))
    for y in range(H):
        t = (y - H * 0.42) / (H * 0.58)
        fade.putpixel((0, y), int(255 * min(1, max(0, t)) ** 0.9 * 0.93))
    black = Image.new("RGB", (W, H), (8, 9, 12))
    img = Image.composite(black, img, fade.resize((W, H)))
    d = ImageDraw.Draw(img)

    # DIM badge top-left
    d.ellipse((40, 40, 150, 150), fill=BG, outline=GOLD, width=4)
    d.text((95, 95), "DIM", font=font("DejaVuSerif-Bold.ttf", 34), fill=CREAM, anchor="mm")
    if swipe:
        sf = font("DejaVuSans-Bold.ttf", 26)
        tw = d.textlength("SWIPE  \u25B8", font=sf)
        d.rounded_rectangle((W - 40 - tw - 36, 58, W - 40, 112), radius=27, fill=(0, 0, 0))
        d.text((W - 40 - 18 - tw, 85), "SWIPE  \u25B8", font=sf, fill=CREAM, anchor="lm")

    # words with highlight flags
    words = []
    for k, part in enumerate(re.split(r"\*", headline.upper())):
        for w in part.split():
            words.append((w, k % 2 == 1))

    size = 84
    while True:
        hf = font("DejaVuSansCondensed-Bold.ttf", size)
        space = d.textlength(" ", font=hf)
        lines, line, width = [], [], 0
        for w, hl in words:
            wl = d.textlength(w, font=hf)
            if line and width + space + wl > W - 2 * M:
                lines.append(line)
                line, width = [], 0
            width += (space if line else 0) + wl
            line.append((w, hl, wl))
        if line:
            lines.append(line)
        if len(lines) <= 4 or size <= 50:
            break
        size -= 6
    lh = int(size * 1.18)

    sf = font("DejaVuSans-Bold.ttf", 30)
    sub_h = 60 if sub else 0
    block = 70 + lh * len(lines) + sub_h
    y = H - 70 - block

    # brand row:  ------  DIVE INTO MASTERPIECES  ------
    bf = font("DejaVuSans-Bold.ttf", 26)
    label = "DIVE INTO MASTERPIECES"
    lw = d.textlength(label, font=bf)
    d.text((W / 2, y + 15), label, font=bf, fill=CREAM, anchor="mm")
    d.line((M, y + 15, W / 2 - lw / 2 - 24, y + 15), fill=GOLD, width=5)
    d.line((W / 2 + lw / 2 + 24, y + 15, W - M, y + 15), fill=GOLD, width=5)
    y += 70

    for line in lines:
        total = sum(wl for _, _, wl in line) + space * (len(line) - 1)
        x = (W - total) / 2
        for j, (w, hl, wl) in enumerate(line):
            if hl:
                nxt = j + 1 < len(line) and line[j + 1][1]
                d.rectangle((x - 10, y + 4, x + wl + (space if nxt else 0) + 10, y + lh - 2), fill=RED)
            x += wl + space
        x = (W - total) / 2
        for w, hl, wl in line:
            d.text((x, y + lh / 2 + 2), w, font=hf, fill=(255, 255, 255), anchor="lm")
            x += wl + space
        y += lh
    if sub:
        d.text((W / 2, y + 34), sub.upper(), font=sf, fill=GOLD, anchor="mm")

    IMAGES.mkdir(exist_ok=True)
    img.save(out, "JPEG", quality=90)
    return out


def load_picture(kind, value):
    try:
        if kind == "path":
            return Image.open(value)
        r = requests.get(value, headers=UA, timeout=60)
        r.raise_for_status()
        return Image.open(io.BytesIO(r.content))
    except Exception as e:
        print(f"Could not open picture {value}: {e}")
        return None


# ---------- main ----------
def resolve(source, caption, name):
    """Return (kind, value, credit) for a SOURCE; kind is url, path or None."""
    mode, _, arg = source.partition(" ")
    low = mode.lower()
    if source.startswith(("http://", "https://")):
        return "url", source, ""
    if low in ("card", "none", ""):
        return None, None, ""
    if low == "find":
        found = find(arg or plain(caption)[:80], caption)
        return ("url", found[0], found[1]) if found else (None, None, "")
    if low == "ai":
        path = ai(arg or plain(caption)[:300], name)
        return ("path", path.as_posix(), "") if path else (None, None, "")
    if Path(source).exists():
        return "path", source, ""
    print(f"Picture not found in the repo: {source}")
    return None, None, ""


def main():
    posts = load()
    if not posts:
        print("Queue is empty.")
        return
    lines = posts[0].split("\n")
    specs = []
    while lines and lines[0].strip().lower().startswith("image:"):
        specs.append(lines.pop(0).split(":", 1)[1].strip())
    if not specs:
        print("Next post has no picture request.")
        return
    if len(specs) > 20:
        sys.exit("A carousel can have at most 20 pictures.")
    title_override = ""
    if lines and lines[0].lower().startswith("card-title:"):
        title_override = lines.pop(0).split(":", 1)[1].strip()
    caption = "\n".join(lines).strip()
    base = slug(title_override or plain(caption)[:60])

    results, credits = [], []
    for n, spec in enumerate(specs, 1):
        parts = [p.strip() for p in spec.split("|")]
        source, headline = parts[0], parts[1] if len(parts) > 1 else ""
        sub = parts[2] if len(parts) > 2 else ""
        name = f"{base}-{n}" if len(specs) > 1 else base
        plain_file = not headline and not source.lower().startswith(("find", "ai", "card", "none"))
        if plain_file:
            results.append(source)  # own file or link: used as it is
            continue
        kind, value, credit = resolve(source, caption, name)
        if headline:
            photo = load_picture(kind, value) if kind else None
            out = headline_card(photo, headline, sub, IMAGES / f"{name}-news.jpg",
                                swipe=len(specs) > 1 and n < len(specs))
            results.append(out.as_posix())
        elif kind:
            results.append(value)
        else:
            if source.lower() not in ("card", "none"):
                print("Falling back to a DIM card.")
            title, body = card_text(caption, title_override)
            results.append(card(title, body, name).as_posix())
        if credit and kind and credit not in credits:
            credits.append(credit)

    for c in credits:
        if len(caption) + len(c) + 2 <= LIMIT:
            caption = f"{caption}\n\n{c}"
    posts[0] = "\n".join(f"image: {r}" for r in results) + "\n" + caption
    save(posts)
    print("Pictures ready:\n  " + "\n  ".join(results))


if __name__ == "__main__":
    main()
