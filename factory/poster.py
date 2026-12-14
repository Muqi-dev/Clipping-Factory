import os, sys, json, datetime, subprocess, traceback, yaml
from factory import schedule, platforms, publish

POSTED = "state/posted.json"
DL = "/tmp/clips"


def load_posted():
    return json.load(open(POSTED)) if os.path.exists(POSTED) else {}


def save_posted(p):
    with open(POSTED, "w") as f:
        json.dump(p, f, indent=1)


def enabled(cfg):
    on, pf = [], cfg.get("platforms", {})
    if pf.get("youtube") and os.environ.get("YT_REFRESH_TOKEN"):
        on.append("youtube")
    if pf.get("facebook") and os.environ.get("FB_PAGE_ID") and os.environ.get("META_PAGE_TOKEN"):
        on.append("facebook")
    if pf.get("instagram") and os.environ.get("IG_USER_ID") and os.environ.get("META_PAGE_TOKEN"):
        on.append("instagram")
    if pf.get("tiktok") and os.environ.get("BUFFER_API_KEY"):
        on.append("tiktok")
    return on


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1]}: {r.stderr[-300:]}")
    return r.stdout


def post_one(p, path, clip, it, cfg):
    if p == "youtube":
        return platforms.youtube(path, clip, cfg.get("youtube_privacy", "public"))
    if p == "tiktok":
        return platforms.tiktok(path, clip, it["due"])
    return getattr(platforms, p)(path, clip)


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    plats = enabled(cfg)
    items = schedule.load()
    posted = {k: v for k, v in load_posted().items() if any(i["file"] == k for i in items)}
    nowdt = datetime.datetime.now(datetime.timezone.utc)
    now, today = nowdt.strftime(schedule.FMT), nowdt.strftime("%Y-%m-%d")
    os.makedirs(DL, exist_ok=True)
    errors, clips_posted = 0, 0
    limit = cfg.get("max_posts_per_run", 1)
    print("Platforms:", plats, "| now:", now, "| limit/run:", limit)
    for it in sorted(items, key=lambda i: i["due"]):
        if it["due"] > now or clips_posted >= limit:
            break
        rec = posted.setdefault(it["file"], {"done": {}, "tries": {}})
        if rec.get("tries_date") != today:          # har din failed platforms ko dobara mauqa
            rec["tries"], rec["tries_date"] = {}, today
        pending = [p for p in plats if p not in rec["done"] and rec["tries"].get(p, 0) < 3]
        if not pending:
            continue
        path = os.path.join(DL, it["file"])
        if not os.path.exists(path):
            gh("release", "download", "queue", "-p", it["file"], "-D", DL, "--clobber")
        clip = {"title": it["title"], "description": it["description"], "hashtags": it["hashtags"],
                "credit": it.get("credit", ""), "file": it["file"]}
        ok_any = False
        for p in pending:
            try:
                rec["done"][p] = str(post_one(p, path, clip, it, cfg))
                ok_any = True
                print(f"POSTED {p}: {it['title']}")
            except Exception as ex:
                errors += 1
                rec["tries"][p] = rec["tries"].get(p, 0) + 1
                traceback.print_exc()
                publish.send_text(f"Post fail [{p}] {it['title']}: {str(ex)[:600]}")
            save_posted(posted)
        if ok_any:
            clips_posted += 1
        if plats and all(p in rec["done"] for p in plats) and not rec.get("asset_deleted"):
            try:
                gh("release", "delete-asset", "queue", it["file"], "-y")
                rec["asset_deleted"] = True
            except Exception as ex:
                print("asset delete fail:", ex)
    save_posted(posted)
    # schedule me na rahi purani files release se hata do
    try:
        names = gh("release", "view", "queue", "--json", "assets", "-q", ".assets[].name").split()
        keep = {i["file"] for i in items}
        for n in names:
            if n not in keep:
                gh("release", "delete-asset", "queue", n, "-y")
    except Exception as ex:
        print("cleanup skip:", str(ex)[:120])
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
