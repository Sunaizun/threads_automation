"""Get the pictures for the next post in a queue, before it is published.

A post can start with `style: facts|news|ranking` and `label: ...` lines
(see README), then one or more `image:` lines. One line = a single picture,
2 to 20 lines = a swipeable carousel. Each line is:

  image: SOURCE
  image: SOURCE | HEADLINE
  image: SOURCE | HEADLINE | small line

SOURCE can be:
  images/my-picture.jpg     your own file in the repo
  https://...               a public picture link
  find Neil Young concert   a FREE picture from Wikimedia Commons (adds credit)
  ai                        an AI picture from Gemini (Nano Banana), made with the
                            ready prompt in brand/ai-prompt.txt (needs GEMINI_API_KEY)
  ai a lone samurai in rain the same, with your own scene idea added to the prompt
  card                      no photo (dark background)

With a HEADLINE, a news-style card is made: the photo fills the frame, a dark
fade at the bottom, the brand label and the headline in bold capitals.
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
UA = {"User-Agent": "MyAnime-threads-autoposter/1.0 (GitHub Actions; personal use)"}
LIMIT = 500

BG, GOLD, CREAM = (12, 16, 25), (28, 208, 232), (255, 255, 255)  # logo navy, logo cyan, white
BRAND = (os.environ.get("BRAND_NAME") or "MY ANIME").upper()
BADGE = Path("brand/badge.png")


def badge(img, cx, cy, r, ring=4):
    """Round brand badge: the eye from the logo, or the brand initials."""
    d = ImageDraw.Draw(img)
    if BADGE.exists():
        logo = Image.open(BADGE).convert("RGB").resize((2 * r, 2 * r), Image.LANCZOS)
        mask = Image.new("L", (2 * r, 2 * r), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=255)
        img.paste(logo, (int(cx - r), int(cy - r)), mask)
    else:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BG)
        initials = "".join(w[0] for w in BRAND.split())[:3]
        d.text((cx, cy), initials, font=font("DejaVuSans-Bold.ttf", int(r * 0.7)), fill=CREAM, anchor="mm")
    if ring:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=GOLD, width=ring)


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


# ---------- 2b. generate with Google Gemini (Nano Banana) ----------
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
PROMPT_FILE = Path("brand/ai-prompt.txt")


def build_prompt(topic, scene):
    template = (PROMPT_FILE.read_text(encoding="utf-8") if PROMPT_FILE.exists()
                else "Anime illustration about: {topic}\n{scene}\nNo text, no logos.")
    scene = f"Scene idea: {scene}" if scene else ""
    return template.replace("{topic}", topic).replace("{scene}", scene).strip()


def find_image_data(obj):
    """Search a JSON answer for base64 picture data, whatever its exact shape."""
    if isinstance(obj, dict):
        mime = str(obj.get("mime_type") or obj.get("mimeType") or "")
        data = obj.get("data")
        if isinstance(data, str) and len(data) > 1000 and (mime.startswith("image") or obj.get("type") == "image"):
            return data
        for v in obj.values():
            found = find_image_data(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_image_data(v)
            if found:
                return found
    return None


def gemini(prompt, name):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    models = [m for m in [os.environ.get("GEMINI_IMAGE_MODEL"),
                          "gemini-nano-banana-3", "gemini-nano-banana-2.1"] if m]
    for model in dict.fromkeys(models):
        try:
            r = requests.post(GEMINI_URL, timeout=300,
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                              json={"model": model, "input": prompt,
                                    "response_format": {"type": "image", "mime_type": "image/jpeg",
                                                        "aspect_ratio": "4:5"}})
        except Exception as e:
            print(f"Gemini request failed: {e}")
            return None
        if r.status_code in (400, 404) and "model" in r.text.lower():
            print(f"Model {model} not available, trying the next one.")
            continue
        if not r.ok:
            print(f"Gemini error {r.status_code}: {r.text[:300]}")
            return None
        data = find_image_data(r.json())
        if not data:
            print(f"Gemini ({model}) answered without a picture (it may have refused the prompt).")
            return None
        img = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        IMAGES.mkdir(exist_ok=True)
        out = IMAGES / f"{name}-ai.jpg"
        img.save(out, "JPEG", quality=92)
        print(f"Picture generated with {model}.")
        return out
    print("No Gemini image model was available.")
    return None


# ---------- 3. draw a brand fact card ----------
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
    badge(img, W / 2, 150, 82)
    d.text((W / 2, H - 80), BRAND, font=font("DejaVuSans-Bold.ttf", 26),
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

    # brand badge top-left
    badge(img, 95, 95, 56)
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

    # brand row:  ------  MY ANIME  ------
    bf = font("DejaVuSans-Bold.ttf", 26)
    label = BRAND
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


# ---------- 5. style B: category pill (news) ----------
YELLOW = (255, 204, 0)


def split_words(headline):
    words = []
    for k, part in enumerate(re.split(r"\*", headline.upper())):
        for w in part.split():
            words.append((w, k % 2 == 1))
    return words


def layout(d, words, fnt, width):
    space = d.textlength(" ", font=fnt)
    lines, line, wd = [], [], 0
    for w, hl in words:
        wl = d.textlength(w, font=fnt)
        if line and wd + space + wl > width:
            lines.append(line)
            line, wd = [], 0
        wd += (space if line else 0) + wl
        line.append((w, hl, wl))
    if line:
        lines.append(line)
    return lines, space


def pill_card(photo, label, headline, footer, out, swipe=False):
    W, H, M = 1080, 1350, 70
    img = cover(photo, W, H) if photo else Image.new("RGB", (W, H), (22, 22, 28))
    fade = Image.new("L", (1, H))
    for y in range(H):
        t = (y - H * 0.42) / (H * 0.58)
        fade.putpixel((0, y), int(255 * min(1, max(0, t)) ** 0.8 * 0.95))
    img = Image.composite(Image.new("RGB", (W, H), (6, 6, 8)), img, fade.resize((W, H)))
    d = ImageDraw.Draw(img)
    if swipe:
        d.text((50, 60), "SWIPE LEFT", font=font("DejaVuSans-Bold.ttf", 26), fill=(255, 255, 255))

    words = split_words(headline)
    size = 88
    while True:
        hf = font("DejaVuSansCondensed-Bold.ttf", size)
        lines, space = layout(d, words, hf, W - 2 * M)
        if len(lines) <= 4 or size <= 52:
            break
        size -= 6
    lh = int(size * 1.14)
    y = H - 170 - ((90 if label else 0) + lh * len(lines) + (60 if footer else 0))

    if label:
        pf = font("DejaVuSans-Bold.ttf", 26)
        pw = d.textlength(label.upper(), font=pf)
        d.rounded_rectangle((W / 2 - pw / 2 - 28, y, W / 2 + pw / 2 + 28, y + 54), radius=27, fill=(255, 255, 255))
        d.text((W / 2, y + 27), label.upper(), font=pf, fill=(10, 10, 10), anchor="mm")
        y += 90
    for line in lines:
        total = sum(wl for *_, wl in line) + space * (len(line) - 1)
        x = (W - total) / 2
        for w, hl, wl in line:
            d.text((x, y + lh / 2), w, font=hf, fill=YELLOW if hl else (255, 255, 255), anchor="lm")
            x += wl + space
        y += lh
    if footer:
        d.text((W / 2, y + 30), footer.upper() + "  \u00bb", font=font("DejaVuSans-Bold.ttf", 24),
               fill=(255, 255, 255), anchor="mm")
    d.line((M, H - 75, W / 2 - 70, H - 75), fill=(120, 120, 120), width=2)
    d.line((W / 2 + 70, H - 75, W - M, H - 75), fill=(120, 120, 120), width=2)
    badge(img, W / 2, H - 75, 42, ring=3)
    IMAGES.mkdir(exist_ok=True)
    img.save(out, "JPEG", quality=90)
    return out


# ---------- 6. style C: ranking grid ----------
RANK_COLORS = [(255, 214, 90), (150, 200, 255), (255, 140, 170), (160, 240, 170)]


def grid_card(items, out):
    """items: list of (photo or None, name). 2-16 pictures in one image."""
    W, H = 1080, 1350
    n = len(items)
    cols = 2 if n <= 4 else 3 if n <= 9 else 4
    rows = math.ceil(n / cols)
    tw, th = W // cols, H // rows
    img = Image.new("RGB", (W, H), (10, 10, 12))
    scale = 2 / cols  # text smaller in bigger grids
    nf = font("DejaVuSansCondensed-Bold.ttf", int(44 * scale))
    rf = font("DejaVuSansCondensed-Bold.ttf", int(110 * scale))
    for i, (photo, name) in enumerate(items):
        x, y = (i % cols) * tw, (i // cols) * th
        tile = cover(photo, tw, th) if photo else Image.new("RGB", (tw, th), (30, 32, 40))
        fade = Image.new("L", (1, th))
        for yy in range(th):
            t = (yy - th * 0.45) / (th * 0.55)
            fade.putpixel((0, yy), int(255 * min(1, max(0, t)) * 0.9))
        tile = Image.composite(Image.new("RGB", (tw, th), (0, 0, 0)), tile, fade.resize((tw, th)))
        img.paste(tile, (x, y))
        d = ImageDraw.Draw(img)
        d.text((x + tw / 2, y + th - int(170 * scale)), name.upper(), font=nf, fill=(255, 255, 255), anchor="mm")
        d.text((x + tw / 2, y + th - int(85 * scale)), f"#{i + 1}", font=rf,
               fill=RANK_COLORS[i % len(RANK_COLORS)], anchor="mm")
    badge(img, W - 60, 60, 42, ring=3)
    IMAGES.mkdir(exist_ok=True)
    img.save(out, "JPEG", quality=90)
    return out


# ---------- main ----------
def resolve(source, caption, name, headline=""):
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
    if low in ("ai", "gemini"):
        topic = re.sub(r"\*", "", headline) or plain(caption)[:200]
        topic = f"{topic}. {plain(caption)[:200]}" if headline else topic
        prompt = build_prompt(topic, arg)
        path = gemini(prompt, name)
        if not path and low == "ai":
            path = ai(prompt, name)  # OpenAI, if that key is set instead
        if not path:
            print("No AI picture, so the card gets a dark background.")
        return ("path", path.as_posix(), "") if path else (None, None, "")
    if Path(source).exists():
        return "path", source, ""
    print(f"Picture not found in the repo: {source}")
    return None, None, ""


STYLES = ("facts", "news", "ranking")


def main():
    posts = load()
    if not posts:
        print("Queue is empty.")
        return
    lines = posts[0].split("\n")

    # optional header lines (any order) before the image lines
    style, label = "facts", ""
    while lines and re.match(r"^(style|label):", lines[0].strip(), re.I):
        key, _, val = lines.pop(0).partition(":")
        if key.strip().lower() == "style":
            style = val.strip().lower()
            if style not in STYLES:
                sys.exit(f"Unknown style '{style}'. Use one of: {', '.join(STYLES)}")
        else:
            label = val.strip()

    specs = []
    while lines and lines[0].strip().lower().startswith("image:"):
        specs.append(lines.pop(0).split(":", 1)[1].strip())
    if not specs:
        posts[0] = "\n".join(lines).strip()
        save(posts)
        print("Next post has no picture request.")
        return
    if len(specs) > 20:
        sys.exit("A post can have at most 20 pictures.")
    title_override = ""
    if lines and lines[0].lower().startswith("card-title:"):
        title_override = lines.pop(0).split(":", 1)[1].strip()
    caption = "\n".join(lines).strip()
    base = slug(title_override or plain(caption)[:60])

    results, credits = [], []

    if style == "ranking":
        if not 2 <= len(specs) <= 16:
            sys.exit("A ranking needs 2 to 16 image lines.")
        items = []
        for n, spec in enumerate(specs, 1):
            parts = [p.strip() for p in spec.split("|")]
            kind, value, credit = resolve(parts[0], caption, f"{base}-{n}",
                                          parts[1] if len(parts) > 1 else "")
            items.append((load_picture(kind, value) if kind else None, parts[1] if len(parts) > 1 else ""))
            if credit and credit not in credits:
                credits.append(credit)
        results.append(grid_card(items, IMAGES / f"{base}-ranking.jpg").as_posix())
    else:
        for n, spec in enumerate(specs, 1):
            parts = [p.strip() for p in spec.split("|")]
            source, headline = parts[0], parts[1] if len(parts) > 1 else ""
            sub = parts[2] if len(parts) > 2 else ""
            name = f"{base}-{n}" if len(specs) > 1 else base
            swipe = len(specs) > 1 and n < len(specs)
            if not headline and not source.lower().startswith(("find", "ai", "gemini", "card", "none")):
                results.append(source)  # own file or link: used as it is
                continue
            kind, value, credit = resolve(source, caption, name, headline)
            if headline:
                photo = load_picture(kind, value) if kind else None
                if style == "news":
                    out = pill_card(photo, label, headline, sub, IMAGES / f"{name}-news.jpg", swipe)
                else:
                    out = headline_card(photo, headline, sub, IMAGES / f"{name}-facts.jpg", swipe)
                results.append(out.as_posix())
            elif kind:
                results.append(value)
            else:
                if source.lower() not in ("card", "none"):
                    print("Falling back to a card.")
                title, body = card_text(caption, title_override)
                results.append(card(title, body, name).as_posix())
            if credit and kind and credit not in credits:
                credits.append(credit)

    for c in credits:
        if len(caption) + len(c) + 2 <= LIMIT:
            caption = f"{caption}\n\n{c}"
    posts[0] = "\n".join(f"image: {r}" for r in results) + "\n" + caption
    save(posts)
    print(f"Style: {style}. Pictures ready:\n  " + "\n  ".join(results))


if __name__ == "__main__":
    main()
