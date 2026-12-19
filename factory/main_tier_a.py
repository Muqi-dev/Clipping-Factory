"""Full-auto Tier A entrypoint: wraps factory.main with the campaign gate.

Run instead of `python -m factory.main`. It does not weaken any existing
permission check; it adds one: discovered Drive/Dropbox/YouTube/RSS items are
kept only when a live, joined Tier A campaign covers the exact footage.
Rendered campaign clips must pass ffprobe QC before they enter the queue.
Muqeet's existing Google Drive inbox path is preserved exactly: Drive items
bypass the gate/cap/QC and process exactly as before.
"""
import json
import os
import sys

from factory import campaigns, main as factory_main, moments, publish, render, schedule, sources

ROSTER = campaigns.load_roster()
SETTINGS = ROSTER.get("settings", {})
_current = {}


def _gated_discover(cfg, done):
    items = sources._tier_a_orig_discover(cfg, done)
    kept = campaigns.gate_items(items, ROSTER)
    print(f"[tier-a] discover: {len(items)} found, {len(kept)} campaign-covered")
    return kept


def _tracked_fetch(item, dest_dir, cfg):
    _current["item"] = item
    return sources._tier_a_orig_fetch(item, dest_dir, cfg)


def _is_drive():
    return (_current.get("item") or {}).get("kind") == "drive"


def _capped_pick(segs, cfg, name):
    if _is_drive():
        # Drive inbox path preserved exactly: no cap, no caption changes.
        return moments._tier_a_orig_pick(segs, cfg, name)
    cap = int(SETTINGS.get("max_clips_per_source", 3))
    cfg = dict(cfg)
    cfg["clips_per_video"] = min(int(cfg.get("clips_per_video", cap)), cap)
    clips = moments._tier_a_orig_pick(segs, cfg, name)
    clips = (clips or [])[:cap]
    reqs = (_current.get("item") or {}).get("caption_requirements") or []
    return [campaigns.apply_caption_requirements(c, reqs) for c in clips]


def _qc_render(src, start, end, words, out, cfg, work, hook, emojis=None):
    result = render._tier_a_orig_render(src, start, end, words, out, cfg, work, hook, emojis)
    if _is_drive():
        return result  # Drive inbox path preserved exactly: no QC refusal
    ok, reason = campaigns.qc_clip(out, SETTINGS.get("qc"))
    print(f"[tier-a] QC {out}: {reason}")
    if not ok:
        raise RuntimeError(f"QC gate refused clip: {reason}")
    return result


def install():
    if getattr(sources, "_tier_a_installed", False):
        return
    sources._tier_a_orig_discover = sources.discover
    sources.discover = _gated_discover
    sources._tier_a_orig_fetch = sources.fetch
    sources.fetch = _tracked_fetch
    moments._tier_a_orig_pick = moments.pick
    moments.pick = _capped_pick
    render._tier_a_orig_render = render.render_clip
    render.render_clip = _qc_render
    sources._tier_a_installed = True


def pending_count():
    try:
        sched = schedule.load()
        posted = json.load(open("state/posted.json")) if os.path.exists("state/posted.json") else {}
        return sum(1 for i in sched if not posted.get(i["file"], {}).get("done"))
    except Exception as ex:
        print("[tier-a] pending count error:", ex)
        return 0


if __name__ == "__main__":
    install()
    code = factory_main.main()
    campaigns.low_queue_alert(pending_count(), ROSTER, publish.send_text)
    sys.exit(code)
