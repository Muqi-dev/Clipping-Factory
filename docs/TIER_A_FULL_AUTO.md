# NovaClip Tier A full-auto (handler runbook)

Muqeet wants hands-off operation with viral creators. The safe way to satisfy
that: the system automatically uses viral creators **only** when a live
clipping campaign or written permission covers the exact footage, and logs /
skips everyone else. No campaign/permission = no clip, however viral.

## What is automated now (branch `tier-a-full-auto`)
- `campaigns.yaml` — roster of live Tier A campaigns (Lacy, Emiru, Nogla,
  SypherPK, Silky) plus paused/closed ones (TJR, CORE, IShowSpeed) the gate
  refuses. Fields: status, joined, campaign/rules URLs, budget, rate,
  end date, allowed footage/dates, caption requirements, submit window.
- `factory/campaigns.py` — preflight gate (accepting + joined + in-date +
  budget + allowed footage date), per-creator interleaving, caption
  requirements, ffprobe QC (duration/resolution/aspect/audio), low-queue
  Telegram alert.
- `factory/main_tier_a.py` — wraps the existing factory: gated automated discovery alongside the existing Drive inbox: Drive items
  pass through untouched in original order (no gate/cap/QC/caption changes),
  while YouTube/RSS/Dropbox auto-discovery is campaign-gated, max 3 clips
  per campaign source, campaign credit/hashtags appended, QC before queue
  for campaign clips, low-queue Telegram alert after the run.
- `factory/poster_tier_a.py` — log-only QC before posting (never blocks the
  existing Drive queue; hard QC refusal is at render time for campaign clips).
- `factory/preflight.py` + `.github/workflows/campaign-preflight.yml` —
  twice-daily dry run; Telegram alert if no campaign is usable or queue is low.
- Workflows `factory.yml` / `poster.yml` now call the Tier A entrypoints.

## What Muqeet still must do (one-time, per campaign)
1. Join each campaign on Content Rewards (free) and link TikTok/Instagram/
   YouTube accounts. Joining/sign-up is deliberately not automated.
2. Read the campaign rules page. Drive uploads keep working exactly as
   before for anything Muqeet chooses to upload; for campaign credit, name
   files `CreatorName - YYYY-MM-DD description.mp4` so the footage date is
   provable, or let YouTube/RSS discovery find allowed footage.
3. Flip `joined: true` for that campaign in `campaigns.yaml` (or tell Muse).
4. After each post, submit the clip link in the campaign within the submit
   window (usually 30 minutes) — no public Content Rewards API was found, so
   submission stays manual; the Telegram post report is the cue.
5. Recheck campaign status/budget before relying on it: budgets change
   hourly, Lacy's pool ends 2026-12-21, SypherPK had only $215 left on
   2026-12-19. Update `campaigns.yaml` when a campaign pauses/ends; the gate
   then stops that creator automatically.

## Risks
- Campaign permission covers only the brief's footage/platforms while it
  runs; posting outside that scope reopens copyright/reused-content risk.
- Existing queued clips made without campaign coverage will still post via
  the poster (QC only) unless Muqeet clears the queue — decide before merge.
- yt-dlp downloads and platform posting remain subject to platform terms;
  keep credit/caption requirements and cleared music only.

## One shared queue (Muqeet's queue design)
Both sources feed the SAME queue: (1) Tier A campaign clips and (2) Drive
uploads processed by the existing Drive path. `main_tier_a` wraps the
existing factory, so campaign clips are rendered into the same
`state/schedule.json`, assigned the same existing US Eastern slots
(12:00/16:00/20:00 ET, Facebook 12:00/20:00) by the existing
`schedule.assign`, share the same render buffer (9 unposted clips), and are
posted by the existing poster pace (max 1 clip per run, daily slot
allowance). Campaign clips never post immediately and have no separate
schedule.

Queue ordering: Drive items keep their original discovery order and are
processed first (Drive path unchanged); campaign items follow, interleaved
round-robin by creator so one creator cannot flood the queue. Dedup is by
source item id (existing `state/processed.json` plus in-run dedup), and
campaign sources are capped at 3 clips per source video. Within the queue,
posting order is strictly by assigned slot time (`due`), oldest first.
