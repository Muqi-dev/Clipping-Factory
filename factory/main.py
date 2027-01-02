import os, re, sys, json, math, time, shutil, hashlib, datetime, traceback, subprocess, yaml
from factory import sources, transcribe, moments, render, publish, schedule, cta, cover
from factory.errors import QuotaExceeded

_JD = lambda o: o.item() if hasattr(o, 'item') else str(o)

STATE = "state/processed.json"
def _atomic_json(obj, path, **kw):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, **kw)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

WORK = "/tmp/work"


def load():
    with open(STATE) as f:
        s = json.load(f)
    for k in ("videos", "daily", "fails"):
        s.setdefault(k, {})
    return s


def save(s):
    _atomic_json(s, STATE, indent=1, default=_JD)


def plan_path(item_id):
    return "state/plans/" + hashlib.sha1(item_id.encode()).hexdigest()[:16] + ".json"


def dump(obj, path):
    _atomic_json(obj, path, default=_JD)


def sort_key(cfg):
    def key(it):
        created = datetime.datetime.fromisoformat(it["created"].replace("Z", "+00:00"))
        base = (it["name"].lower(), created) if cfg.get("queue_order") == "name" else (created, it["name"].lower())
        return (it.get("campaign_priority", 1 if it.get("campaign_id") else 2),) + base
    return key


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {r.stderr[-300:]}")


def upload_asset(path, name):
    dst = os.path.join(os.path.dirname(path), name)
    shutil.copy(path, dst)
    try:
        gh("release", "view", "queue")
    except RuntimeError:
        gh("release", "create", "queue", "-t", "clip queue", "-n", "temporary storage for scheduled clips")
    gh("release", "upload", "queue", dst, "--clobber")


