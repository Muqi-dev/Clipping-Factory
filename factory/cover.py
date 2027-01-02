"""P-B auto cover: rendered clip se best frame + 2-3 words red-box cover.

Poster pehle se cover support karta tha (IG cover_url, queue cleanup) magar
main.py schedule entry me cover set hi nahi hota tha, to auto clips bina
cover jaati theen. Ye module wohi kami poori karta hai.

Automation kabhi nahi rukti: koi bhi masla ho to make_cover() None deta hai
aur clip bina cover schedule ho jaati hai (purana behaviour).
Sirf ffmpeg + Pillow use hota hai, dono Actions me pehle se maujood hain.
"""
import os, re, subprocess

FONT_PATHS = (
    "/usr/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf",
    "/usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf",
    "/usr/share/fonts/opentype/montserrat/Montserrat-ExtraBold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
STOP = {"THE", "A", "AN", "OF", "TO", "IN", "ON", "IS", "IT", "HE", "SHE",
        "HIS", "HER", "THIS", "THAT", "WITH", "FOR", "AND", "AT", "BY"}
# number ke baad ye lafz aaye to wohi cover banta hai: "72 HOURS?!"
UNIT = {"HOURS", "HOUR", "DAYS", "DAY", "MINUTES", "MINUTE", "SECONDS",
        "PEOPLE", "VIEWERS", "VIEWS", "DOLLARS", "MILLION", "BILLION",
        "THOUSAND", "K", "M", "YEARS", "YEAR", "TIMES", "POINTS", "WINS"}


def cover_text(hook, title=""):
    """Hook/title se 2-3 words ka cover text. Number wala shock pehle."""
    raw = re.sub(r"[#@]\w+", " ", f"{hook or ''} {title or ''}")
    raw = re.sub(r"[^\w$.,%!? ]", " ", raw).upper()
    words = [w.strip(".,") for w in raw.split() if w.strip(".,")]
    if not words:
        return "WAIT FOR IT?!"
    # "$10,000" / "72 HOURS" / "200,000 PEOPLE" type shock sab se clicky hai
    for i, w in enumerate(words):
        if re.fullmatch(r"\$?\d[\d,]*\.?\d*[KM%]?", w):
            nxt = words[i + 1] if i + 1 < len(words) else ""
            if nxt in UNIT:
                return f"{w} {nxt}?!"
            if w.startswith("$") or "," in w:
                return f"{w}?!"
    keep = [w for w in words if w not in STOP] or words
    text = " ".join(keep[:3])
    if len(text) > 20:                       # lamba text chhota font = kam click
        text = " ".join(keep[:2])
    return text.rstrip("!?") + ("?!" if "?" in raw else "!")


def _duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


def _frame_at(path, t, out):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path,
                        "-frames:v", "1", "-q:v", "2", "-y", out],
                       capture_output=True, text=True, timeout=120)
    return r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 5000


def _score(img):
    """Sharp + rang-biranga + na zyada kala na zyada safed frame jeet-ta hai."""
    small = img.convert("RGB").resize((180, 320))
    px = list(small.getdata())
    lum = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in px]
    mean = sum(lum) / len(lum)
    if mean < 25 or mean > 235:
        return -1.0
    sat = sum(max(p) - min(p) for p in px) / len(px)
    # padosi pixel farq = sharpness/expression detail ka andaza
    edge = sum(abs(lum[i] - lum[i - 1]) for i in range(1, len(lum)) if i % 180) / len(lum)
    balance = 1.0 - abs(mean - 125) / 160.0
    return edge * 2.0 + sat * 0.06 + balance * 4.0


def _font(size):
    from PIL import ImageFont
    for p in FONT_PATHS:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def make_cover(video_path, hook, title, out_path, cfg=None):
    """Best frame par red-box cover banao. Fail ho to None (clip phir bhi chalegi)."""
    try:
        from PIL import Image, ImageDraw
        style = (cfg or {}).get("style", {})
        if not style.get("auto_cover", True):
            return None
        dur = _duration(video_path)
        if dur < 3:
            return None
        # hook (pehle ~2.4s) aur CTA pill (aakhri ~1.6s) se bach kar sample karo
        lo, hi = max(2.8, dur * 0.16), max(3.2, dur - 1.8)
        times = [lo + (hi - lo) * f for f in (0.0, 0.18, 0.36, 0.54, 0.72, 0.9, 1.0)]
        best, best_score = None, -2.0
        tmp = out_path + ".cand.jpg"
        for idx, t in enumerate(times):
            if not _frame_at(video_path, t, tmp):
                continue
            img = Image.open(tmp).convert("RGB")
            # halki early-frame tarjeeh: payoff aksar shuru me hota hai,
            # baad wale frames me subject frame se nikal bhi sakta hai
            s = _score(img) - idx * 0.35
            if s > best_score:
                best, best_score = img.copy(), s
            img.close()
        if os.path.exists(tmp):
            os.remove(tmp)
        if best is None:
            return None
        W, H = best.size
        text = cover_text(hook, title)
        draw = ImageDraw.Draw(best)
        size = int(W * 0.115)
        while size > 40:
            font = _font(size)
            if draw.textlength(text, font=font) <= W * 0.86:
                break
            size -= 8
        tw = draw.textlength(text, font=font)
        box_h = int(size * 1.45)
        x0, y0 = int(W * 0.05), int(H * 0.065)
        x1, y1 = int(W * 0.95), y0 + box_h
        draw.rectangle([x0, y0, x1, y1], fill=(204, 0, 0))
        draw.text(((W - tw) / 2, y0 + (box_h - size) / 2 - size * 0.08), text,
                  font=font, fill=(255, 255, 255),
                  stroke_width=max(2, size // 28), stroke_fill=(0, 0, 0))
        best.save(out_path, "JPEG", quality=88)
        return out_path if os.path.getsize(out_path) > 5000 else None
    except Exception as ex:                  # cover ka masla clip ko kabhi na roke
        print("[cover] auto cover skip:", str(ex)[:200])
        return None
