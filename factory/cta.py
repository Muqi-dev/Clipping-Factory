"""NovaClip CTA (Muqeet approved 2027-01-01): description pehli line + comment sawal.

Video ke andar wala CTA (heart pop + subscribe pill) factory/render.py me hai.
Pin comment API se pin nahi hota (YouTube/FB/IG pin sirf app/UI se hai), is liye
poster best-effort comment lagata hai; caption/description CTA har platform par jata hai.
"""
import hashlib

CTA_LINE = "Follow @novaclip360 — daily streamer clips 🔥"
QUESTIONS = [
    "Who was wrong here? 👇",
    "Did he really just say that? 👇",
    "What would YOU have done? 👇",
    "W or L? Be honest 👇",
    "Rate this moment 1-10 👇",
    "Who won this one? 👇",
]


def with_cta(description):
    """Description ki pehli line CTA; pehle se ho to duplicate nahi."""
    d = str(description or "").strip()
    if CTA_LINE in d:
        return d
    return f"{CTA_LINE}\n\n{d}" if d else CTA_LINE


def pin_comment(title="", credit=""):
    """Comment sawal + CTA. Title se stable sawal chunta hai (har clip mukhtalif)."""
    key = f"{title}|{credit}".encode()
    q = QUESTIONS[int(hashlib.sha1(key).hexdigest()[:8], 16) % len(QUESTIONS)]
    return f"{q} Follow @novaclip360 — daily streamer clips"