def main():
    cfg = yaml.safe_load(open("config.yaml"))
    cfg["max_clips_per_day"] = len(cfg["post_hours"])
    publish.check()
    try:
        key_err = moments.check_key(cfg)
    except QuotaExceeded as ex:
        print("Gemini quota khatam:", ex)
        publish.send_text("Gemini ki free quota abhi sab keys/models par khatam hai, is run me kuch process nahi hua "
                          "(kal dobara chalega). Hal: dusre Google project ki key GEMINI_API_KEY_2 secret me daalo.")
        return 0
    if key_err:
        print("ERROR:", key_err)
        publish.send_text("Factory ruki: " + key_err + " (naya key AI Studio se banao aur GitHub secret GEMINI_API_KEY update karo)")
        return 1
    st = load()
    today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    if st.get("fails_date") != today:          # har din failed videos ko dobara mauqa
        st["fails"], st["fails_date"] = {}, today
    sched = schedule.prune(schedule.load())
    schedule.save(sched)
    errors = 0
    done_msgs = []
    t0 = time.time()
    posted = json.load(open("state/posted.json")) if os.path.exists("state/posted.json") else {}
    pending = sum(1 for i in sched if not posted.get(i["file"], {}).get("done"))
    budget = max(0, cfg.get("render_buffer_clips", 9) - pending)     # posting alag pace par hoti hai; render sirf buffer bharta hai
    # Deadline-campaign reserve: a joined campaign ending within 7 days must
    # render even when the Drive backlog filled the buffer, otherwise its
    # clips can never post before the pool closes. CAMPAIGN_ONLY=1 forces it.
    urgent = False
    try:
        from factory import campaigns as _camp
        urgent = bool(_camp.urgent_campaigns(_camp.load_roster()))
    except Exception as ex:
        print("[campaign-priority] roster check failed:", ex)
    if urgent or os.environ.get("CAMPAIGN_ONLY") == "1":
        reserve = int(os.environ.get("CAMPAIGN_RESERVE_CLIPS", "6"))
        if budget < reserve:
            print(f"[campaign-priority] urgent campaign: render budget {budget} -> {reserve}")
            budget = reserve
    print(f"Queue me {pending} unposted clips, buffer {cfg.get('render_buffer_clips', 9)} -> render budget {budget}")
    if budget <= 0:
        print("Buffer bhara hua hai, aaj render nahi.")
        save(st)
        return 0
    os.makedirs("state/plans", exist_ok=True)
    items = sorted(sources.discover(cfg, st["videos"]), key=sort_key(cfg))
    print(f"Queue me {len(items)} video(s)")
    # Urgent deadline campaign: render ONLY campaign sources this run.
    # Drive backlog stays untouched for later runs (never deleted), but it
    # must not consume the reserved budget/slots before the pool closes.
    if urgent or os.environ.get("CAMPAIGN_ONLY") == "1":
        camp = [i for i in items if i.get("campaign_id")]
        if camp:
            print(f"[campaign-priority] urgent campaign: {len(camp)} campaign source(s) pehle, "
                  f"{len(items) - len(camp)} Drive/backlog agli run me")
            items = camp
    for it in items:
        if budget <= 0:
            break
        if (time.time() - t0) / 60 > cfg.get("max_runtime_minutes", 240):
            print("Waqt ki had (max_runtime_minutes), baqi videos agli run me.")
            break
        if st["fails"].get(it["id"], 0) >= 3:
            continue
        shutil.rmtree(WORK, ignore_errors=True)
        os.makedirs(WORK)
        pp = plan_path(it["id"])
        try:
            src, plan = None, None
            if os.path.exists(pp):
                try:
                    plan = json.load(open(pp))
                except (json.JSONDecodeError, UnicodeDecodeError) as ex:
                    bad = pp + ".bad"
                    os.replace(pp, bad)
                    print(f"Kharab plan quarantine: {bad} ({ex}); dobara plan banega")
                    plan = None
                if plan is not None:
                    cfg["_irl"] = plan.get("irl", False)
            if plan is None:
                print("Naya video, plan banate hain:", it["name"])
                src = sources.fetch(it, WORK, cfg)
                segs = transcribe.transcribe(src, cfg.get("whisper_model", "small"), cfg.get("whisper_language", "en"), cfg.get("whisper_prompt"))
                if not segs:
                    raise RuntimeError("Transcript khali")
                dur_min = segs[-1]["end"] / 60
                dur_min = float(dur_min)
                kw = "|".join(re.escape(k) + (r"\w*" if k == "stream" else "") for k in cfg.get("irl_keywords", []))
                irl = bool(kw and re.search(r"\b(" + kw + r")\b", it["name"].lower()))
                cfg["_irl"] = irl
                cfg["clips_per_video"] = max(3, min(cfg.get("max_clips_per_video", 80),
                                                    round(dur_min / cfg.get("irl_minutes_per_clip", 5))))
                print(f"Video {dur_min:.0f} min | irl/stream mode={irl} -> AI se max {cfg['clips_per_video']} clips maange")
                clips = moments.pick(segs, cfg, it["name"])
                if not clips:
                    st["videos"][it["id"]] = {"name": it["name"], "clips": 0, "skipped": "koi viral moment nahi", "date": today}
                    save(st)
                    sources.cleanup(it, cfg)
                    done_msgs.append(f"{it['name']}  (koi viral moment nahi mila, 0 clips)")
                    continue
                for c in clips:
                    c["words"] = [w for s in segs for w in s["words"]
                                  if w["s"] >= c["start"] - 0.05 and w["e"] <= c["end"] + 0.05]
                plan = {"name": it["name"], "clips": clips, "next": 0, "irl": bool(cfg.get("_irl", False))}
                dump(plan, pp)
                days = math.ceil(len(clips) / cfg["max_clips_per_day"])
                publish.send_text(f"Plan ready: {it['name']} -> {len(clips)} clips (~{days} din)")
            if src is None:
                src = sources.fetch(it, WORK, cfg)
            rendered_this_item = 0
            # One Drive source may not consume the whole run while an urgent
            # campaign waits; remaining plan clips stay for later runs.
            item_cap = 3 if (urgent and it.get("kind") == "drive") else 10**9
            while plan["next"] < len(plan["clips"]) and budget > 0 and rendered_this_item < item_cap:
                c = plan["clips"][plan["next"]]
                c["credit"] = it["creator"]
                out = os.path.join(WORK, f"clip_{plan['next'] + 1}.mp4")
                try:
                    render.render_clip(src, c["start"], c["end"], c["words"], out, cfg, WORK, c.get("hook") or c["title"], c.get("emojis"))
                    stamp = datetime.datetime.utcnow().isoformat()
                    name = "c" + hashlib.sha1(f"{it['id']}-{plan['next']}-{stamp}".encode()).hexdigest()[:12] + ".mp4"
                    upload_asset(out, name)
                    # P-B auto cover: best frame + 2-3 words. Fail ho to clip
                    # bina cover schedule hogi, automation kabhi nahi rukti.
                    cover_name = ""
                    try:
                        cover_path = cover.make_cover(out, c.get("hook") or "", c["title"],
                                                      os.path.join(WORK, "cover.jpg"), cfg)
                        if cover_path:
                            cover_name = name[:-4] + "-cover.jpg"
                            upload_asset(cover_path, cover_name)
                            print(f"[cover] {cover_name}: {cover.cover_text(c.get('hook') or '', c['title'])}")
                    except Exception as ex:
                        print("[cover] upload skip:", str(ex)[:200])
                        cover_name = ""
                except Exception as ex:           # ek kharab clip poori queue na roke
                    errors += 1
                    traceback.print_exc()
                    publish.send_text(f"Clip skip (render/upload fail) [{it['name']}] {c['title']}: {str(ex)[:400]}")
                    plan["next"] += 1
                    dump(plan, pp)
                    continue
                if it.get("campaign_id"):
                    due = schedule.assign_priority(cfg, sched)
                else:
                    due = schedule.assign(cfg, sched, 1)[0]
                desc, tags = c["description"], list(c["hashtags"])
                for req in (it.get("caption_requirements") or []):
                    if req.startswith("#"):
                        if req[1:].lower() not in [t.lower() for t in tags]:
                            tags.append(req[1:])
                    elif req.lower() not in desc.lower():
                        desc = (desc + "\n\n" + req).strip()
                sched.append({"file": name, "due": due, "title": c["title"], "description": desc,
                              "hashtags": tags, "credit": c.get("credit", ""), "cover": cover_name,
                              "campaign_id": it.get("campaign_id", ""),
                              "permission": it.get("permission", ""),
                              "pin_comment": cta.pin_comment(c["title"], c.get("credit", ""))})
                schedule.save(sched)
                if cfg.get("telegram_send_clips"):
                    publish.send_video(out, c)
                plan["next"] += 1
                rendered_this_item += 1
                budget -= 1
                st["daily"][today] = st["daily"].get(today, 0) + 1
                dump(plan, pp)
                save(st)
                print(f"Clip scheduled for {due} UTC: {c['title']}")
            if plan["next"] >= len(plan["clips"]):
                st["videos"][it["id"]] = {"name": it["name"], "clips": len(plan["clips"]), "date": today}
                save(st)
                os.remove(pp)
                sources.cleanup(it, cfg)
                done_msgs.append(f"{it['name']}  ({len(plan['clips'])} clips)")
        except QuotaExceeded as ex:
            print("Gemini quota khatam beech me:", ex)
            publish.send_text("Gemini quota beech run me khatam ho gayi; baqi videos kal. (GEMINI_API_KEY_2 se zyada quota mil sakti hai)")
            break
        except sources.NotReady as ex:
            # Includes YouTube bot-check: skip this source, keep rendering
            # the rest, and do not fail the run or burn a fail count.
            print("Abhi ready nahi (skip, run jaari):", ex)
        except sources.Skip as ex:
            print("Skip:", ex)
            st["videos"][it["id"]] = {"name": it["name"], "clips": 0, "skipped": str(ex), "date": today}
            save(st)
        except Exception as ex:
            if sources.is_bot_check(ex):
                print(f"YouTube bot-check skip [{it['name']}]: {ex}")
                continue
            errors += 1
            traceback.print_exc()
            st["fails"][it["id"]] = st["fails"].get(it["id"], 0) + 1
            save(st)
            publish.send_text(f"Factory error [{it['name']}]: {ex}")
    save(st)
    if done_msgs:
        publish.send_text("Ye videos poori process ho gayi (clips ban kar posting queue me hain). Drive se ab delete kar sakte ho:\n"
                          + "\n".join(f"{i}) {m}" for i, m in enumerate(done_msgs, 1)))
    shutil.rmtree(WORK, ignore_errors=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
