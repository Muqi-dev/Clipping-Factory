"""Tier A campaign gate for Clipping-Factory.

Hard boundary: footage is eligible ONLY when a live clipping campaign in
campaigns.yaml (status=accepting, joined, in-date, budget left) covers that
exact footage, or approved_creators.yaml already granted written permission
(that path is handled by factory.sources.load_creators and is not weakened
here). Everything else is logged and skipped - never clipped.
"""
import datetime
import json
import os
import re
import subprocess

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROSTER_PATH = os.environ.get("CAMPAIGNS_YAML", "campaigns.yaml")


def load_roster(path=ROSTER_PATH):
    if yaml is None:
        raise RuntimeError("pyyaml required to load campaigns.yaml")
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    data.setdefault("settings", {})
    data.setdefault("campaigns", [])
    return data


def _today(now=None):
    return (now or datetime.datetime.now(datetime.timezone.utc)).date()


def _item_text(item):
    return " ".join(str(item.get(k, "")) for k in ("creator", "name", "url", "id")).lower()


def _footage_date(item):
    """Explicit footage date: item['footage_date'], a YYYY-MM-DD token in the
    file name, or (for youtube/rss) the publish date in item['created']."""
    if item.get("footage_date"):
        return str(item["footage_date"])[:10]
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", str(item.get("name", "")))
    if m:
        return m.group(1)
    if item.get("kind") in ("youtube", "rss") and item.get("created"):
        return str(item["created"])[:10]
    return None


def match_campaign(item, roster):
    text = _item_text(item)
    for c in roster["campaigns"]:
        names = [c.get("creator", "")] + list(c.get("aliases") or [])
        if any(n and n.lower() in text for n in names):
            return c
    return None


def validate_item(item, roster, now=None):
    """Return (ok, reason, campaign). Refuses paused/ended/out-of-scope footage."""
    c = match_campaign(item, roster)
    if c is None:
        return False, "no live Tier A campaign / written permission covers this creator", None
    if c.get("status") != "accepting":
        return False, f"campaign {c['id']} status={c.get('status')} (not accepting)", c
    if not c.get("joined"):
        return False, f"campaign {c['id']} not joined yet on Content Rewards (join + link accounts, then set joined: true)", c
    end = c.get("end_date")
    if end and _today(now) > datetime.date.fromisoformat(str(end)):
        return False, f"campaign {c['id']} ended {end}", c
    budget = c.get("budget_remaining_usd")
    if budget is not None and float(budget) <= 0:
        return False, f"campaign {c['id']} budget exhausted", c
    allowed = [str(d) for d in (c.get("allowed_dates") or [])]
    if allowed:
        fd = _footage_date(item)
        if fd not in allowed:
            return False, (f"footage date {fd or 'unknown'} not in campaign {c['id']} "
                           f"allowed dates {allowed}"), c
    return True, f"covered by campaign {c['id']}", c


def urgent_campaigns(roster, now=None, within_days=7):
    """Joined+accepting campaigns ending within `within_days` (deadline risk)."""
    today=_today(now); out=[]
    for c in roster.get("campaigns",[]):
        if c.get("status")!="accepting" or not c.get("joined") or not c.get("end_date"):
            continue
        try: end=datetime.date.fromisoformat(str(c["end_date"]))
        except ValueError: continue
        if today <= end <= today+datetime.timedelta(days=within_days):
            out.append(c)
    return sorted(out, key=lambda c: str(c["end_date"]))


