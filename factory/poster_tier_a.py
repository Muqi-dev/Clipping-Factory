"""Tier A poster entrypoint: log ffprobe QC right before posting.

Run instead of `python -m factory.poster`. QC here is log-only so the
existing Drive-inbox queue keeps posting exactly as before (schedule entries
do not yet carry campaign_id, so legacy and campaign clips cannot be told
apart at post time); the hard QC refusal happens at render time for campaign
clips in main_tier_a. After a successful post the existing Telegram report
is the cue to submit the clip link to the Content Rewards campaign within
its submit window (no public API found).
"""
import sys

from factory import campaigns, platforms, poster

ROSTER = campaigns.load_roster()
QC = ROSTER.get("settings", {}).get("qc")


def _qc_post_one(p, path, clip, it, cfg):
    ok, reason = campaigns.qc_clip(path, QC)
    print(f"[tier-a] pre-post QC {'ok' if ok else 'WARNING'} {path}: {reason}")
    return poster._tier_a_orig_post_one(p, path, clip, it, cfg)


def install():
    if getattr(poster, "_tier_a_installed", False):
        return
    poster._tier_a_orig_post_one = poster.post_one
    poster.post_one = _qc_post_one
    poster._tier_a_installed = True


if __name__ == "__main__":
    install()
    sys.exit(poster.safe_main())
