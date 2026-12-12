import os, json, math, shutil, hashlib, datetime, traceback, yaml
from factory import sources, transcribe, moments, render, publish

STATE = "state/processed.json"
WORK = "/tmp/work"


def load():
    with open(STATE) as f:
        s = json.load(f)
    for k in ("videos", "daily", "fails", "yt_daily"):
        s.setdefault(k, {})
    return s


def save(s):
    with open(STATE, "w") as f:
        json.dump(s, f, indent=1)


def plan_path(item_id):
    return "state/plans/" + hashlib.sha1(item_id.encode()).hexdigest()[:16] + ".json"


def dump(obj, path):
    with open(path, "w") as f:
        json.dump(obj, f)


def sort_key(cfg):
    def key(it):
        created = datetime.datetime.fromisoformat(it["created"].replace("Z", "+00:00"))
        return (it["name"].lower(), created) if cfg.get("queue_order") == "name" else (created, it["name"].lower())
    return key


def yt_enabled(cfg):
    return cfg.get("youtube_upload") and os.environ.get("YT_REFRESH_TOKEN")


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    cfg["clips_per_video"] = cfg["max_clips_per_day"] * cfg["days_per_video"]
    st = load()
    today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    budget = cfg["max_clips_per_day"] - st["daily"].get(today, 0)
    if budget <= 0:
        print("Aaj ka clip quota poora.")
        return
    os.makedirs("state/plans", exist_ok=True)
    items = sorted(sources.discover(cfg, st["videos"]), key=sort_key(cfg))
    print(f"Queue me {len(items)} video(s)")
    for it in items:
        if budget <= 0:
            break
        if st["fails"].get(it["id"], 0) >= 3:
            continue
        shutil.rmtree(WORK, ignore_errors=True)
        os.makedirs(WORK)
        pp = plan_path(it["id"])
        try:
            src, plan = None, None
            if os.path.exists(pp):
                plan = json.load(open(pp))
            else:
                print("Naya video, plan banate hain:", it["name"])
                src = sources.fetch(it, WORK, cfg)
                segs = transcribe.transcribe(src, cfg["whisper_model"], cfg["whisper_language"])
                if not segs:
                    raise RuntimeError("Transcript khali")
                clips = moments.pick(segs, cfg)
                if not clips:
                    raise RuntimeError("AI ko koi clip-worthy moment nahi mila")
                for c in clips:
                    c["words"] = [w for s in segs for w in s["words"]
                                  if w["s"] >= c["start"] - 0.05 and w["e"] <= c["end"] + 0.05]
                plan = {"name": it["name"], "clips": clips, "next": 0}
                dump(plan, pp)
                days = math.ceil(len(clips) / cfg["max_clips_per_day"])
                publish.send_text(f"Plan ready: {it['name']} -> {len(clips)} clips (~{days} din)")
            if src is None:
                src = sources.fetch(it, WORK, cfg)
            while plan["next"] < len(plan["clips"]) and budget > 0:
                c = plan["clips"][plan["next"]]
                c["credit"] = it["creator"]
                out = os.path.join(WORK, f"clip_{plan['next'] + 1}.mp4")
                render.render_clip(src, c["start"], c["end"], c["words"], out, cfg, WORK)
                publish.send_video(out, c)
                if yt_enabled(cfg) and st["yt_daily"].get(today, 0) < cfg["youtube_uploads_per_day"]:
                    try:
                        from factory import youtube_upload
                        youtube_upload.upload_private(out, c)
                        st["yt_daily"][today] = st["yt_daily"].get(today, 0) + 1
                    except Exception as ex:
                        publish.send_text(f"YouTube upload fail: {ex}")
                plan["next"] += 1
                budget -= 1
                st["daily"][today] = st["daily"].get(today, 0) + 1
                dump(plan, pp)
                save(st)
            if plan["next"] >= len(plan["clips"]):
                st["videos"][it["id"]] = {"name": it["name"], "clips": len(plan["clips"]), "date": today}
                save(st)
                os.remove(pp)
                sources.cleanup(it, cfg)
                publish.send_text(f"Video complete: {it['name']} (Drive se ab delete kar sakte ho)")
        except sources.NotReady as ex:
            print("Abhi ready nahi:", ex)
        except sources.Skip as ex:
            print("Skip:", ex)
            st["videos"][it["id"]] = {"name": it["name"], "clips": 0, "skipped": str(ex), "date": today}
            save(st)
        except Exception as ex:
            traceback.print_exc()
            st["fails"][it["id"]] = st["fails"].get(it["id"], 0) + 1
            save(st)
            try:
                publish.send_text(f"Factory error [{it['name']}]: {ex}")
            except Exception:
                pass
    shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
