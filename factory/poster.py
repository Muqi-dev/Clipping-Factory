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
    on = []
    pf = cfg.get("platforms", {})
    if pf.get("youtube") and os.environ.get("YT_REFRESH_TOKEN"):
        on.append("youtube")
    if pf.get("facebook") and os.environ.get("FB_PAGE_ID") and os.environ.get("META_PAGE_TOKEN"):
        on.append("facebook")
    if pf.get("instagram") and os.environ.get("IG_USER_ID") and os.environ.get("META_PAGE_TOKEN"):
        on.append("instagram")
    return on


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1]}: {r.stderr[-300:]}")


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    plats = enabled(cfg)
    items = schedule.load()
    posted = load_posted()
    posted = {k: v for k, v in posted.items() if any(i["file"] == k for i in items)}
    now = datetime.datetime.now(datetime.timezone.utc).strftime(schedule.FMT)
    os.makedirs(DL, exist_ok=True)
    errors = 0
    print("Platforms:", plats, "| now:", now)
    for it in sorted(items, key=lambda i: i["due"]):
        if it["due"] > now:
            break
        rec = posted.setdefault(it["file"], {"done": {}, "tries": {}})
        pending = [p for p in plats if p not in rec["done"] and rec["tries"].get(p, 0) < 3]
        if pending:
            path = os.path.join(DL, it["file"])
            if not os.path.exists(path):
                gh("release", "download", "queue", "-p", it["file"], "-D", DL, "--clobber")
            clip = {"title": it["title"], "description": it["description"], "hashtags": it["hashtags"],
                    "credit": it.get("credit", "")}
            for p in pending:
                try:
                    rec["done"][p] = str(getattr(platforms, p)(path, clip) if p != "youtube"
                                         else platforms.youtube(path, clip, cfg.get("youtube_privacy", "public")))
                    print(f"POSTED {p}: {it['title']}")
                except Exception as ex:
                    errors += 1
                    rec["tries"][p] = rec["tries"].get(p, 0) + 1
                    traceback.print_exc()
                    publish.send_text(f"Post fail [{p}] {it['title']}: {str(ex)[:300]}")
                save_posted(posted)
        finished = all(p in rec["done"] or rec["tries"].get(p, 0) >= 3 for p in plats)
        if plats and finished and not rec.get("asset_deleted"):
            try:
                gh("release", "delete-asset", "queue", it["file"], "-y")
                rec["asset_deleted"] = True
            except Exception as ex:
                print("asset delete fail:", ex)
    save_posted(posted)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
