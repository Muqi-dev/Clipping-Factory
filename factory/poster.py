import os, sys, json, datetime, subprocess, traceback, yaml
from zoneinfo import ZoneInfo
from factory import schedule, platforms, publish, cta
from factory.errors import Blocked

POSTED = "state/posted.json"
DL = "/tmp/clips"
MAX_TOTAL_FAILS = 6
SECRETS = {"youtube": "YT_REFRESH_TOKEN", "facebook": "FB_PAGE_ID + META_PAGE_TOKEN",
           "instagram": "IG_USER_ID + META_PAGE_TOKEN", "tiktok": "BUFFER_API_KEY"}
LABEL = {"youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram", "tiktok": "TikTok"}


def load_posted():
    return json.load(open(POSTED)) if os.path.exists(POSTED) else {}


def save_posted(p):
    tmp = POSTED + ".tmp"
    with open(tmp, "w") as f:
        json.dump(p, f, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, POSTED)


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


def target_plats(it, plats):
    """Per-video platforms: jo platform direct post ho chuki, queue wahan dobara nahi bhejti."""
    want = it.get("platforms")
    return [x for x in plats if not want or x in want]


def maybe_delete(it, rec, items, plats, cfg):
    plats = target_plats(it, plats)
    if plats and not rec.get("asset_deleted") and all(
            (p in rec["done"] or rec["gave_up"].get(p) or not allowed(p, it, cfg)) for p in plats):
        if not any(o["file"] == it["file"] and o is not it and not o["_superseded"] for o in items):
            try:
                gh("release", "delete-asset", "queue", it["file"], "-y")
                if it.get("cover"):
                    try:
                        gh("release", "delete-asset", "queue", it["cover"], "-y")
                    except Exception:
                        pass
                rec["asset_deleted"] = True
            except Exception as ex:
                print("asset delete fail:", ex)


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    plats, missing = enabled(cfg)
    items = sorted(schedule.load(), key=lambda i: i["due"])
    seen = {}
    for it in items:
        seen.setdefault(it["file"], []).append(it)
    for f, lst in seen.items():
        for i, it in enumerate(lst):
            it["_key"] = f if i == 0 else f"{f}#{i}"
            it["_superseded"] = i < len(lst) - 1
    keys = {i["_key"] for i in items}
    posted = {k: v for k, v in load_posted().items() if k in keys or k == "_meta"}

    nowdt = datetime.datetime.now(datetime.timezone.utc)
    now = nowdt.strftime(schedule.FMT)
    tz = ZoneInfo(cfg["timezone"])
    now_et = nowdt.astimezone(tz)
    today, hhmm = now_et.strftime("%Y-%m-%d"), now_et.strftime("%H:%M")
    meta = posted.get("_meta", {})
    if meta.get("date") != today:
        meta = {"date": today, "count": 0, "blocked": {}}
    posted["_meta"] = meta
    slots_passed = sum(1 for s in cfg["post_hours"] if s <= hhmm)
    allowance = slots_passed - meta["count"]            # roz sirf len(post_hours) posts, har slot par ek
    # ek file ek platform par ek hi baar (duplicate entries se dobara post nahi)
    file_done = {}
    for k, rec in posted.items():
        if k != "_meta":
            for p, v in rec.get("done", {}).items():
                file_done.setdefault(k.split("#")[0], {})[p] = v

    expire_cut = (nowdt - datetime.timedelta(days=cfg.get("expire_days", 7))).strftime(schedule.FMT)
    os.makedirs(DL, exist_ok=True)
    errors, clips_posted = 0, 0
    limit = cfg.get("max_posts_per_run", 1)
    print("Platforms:", plats, "| secret missing:", [f"{m} ({SECRETS[m]})" for m in missing], "| now ET:", today, hhmm,
          "| slots passed:", slots_passed, "| posted today:", meta["count"], "| allowance:", allowance)
    for it in items:
        if it["due"] > now or clips_posted >= limit or allowance <= 0:
            break
        if it["_superseded"] or it["due"] < expire_cut:
            continue
        if not (it.get("campaign_id") or it.get("permission")):
            # Permission/campaign-covered footage hi post hogi; purani non-permitted queue
            # (Speed/Tyson waghera) schedule me rehti hai, delete nahi hoti, post nahi hoti.
            print(f"SKIP no-permission: {it['file']} {it.get('title','')}")
            continue
        rec = posted.setdefault(it["_key"], {"done": {}, "tries": {}})
        rec.setdefault("fails", {})
        rec.setdefault("gave_up", {})
        if rec.get("missing"):
            continue
        for p, v in file_done.get(it["file"], {}).items():
            rec["done"].setdefault(p, v)
        if rec.get("tries_date") != today:
            rec["tries"], rec["tries_date"] = {}, today

        def active(p):
            return plats and allowed(p, it, cfg) and p not in rec["done"] and not rec["gave_up"].get(p)

        pending = [p for p in target_plats(it, plats) if active(p) and rec["tries"].get(p, 0) < 3 and not meta["blocked"].get(p)]
        if not pending:
            maybe_delete(it, rec, items, plats, cfg)
            continue
        path = os.path.join(DL, it["file"])
        if not os.path.exists(path):
            try:
                gh("release", "download", "queue", "-p", it["file"], "-D", DL, "--clobber")
            except Exception as ex:
                if "no assets match" in str(ex):
                    rec["missing"] = True
                    publish.send_text(f"Clip skip (file release me nahi mili): {it['title']}")
                else:
                    print("download error (agli run me dobara):", str(ex)[:200])
                save_posted(posted)
                continue
        # P-B: cover local bhi lao taake YouTube thumbnail lag sake (IG cover_url
        # se leta hai). Download fail ho to post phir bhi chalega.
        cover_path = ""
        if it.get("cover"):
            cover_path = os.path.join(DL, it["cover"])
            if not os.path.exists(cover_path):
                try:
                    gh("release", "download", "queue", "-p", it["cover"], "-D", DL, "--clobber")
                except Exception as ex:
                    print("cover download skip:", str(ex)[:160])
                    cover_path = ""
        clip = {"title": it["title"], "description": it["description"], "hashtags": it["hashtags"],
                "credit": it.get("credit", ""), "file": it["file"], "cover": it.get("cover", ""),
                "cover_path": cover_path if cover_path and os.path.exists(cover_path) else "",
                "pin_comment": it.get("pin_comment") or cta.pin_comment(it["title"], it.get("credit", ""))}
        errs, blocked_now, ok_any = {}, {}, False
        for p in pending:
            try:
                rec["done"][p] = str(post_one(p, path, clip, it, cfg))
                file_done.setdefault(it["file"], {})[p] = rec["done"][p]
                # CTA comment (sawal + follow): best-effort, fail ho to post phir bhi OK.
                # Pin API se nahi hota; comment lag jata hai, caption CTA har jagah hai.
                if p in ("youtube", "facebook", "instagram") and not rec.get("cta_comment", {}).get(p):
                    try:
                        platforms.comment(p, rec["done"][p], clip["pin_comment"])
                        rec.setdefault("cta_comment", {})[p] = True
                        print(f"CTA comment {p}: OK")
                    except Exception as cex:
                        print(f"CTA comment {p} skip: {str(cex)[:160]}")
                ok_any = True
                print(f"POSTED {p}: {it['title']}")
            except Blocked as ex:
                meta["blocked"][p] = True
                blocked_now[p] = str(ex)[:200]
                print(f"BLOCKED {p} aaj ke liye:", str(ex)[:200])
            except Exception as ex:
                errors += 1
                rec["tries"][p] = rec["tries"].get(p, 0) + 1
                rec["fails"][p] = rec["fails"].get(p, 0) + 1
                meta.setdefault("pfail", {})[p] = meta.get("pfail", {}).get(p, 0) + 1
                if meta["pfail"][p] >= 3:                 # aaj 3 baar fail => aaj is platform ko aur na chhedo
                    meta["blocked"][p] = True
                if rec["fails"][p] >= MAX_TOTAL_FAILS:
                    rec["gave_up"][p] = True
                errs[p] = str(ex)[:300]
                traceback.print_exc()
            save_posted(posted)
        lines = [("OK " if not errs else "PARTIAL " if ok_any else "FAILED ") + it["title"]]
        for p in target_plats(it, plats):
            if not allowed(p, it, cfg):
                lines.append(f"  [--]   {LABEL[p]}: is slot par post nahi (platform_hours)")
            elif p in rec["done"]:
                lines.append(f"  [OK]   {LABEL[p]}: {platforms.link_for(p, rec['done'][p])}")
            elif p in blocked_now or meta["blocked"].get(p):
                lines.append(f"  [WAIT] {LABEL[p]}: aaj ki daily limit poori, kal dobara ({blocked_now.get(p, '')[:120]})")
            elif rec["gave_up"].get(p):
                lines.append(f"  [GAVE UP] {LABEL[p]}: {MAX_TOTAL_FAILS} baar fail, ab chhod di: {errs.get(p, '')}")
            elif p in errs:
                lines.append(f"  [FAIL] {LABEL[p]} (try {rec['tries'][p]}/3): {errs[p]}")
            else:
                lines.append(f"  [WAIT] {LABEL[p]}: aaj ki tries khatam, kal dobara")
        for m in missing:
            lines.append(f"  [SKIP] {LABEL[m]}: secret nahi mila ({SECRETS[m]})")
        publish.send_clip_report(path, "\n".join(lines))
        if ok_any:
            clips_posted += 1
            meta["count"] += 1
            allowance -= 1
        maybe_delete(it, rec, items, plats, cfg)
    save_posted(posted)
    try:
        names = gh("release", "view", "queue", "--json", "assets", "-q", ".assets[].name").split()
        keep = {i["file"] for i in items if i["due"] >= expire_cut}
        keep |= {i["cover"] for i in items if i.get("cover") and i["due"] >= expire_cut}
        for n in names:
            if n not in keep:
                gh("release", "delete-asset", "queue", n, "-y")
    except Exception as ex:
        print("cleanup skip:", str(ex)[:120])
    return 1 if errors else 0


def safe_main():
    try:
        return main()
    except Exception as ex:
        traceback.print_exc()
        publish.send_text(f"Auto Poster crash: {str(ex)[:500]}")
        return 1


if __name__ == "__main__":
    sys.exit(safe_main())
