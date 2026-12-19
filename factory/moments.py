import os, json, re, time, requests
from factory.errors import QuotaExceeded

PROMPT = """You are a top short-form video editor and viral title writer (TikTok / Reels / Shorts) for a US audience.
Below is a timestamped transcript (seconds) of a long video.
First decide the VIDEO TYPE:
 - "seated": a podcast/interview/talk where people sit in one place.
 - "irl": the person is moving (walking, travelling, many locations) and interacting with different people / doing tasks / live-stream style.
Pick ONLY moments that can genuinely go viral. A moment qualifies if it is:
 1. HIGH ENERGY - shouting/hype, crying-laughing, intense reaction, the peak of a wild story, big surprise.
 2. CONTROVERSIAL / HOT TAKE - a bold opinion people will argue about or share.
 3. HEART-TOUCHING real-life advice or an honest emotional moment - struggle, lesson learned, vulnerability.
How many clips:
 - seated: only the best few, at most {seated_max} (at least 1 is expected, even if the video is weak).
 - irl: MANY clips, up to {n}: one for each distinct interaction, person or location that has a funny, shocking, emotional
   or high-energy moment. Prefer VARIETY (different people and places) over several clips from one scene.
Rules:
- Each clip must be {lo}-{hi} seconds long, make sense on its own, open with a strong hook, end on a complete thought.
- Clips must not overlap. Spread the picks across the whole video.
- Prefer moments where ONE person is speaking powerfully. Do NOT start a clip on the interviewer/host asking a question.
- score = 1-10 how likely it is to go viral. Prefer clips scoring {min_score} or higher, but ALWAYS return at least your single best moment.
- Return ONLY a JSON object:
  {{"video_type": "seated or irl", "clips": [
    {{"start": seconds, "end": seconds, "score": 1-10,
      "title": "...", "hook": "...", "description": "...", "hashtags": ["5 to 8 tags without #"],
      "emojis": [{{"at": seconds_inside_the_clip, "emoji": "🔥"}}]}} ]}}
- TITLE: fresh, scroll-stopping title for THIS clip based on what happens in it (never reuse the file name). Max 70 chars.
  Use curiosity, emotion, a surprising detail or a question, and real names when known. Must stay truthful to the clip.
- HOOK: 3-8 punchy words shown on screen at the start (not the same as the title).
- EMOJIS: 2-5 light, relevant emojis timed to what is being said at that moment (laugh, fire for hype, shocked face,
  money bag for money, heart for emotional...). At most one per sentence, never the same emoji twice in a row.
- Write everything in English (unless the video is clearly not English).
- If the main guest/speaker/creator is identifiable (from the file name or transcript), include their NAME
  in the title naturally and as a hashtag. Never invent names.

{extra}VIDEO FILE NAME (context only, do not copy it as the title): {name}

TRANSCRIPT:
{t}
"""

REFINE_PROMPT = """You are editing viral shorts from a long video for a US audience.
For EACH candidate clip below (with the transcript around it, times in seconds) choose the FINAL start and end so that:
1. The clip opens on the speaker's strongest, most attention-grabbing line (a cold open). Cut away any interviewer/host
   question, setup, greeting or filler before it. Keep a question ONLY if the answer is meaningless without it, and then
   keep just the shortest part of the question that is needed.
2. It ends right after the punchline / payoff / emotional peak (no trailing small talk, no next question).
3. Final length is 15-60 seconds.
4. Set "keep" to false unless the clip is genuinely HIGH ENERGY, a CONTROVERSIAL hot take, or emotionally powerful real-life advice.
Use times that appear in the transcript. Return ONLY a JSON array with one object per candidate:
[{{"i": 0, "start": seconds, "end": seconds, "keep": true}}, ...]

{blocks}
"""


def _keys():
    ks = [os.environ.get("GEMINI_API_KEY", ""), os.environ.get("GEMINI_API_KEY_2", "")]
    return [k.strip().strip("\"'") for k in ks if k and k.strip()]


