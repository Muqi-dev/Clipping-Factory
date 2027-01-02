import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from factory import cover


def test_number_shock_cover():
    assert cover.cover_text("RON SURVIVED 72 HOURS IN A WHITE ROOM?!", "") == "72 HOURS?!"
    assert cover.cover_text("He won $10,000 in one game", "") == "$10,000?!"
    assert cover.cover_text("200,000 people watching", "") == "200,000 PEOPLE?!"


def test_words_cover_short():
    t = cover.cover_text("Lacy loses his mind on stream", "")
    assert t.endswith("!") and len(t.split()) <= 3
    assert cover.cover_text("", "") == "WAIT FOR IT?!"


def test_make_cover_never_raises(tmp_path):
    # kharab/missing video par None, exception nahi — automation nahi rukti
    assert cover.make_cover(str(tmp_path / "nope.mp4"), "hook", "title",
                            str(tmp_path / "c.jpg")) is None
    assert cover.make_cover(__file__, "hook", "title",
                            str(tmp_path / "c.jpg"), {"style": {"auto_cover": False}}) is None