def gate_items(items, roster, now=None, log=print):
    """Filter auto-discovered items to campaign-covered footage; log skips.

    Muqeet's existing Google Drive inbox path is preserved exactly: Drive
    items (videos he uploads himself) pass through untouched, in original
    order, with no campaign gate, cap or caption changes. The Tier A gate
    applies only to the new automated discovery paths alongside it.
    """
    kept, seen = [], set()
    for it in items:
        dedup_key = it.get("id") or f"{it.get('creator','')}|{it.get('name','')}".lower()
        if dedup_key in seen:
            log(f"[tier-a] SKIP duplicate {it.get('name')}")
            continue
        seen.add(dedup_key)
        if it.get("kind") == "link" and it.get("link_validated"):
            # Link inbox pehle hi campaign/permission gate se guzar chuka hai
            # (factory.sources.validate_link_item); dobara naam-match gate
            # approved-creator permission wale link ko ghalat rok dega.
            it = dict(it)
            kept.append(it)
            log(f"[tier-a] KEEP (link inbox, validated) {it.get('name')}")
            continue
        if it.get("kind") == "drive":
            if os.environ.get("CAMPAIGN_ONLY") == "1":
                log(f"[tier-a] SKIP Drive (CAMPAIGN_ONLY run) {it.get('name')}")
                continue
            kept.append(it)
            log(f"[tier-a] KEEP (Drive inbox, unchanged) {it.get('name')}")
            continue
        ok, reason, c = validate_item(it, roster, now=now)
        if ok:
            it = dict(it)
            it["campaign_id"] = c["id"]
            it["creator"] = it.get("creator") or c["creator"]
            it["caption_requirements"] = list(c.get("caption_requirements") or [])
            it["submit_window_minutes"] = c.get("submit_window_minutes", 30)
            kept.append(it)
            log(f"[tier-a] KEEP {it.get('name')}: {reason}")
        else:
            log(f"[tier-a] SKIP {it.get('name')}: {reason}")
    # Campaign priority: urgent (near end_date) campaign sources first, then
    # other campaign sources interleaved, then Drive backlog in original
    # order. Drive ingestion itself is unchanged; only processing order
    # changes so a deadline campaign cannot starve behind a Drive backlog.
    urgent_ids = {c["id"] for c in urgent_campaigns(roster, now=now)}
    drive = [i for i in kept if i.get("kind") == "drive"]
    auto = [i for i in kept if i.get("kind") != "drive"]
    urgent = interleave([i for i in auto if i.get("campaign_id") in urgent_ids])
    rest = interleave([i for i in auto if i.get("campaign_id") not in urgent_ids])
    for i in urgent: i["campaign_priority"] = 0
    for i in rest: i["campaign_priority"] = 1
    # Drive items left untouched (sort_key defaults them to priority 2).
    return urgent + rest + drive


def interleave(items):
    """Round-robin by creator so one source/creator cannot flood the queue."""
    buckets, order = {}, []
    for it in items:
        key = (it.get("creator") or it.get("campaign_id") or "?").lower()
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(it)
    out = []
    while any(buckets.values()):
        for key in order:
            if buckets[key]:
                out.append(buckets[key].pop(0))
    return out


def apply_caption_requirements(clip, requirements):
    """Append campaign credit/hashtag requirements to a clip dict in-place."""
    clip = dict(clip)
    desc = clip.get("description", "") or ""
    tags = list(clip.get("hashtags") or [])
    for req in requirements or []:
        if req.startswith("#"):
            tag = req[1:]
            if tag.lower() not in [t.lower() for t in tags]:
                tags.append(tag)
        elif req.lower() not in desc.lower():
            desc = (desc + "\n\n" + req).strip()
    clip["description"] = desc
    clip["hashtags"] = tags
    return clip


def qc_clip(path, qc=None):
    """ffprobe QC gate. Returns (ok, reason). Refuses broken/silent/wrong-size clips."""
    qc = qc or {}
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format",
             "-of", "json", path],
            capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            return False, f"ffprobe failed: {r.stderr[-200:]}"
        data = json.loads(r.stdout)
    except Exception as ex:
        return False, f"ffprobe error: {ex}"
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        return False, "no video stream"
    if qc.get("require_audio", True) and audio is None:
        return False, "no audio stream (silent clip)"
    dur = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    if dur < qc.get("min_duration_sec", 18):
        return False, f"duration {dur:.1f}s below minimum"
    if dur > qc.get("max_duration_sec", 62):
        return False, f"duration {dur:.1f}s above maximum"
    w, h = int(video.get("width") or 0), int(video.get("height") or 0)
    if w < qc.get("min_width", 720) or h < qc.get("min_height", 1280):
        return False, f"resolution {w}x{h} below minimum"
    if h and abs((w / h) - (9 / 16)) > 0.05:
        return False, f"aspect {w}x{h} is not ~9:16"
    return True, f"qc ok {w}x{h} {dur:.1f}s audio={'yes' if audio else 'no'}"


def low_queue_alert(pending, roster, send_text, log=print):
    threshold = int(roster.get("settings", {}).get("low_queue_threshold", 3))
    if pending < threshold:
        msg = (f"NovaClip low queue: sirf {pending} unposted clips bache hain "
               f"(threshold {threshold}). Tier A campaign footage check karo / "
               f"naya campaign join karo.")
        log("[tier-a] " + msg)
        try:
            send_text(msg)
        except Exception as ex:
            log(f"[tier-a] telegram alert fail: {ex}")
        return True
    return False
