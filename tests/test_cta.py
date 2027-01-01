import os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
for _m in ("cv2", "numpy"):
    sys.modules.setdefault(_m, types.ModuleType(_m))

from factory import cta, platforms, render

WORDS = [{"w": "hello", "s": 0.0, "e": 0.4}, {"w": "world", "s": 0.5, "e": 0.9}]
STYLE = {"cta": True, "cta_text": "SUBSCRIBE - NEW CLIPS DAILY", "cta_seconds": 1.4,
         "hook_title": True, "progress_bar": False}

def _ass(tmp_path, style, dur):
    p = str(tmp_path / "c.ass")
    render.build_ass(WORDS, 1080, 1920, p, style, "HOOK HERE", dur, "speaker")
    return open(p).read()

def test_cta_pill_last_seconds_only(tmp_path):
    a = _ass(tmp_path, STYLE, 19.0)
    line = [l for l in a.splitlines() if ",CTA," in l]
    assert len(line) == 1 and "SUBSCRIBE - NEW CLIPS DAILY" in line[0]
    assert "0:00:17.60" in line[0] and "0:00:19.00" in line[0]  # aakhri 1.4s, extra time nahi
    assert "Style: CTA" in a

def test_cta_off_and_short_clip(tmp_path):
    assert ",CTA," not in _ass(tmp_path, {**STYLE, "cta": False}, 19.0)
    assert ",CTA," not in _ass(tmp_path, STYLE, 4.0)

def test_description_cta_first_line_no_duplicate():
    d = cta.with_cta("Lacy lost it 😂")
    assert d.splitlines()[0] == cta.CTA_LINE and "Lacy lost it" in d
    assert cta.with_cta(d) == d

def test_caption_keeps_credit_and_hashtags():
    clip = {"title": "T", "description": "desc", "hashtags": ["lacy"], "credit": "Lacy"}
    cap = platforms.caption(clip, 2000)
    assert cta.CTA_LINE in cap and "#lacy" in cap and "Credit: Lacy" in cap

def test_pin_comment_question_plus_follow():
    c = cta.pin_comment("Lacy vs Marlon", "Lacy")
    assert "?" in c or "W or L" in c
    assert "@novaclip360" in c and c == cta.pin_comment("Lacy vs Marlon", "Lacy")
