import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "factory"))
import campaigns  # noqa: E402

NOW = datetime.datetime(2026, 12, 19, tzinfo=datetime.timezone.utc)
ROSTER = campaigns.load_roster(os.path.join(os.path.dirname(__file__), "..", "campaigns.yaml"))


def joined_roster():
    import copy
    r = copy.deepcopy(ROSTER)
    for c in r["campaigns"]:
        c["joined"] = True
        if c["creator"] in ("Emiru", "Lacy"):
            c["status"] = "accepting"
    return r


def test_paused_speed_refused_even_if_joined():
    ok, reason, _ = campaigns.validate_item(
        {"kind": "drive", "creator": "IShowSpeed", "name": "IShowSpeed - 2026-11-06 stream.mp4"},
        joined_roster(), now=NOW)
    assert not ok and "paused" in reason


def test_unknown_viral_creator_refused():
    ok, reason, c = campaigns.validate_item(
        {"kind": "youtube", "creator": "SomeViralGuy", "name": "viral moment",
         "created": "2026-12-19T00:00:00Z"}, joined_roster(), now=NOW)
    assert not ok and c is None


def test_not_joined_refused():
    ok, reason, _ = campaigns.validate_item(
        {"kind": "youtube", "creator": "Emiru", "name": "Emiru - 2026-11-29 stream.mp4", "created": "2026-11-29T00:00:00Z"}, ROSTER, now=NOW)
    assert not ok and ("not joined" in reason or "not accepting" in reason)


def test_emiru_only_allowed_date():
    r = joined_roster()
    ok, _, _ = campaigns.validate_item(
        {"kind": "drive", "creator": "Emiru", "name": "Emiru - 2026-11-29 stream.mp4"}, r, now=NOW)
    assert ok
    ok, reason, _ = campaigns.validate_item(
        {"kind": "drive", "creator": "Emiru", "name": "Emiru - 2026-12-18 stream.mp4"}, r, now=NOW)
    assert not ok and "not in" in reason


def test_lacy_after_end_date_refused():
    later = datetime.datetime(2026, 12, 22, tzinfo=datetime.timezone.utc)
    ok, reason, _ = campaigns.validate_item(
        {"kind": "drive", "creator": "Lacy", "name": "Lacy - stream.mp4"},
        joined_roster(), now=later)
    assert not ok and "ended" in reason


def test_gate_and_interleave():
    r = joined_roster()
    items = [
        {"kind": "youtube", "creator": "Lacy", "name": "Lacy - a.mp4"},
        {"kind": "youtube", "creator": "Lacy", "name": "Lacy - b.mp4"},
        {"kind": "youtube", "creator": "Silky", "name": "Silky - c.mp4"},
        {"kind": "youtube", "creator": "Kai Cenat", "name": "Kai Cenat - d.mp4"},
    ]
    kept = campaigns.gate_items(items, r, now=NOW, log=lambda *a: None)
    assert [k["name"] for k in kept] == ["Lacy - a.mp4", "Silky - c.mp4", "Lacy - b.mp4"]
    assert all(k["campaign_id"] for k in kept)


def test_caption_requirements():
    clip = campaigns.apply_caption_requirements(
        {"description": "wow", "hashtags": ["viral"]}, ["Credit: Lacy", "#TJR"])
    assert "Credit: Lacy" in clip["description"] and "TJR" in clip["hashtags"]


def test_drive_inbox_preserved_untouched():
    # Muqeet's Drive path: even non-campaign creators pass through unchanged.
    items = [{"kind": "drive", "creator": "IShowSpeed", "name": "IShowSpeed - x.mp4"},
             {"kind": "drive", "creator": "", "name": "random.mp4"}]
    kept = campaigns.gate_items(items, ROSTER, now=NOW, log=lambda *a: None)
    assert kept == items