def _extra(cfg):
    if not cfg.get("_irl"):
        return ""
    return ("NOTE: the file name suggests an IRL / live-stream style video. Skip idle time, chat reading and filler. "
            "Clips may be driven by what happens on screen, not only by speech.\n\n")


def _retry_delay(text):
    m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', text)
    return float(m.group(1)) if m else None


def _call(cfg, prompt, tiny=False):
    """Har key x har model try. 429 (quota) par agla model/key. Timeout par dobara. Sab 429 => QuotaExceeded."""
    models = cfg.get("gemini_models") or [cfg["gemini_model"]]
    body = ({"contents": [{"parts": [{"text": "Reply with OK"}]}], "generationConfig": {"maxOutputTokens": 16}} if tiny else
            {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}})
    keys = _keys()
    if not keys:
        raise RuntimeError("GEMINI_API_KEY secret khali hai")
    last, combos, quota_hits = "", 0, 0
    for ki, key in enumerate(keys):
        for model in models:
            combos += 1
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            hit_quota = False
            for attempt in range(3):
                try:
                    r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=(15, 300))
                except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as ex:
                    last = f"{model}: {type(ex).__name__}"
                    print("Gemini", last, "-> retry")
                    continue
                if r.status_code == 200:
                    if tiny:
                        return "ok"
                    try:
                        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    except (KeyError, IndexError, TypeError):
                        last = f"{model}: 200 par khali jawab"
                        break
                if r.status_code in (500, 503):
                    last = f"{model}: HTTP {r.status_code}"
                    time.sleep(10 * (attempt + 1))
                    continue
                if r.status_code == 429:
                    last = f"{model}(key{ki + 1}): HTTP 429 quota"
                    delay = _retry_delay(r.text)
                    daily = "PerDay" in r.text or "per day" in r.text.lower()
                    if delay and delay <= 60 and not daily and attempt < 2:
                        time.sleep(delay + 1)
                        continue
                    hit_quota = True
                    break
                last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
                break
            if hit_quota:
                quota_hits += 1
            print("Gemini fail ->", last)
    if combos and quota_hits >= combos:
        raise QuotaExceeded(last)
    raise RuntimeError("Gemini fail: " + last)


def check_key(cfg=None):
    if cfg is None:
        import yaml
        cfg = yaml.safe_load(open("config.yaml"))
    """Run shuru hote hi: key valid? quota bachi hai? (quota khatam => QuotaExceeded raise)."""
    keys = _keys()
    if not keys:
        return "GEMINI_API_KEY secret khali hai ya naam galat hai."
    bad = []
    for i, key in enumerate(keys):
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": key}, params={"pageSize": 1}, timeout=30)
        if r.status_code != 200:
            bad.append(f"key{i + 1}: HTTP {r.status_code}")
    if len(bad) == len(keys):
        return "Gemini key reject hui (" + ", ".join(bad) + ")"
    _call(cfg, "", tiny=True)
    return None


def _emojis(c):
    out = []
    for e in c.get("emojis", []) or []:
        try:
            em = str(e["emoji"]).strip()
            if em and len(em) <= 8:
                out.append({"at": float(e["at"]), "emoji": em})
        except (KeyError, ValueError, TypeError):
            continue
    return out[:6]


