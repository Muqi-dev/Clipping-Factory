import os, sys, json, datetime, subprocess, traceback, yaml
from zoneinfo import ZoneInfo
from factory import schedule, platforms, publish

POSTED = "state/posted.json"
DL = "/tmp/clips"
SECRETS = {"youtube": "YT_REFRESH_TOKEN", "facebook": "FB_PAGE_ID + META_PAGE_TOKEN",
           "instagram": "IG_USER_ID + META_PAGE_TOKEN", "tiktok": "BUFFER_API_KEY"}
LABEL = {"youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram", "tiktok": "TikTok"}


def load_posted():
    return json.load(open(POSTED)) if os.path.exists(POSTED) else {}


def save_posted(p):
    with open(POSTED, "w") as f:
        json.dump(p, f, indent=1)


def enabled(cfg):
    on, missing, pf = [], [], cfg.get("platforms", {})
    have = {
        "youtube": bool(os.environ.get("YT_REFRESH_TOKEN") and os.environ.get("YT_CLIENT_ID") and os.environ.get("YT_CLIENT_SECRET")),
        "facebook": bool(os.environ.get("FB_PAGE_ID") and os.environ.get("META_PAGE_TOKEN")),
        "instagram": bool(os.environ.get("IG_USER_ID") and os.environ.get("META_PAGE_TOKEN")),
        "tiktok": bool(os.environ.get("BUFFER_API_KEY")),
    }
    for p in ("youtube", "facebook", "instagram", "tiktok"):
        if pf.get(p):
            (on if have[p] else missing).append(p)
    return on, missing


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1]}: {r.stderr[-300:]}")
    return r.stdout


def allowed(p, it, cfg):
    """platform_hours: kuch platforms (jaise Facebook) sirf chune hue slots par post karein."""
    ph = (cfg.get("platform_hours") or {}).get(p)
    if not ph:
        return True
    dt = datetime.datetime.strptime(it["due"], schedule.FMT).replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(ZoneInfo(cfg["timezone"])).strftime("%H:%M") in ph


def post_one(p, path, clip, it, cfg):
    if p == "youtube":
        return platforms.youtube(path, clip, cfg.get("youtube_privacy", "public"))
    if p == "tiktok":
        return platforms.tiktok(path, clip, it["due"])
    return getattr(platforms, p)(path, clip)


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    plats, missing = enabled(cfg)
    items = sorted(schedule.load(), key=lambda i: i["due"])
    # same file ke duplicate entries: sirf aakhri "live", purani superseded; har entry ka alag record key
    seen = {}
    for it in items:
        seen.setdefault(it["file"], []).append(it)
    for f, lst in seen.items():
        for i, it in enumerate(lst):
            it["_key"] = f if i == 0 else f"{f}#{i}"
            it["_superseded"] = i < len(lst) - 1
    keys = {i["_key"] for i in items}
    posted = {k: v for k, v in load_posted().items() if k in keys}
    nowdt = datetime.datetime.now(datetime.timezone.utc)
    now, today = nowdt.strftime(schedule.FMT), nowdt.strftime("%Y-%m-%d")
    os.makedirs(DL, exist_ok=True)
    errors, clips_posted = 0, 0
    limit = cfg.get("max_posts_per_run", 1)
    print("Platforms:", plats, "| secret missing for:", [f"{m} ({SECRETS[m]})" for m in missing], "| now:", now)
    for it in items:
        if it["due"] > now or clips_posted >= limit:
            break
        if it["_superseded"]:
            continue
        rec = posted.setdefault(it["_key"], {"done": {}, "tries": {}})
        if rec.get("missing"):
            continue
        if rec.get("tries_date") != today:
            rec["tries"], rec["tries_date"] = {}, today
        pending = [p for p in plats if allowed(p, it, cfg) and p not in rec["done"] and rec["tries"].get(p, 0) < 3]
        if not pending:
            continue
        path = os.path.join(DL, it["file"])
        if not os.path.exists(path):
            try:
                gh("release", "download", "queue", "-p", it["file"], "-D", DL, "--clobber")
            except Exception as ex:
                if "no assets match" in str(ex):
                    rec["missing"] = True            # asset release me nahi: is clip ko chhod do, baqi queue chalti rahe
                    publish.send_text(f"Clip skip (file release me nahi mili): {it['title']}")
                else:
                    print("download error (agli run me dobara):", str(ex)[:200])
                save_posted(posted)
                continue
        clip = {"title": it["title"], "description": it["description"], "hashtags": it["hashtags"],
                "credit": it.get("credit", ""), "file": it["file"]}
        errs, ok_any = {}, False
        for p in pending:
            try:
                rec["done"][p] = str(post_one(p, path, clip, it, cfg))
                ok_any = True
                print(f"POSTED {p}: {it['title']}")
            except Exception as ex:
                errors += 1
                rec["tries"][p] = rec["tries"].get(p, 0) + 1
                errs[p] = str(ex)[:350]
                traceback.print_exc()
            save_posted(posted)
        # ---- Telegram status report: kahan post hui, kahan nahi ----
        lines = [("OK " if not errs else "PARTIAL " if ok_any else "FAILED ") + it["title"]]
        for p in plats:
            if not allowed(p, it, cfg):
                lines.append(f"  [--]   {LABEL[p]}: is slot par post nahi (platform_hours)")
            elif p in rec["done"]:
                lines.append(f"  [OK]   {LABEL[p]}: {platforms.link_for(p, rec['done'][p])}")
            elif p in errs:
                lines.append(f"  [FAIL] {LABEL[p]} (try {rec['tries'][p]}/3): {errs[p]}")
            else:
                lines.append(f"  [WAIT] {LABEL[p]}: aaj ki tries khatam, kal dobara")
        for m in missing:
            lines.append(f"  [SKIP] {LABEL[m]}: secret nahi mila ({SECRETS[m]})")
        publish.send_clip_report(path, "\n".join(lines))
        if ok_any:
            clips_posted += 1
        if plats and all(p in rec["done"] for p in plats if allowed(p, it, cfg)) and not rec.get("asset_deleted"):
            if not any(o["file"] == it["file"] and o is not it and not o["_superseded"] for o in items):
                try:
                    gh("release", "delete-asset", "queue", it["file"], "-y")
                    rec["asset_deleted"] = True
                except Exception as ex:
                    print("asset delete fail:", ex)
    save_posted(posted)
    try:
        names = gh("release", "view", "queue", "--json", "assets", "-q", ".assets[].name").split()
        keep = {i["file"] for i in items}
        for n in names:
            if n not in keep:
                gh("release", "delete-asset", "queue", n, "-y")
    except Exception as ex:
        print("cleanup skip:", str(ex)[:120])
    return 1 if errors else 0


def safe_main():
    try:
        return main()
    except Exception as ex:                        # kuch bhi ho, Telegram par khabar aur state save
        traceback.print_exc()
        publish.send_text(f"Auto Poster crash: {str(ex)[:500]}")
        return 1


if __name__ == "__main__":
    sys.exit(safe_main())