def _parse_full(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    d = json.loads(text)
    if isinstance(d, dict):
        vt = str(d.get("video_type", "")).lower()
        clips = d.get("clips")
        if not isinstance(clips, list):
            clips = next((v for v in d.values() if isinstance(v, list)), [])
        return vt, clips
    return "", d


def _snap(c, segs, lo, hi):
    starts = [s["start"] for s in segs]
    ends = [s["end"] for s in segs]
    st = min(starts, key=lambda x: abs(x - float(c["start"])))
    cands = [e for e in ends if st + lo <= e <= st + hi]
    if not cands:
        return None
    en = min(cands, key=lambda x: abs(x - float(c["end"])))
    return st, en


def _window_text(segments, lo, hi):
    words = [w for sg in segments for w in sg["words"] if w["e"] >= lo and w["s"] <= hi]
    lines = []
    for i in range(0, len(words), 7):
        chunk = words[i:i + 7]
        lines.append(f"[{chunk[0]['s']:.1f}] " + " ".join(x["w"] for x in chunk))
    return "\n".join(lines), words


def _refine_batch(clips, segments, cfg):
    """Sab clips ek hi Gemini call me refine (pehle har clip ka alag call tha => quota khatam)."""
    out = []
    for g in range(0, len(clips), 10):
        group = clips[g:g + 10]
        blocks, wins = [], []
        for i, c in enumerate(group):
            text, words = _window_text(segments, c["start"] - 30, c["end"] + 15)
            wins.append(words)
            blocks.append(f"### CANDIDATE {i}: start={c['start']:.1f} end={c['end']:.1f}\n{text}")
        decisions = {}
        try:
            _, arr = _parse_full(_call(cfg, REFINE_PROMPT.format(blocks="\n\n".join(blocks))))
            decisions = {int(d["i"]): d for d in arr if isinstance(d, dict) and "i" in d}
        except QuotaExceeded:
            raise
        except Exception as ex:
            print("refine skip:", str(ex)[:150])
        for i, c in enumerate(group):
            d, words = decisions.get(i), wins[i]
            if not d or not words:
                out.append(c)
                continue
            if not d.get("keep", True):
                continue
            try:
                st = min(words, key=lambda w: abs(w["s"] - float(d["start"])))["s"]
                en = min(words, key=lambda w: abs(w["e"] - float(d["end"])))["e"]
            except (KeyError, ValueError, TypeError):
                out.append(c)
                continue
            if 15 <= en - st <= cfg["max_clip_sec"] + 5:
                c = dict(c)
                c["start"], c["end"] = st, en
            out.append(c)
    return out


def pick(segments, cfg, video_name=""):
    lo, hi = cfg["min_clip_sec"], cfg["max_clip_sec"]
    dur_min = segments[-1]["end"] / 60
    seated_max = max(2, round(dur_min / cfg.get("minutes_per_clip", 15)))
    transcript = "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in segments)
    min_score_guess = cfg.get("irl_min_score", 7) if cfg.get("_irl") else cfg.get("min_score", 8)
    text = _call(cfg, PROMPT.format(n=cfg["clips_per_video"], seated_max=seated_max, lo=lo, hi=hi, t=transcript,
                                    name=video_name, extra=_extra(cfg), min_score=min_score_guess))
    vtype, raw = _parse_full(text)
    if vtype == "irl":
        cfg["_irl"] = True
    irl = bool(cfg.get("_irl"))
    min_score = cfg.get("irl_min_score", 7) if irl else cfg.get("min_score", 8)
    print(f"video_type={vtype or '?'} irl={irl} | AI ne {len(raw)} candidates diye")
    cands = []
    for c in sorted(raw, key=lambda x: -float(x.get("score", 0) or 0)):
        try:
            snapped = _snap(c, segments, lo, hi)
        except (KeyError, ValueError, TypeError):
            continue
        if not snapped:
            continue
        st, en = snapped
        if any(st < k["end"] and en > k["start"] for k in cands):
            continue
        cands.append({"start": float(st), "end": float(en), "score": float(c.get("score", 0) or 0),
                      "title": str(c.get("title", "Clip"))[:100],
                      "hook": str(c.get("hook") or c.get("title", ""))[:80],
                      "emojis": _emojis(c),
                      "description": str(c.get("description", "")),
                      "hashtags": [str(h).lstrip("#").replace(" ", "") for h in c.get("hashtags", [])][:8]})
    clips = [c for c in cands if c["score"] >= min_score]
    if not clips and cands:
        clips = cands[:cfg.get("min_clips_per_video", 1)]
    best = list(clips)
    if cfg.get("refine", True) and clips:
        refined = []
        for r in _refine_batch(clips, segments, cfg):
            if not any(r["start"] < k["end"] and r["end"] > k["start"] for k in refined):
                refined.append(r)
        clips = refined
    if not clips and best:
        clips = best[:cfg.get("min_clips_per_video", 1)]
    return clips
