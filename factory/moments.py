import os, json, re, time, requests

PROMPT = """You are a top short-form video editor and viral title writer (TikTok / Reels / Shorts) for a US audience.
Below is a timestamped transcript (seconds) of a long video.
Pick ONLY moments that can genuinely go viral. A moment qualifies if it is one of:
 1. HIGH ENERGY - shouting/hype, crying-laughing, intense reaction, the peak of a wild story, big surprise.
 2. CONTROVERSIAL / HOT TAKE - a bold opinion people will argue about or share.
 3. HEART-TOUCHING real-life advice or honest emotional moment - struggle, lesson learned, vulnerability.
Everything else (small talk, setup, explanations, plain information, jokes that need context) is NOT viral: skip it.
A seated podcast/interview usually has only a few such moments (at least 1 per video is expected). Return at most {n}.
Rules:
- Each clip must be {lo}-{hi} seconds long, make sense on its own, open with a strong hook, end on a complete thought.
- Clips must not overlap. Spread the picks across the whole video.
- Prefer moments where ONE person is speaking powerfully. Do NOT start a clip on the interviewer/host asking a question.
- score = 1-10 how likely it is to go viral. Prefer clips you would score {min_score} or higher, but ALWAYS return at least your single best moment (even if it is not great).
- Return ONLY a JSON array. Each item:
  {{"start": seconds, "end": seconds, "score": 8-10,
    "title": "...", "hook": "...", "description": "...", "hashtags": ["5 to 8 tags without #"],
    "emojis": [{{"at": seconds_inside_the_clip, "emoji": "🔥"}}]}}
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


def _key():
    return os.environ.get("GEMINI_API_KEY", "").strip().strip("\"'")


def check_key():
    """Run shuru hote hi key check: galat ho to transcribe ka waqt zaaya nahi hota."""
    key = _key()
    if not key:
        return "GEMINI_API_KEY secret khali hai ya naam galat hai."
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                     headers={"x-goog-api-key": key}, params={"pageSize": 1}, timeout=30)
    if r.status_code == 200:
        return None
    return f"Gemini key reject hui (HTTP {r.status_code}): {r.text[:160]}"


def _extra(cfg):
    if not cfg.get("_irl"):
        return ""
    return ("NOTE: this is an IRL / live-stream style video (the streamer may be walking between places, doing tasks, "
            "meeting different people). Return MANY clips: one for each distinct interaction, person or location that has "
            "a funny, shocking, emotional or high-energy moment. Prefer VARIETY (different people and places) over several "
            "clips from the same scene. Skip idle time, chat reading and filler. Clips may be driven by what happens on screen, "
            "not only by speech.\n\n")


def _call(cfg, prompt):
    models = cfg.get("gemini_models") or [cfg["gemini_model"]]
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    key = _key()
    last = ""
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = None
        for attempt in range(5):
            r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=300)
            if r.status_code in (429, 500, 503):
                time.sleep(20 * (attempt + 1))
                continue
            break
        if r.status_code == 200:
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        last = f"{model}: HTTP {r.status_code} {r.text[:300]}"
        print("Gemini fail ->", last)
        if r.status_code not in (400, 404):
            break
    raise RuntimeError("Gemini fail: " + last)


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


def _parse(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    data = json.loads(text)
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    return data


def _snap(c, segs, lo, hi):
    starts = [s["start"] for s in segs]
    ends = [s["end"] for s in segs]
    st = min(starts, key=lambda x: abs(x - float(c["start"])))
    cands = [e for e in ends if st + lo <= e <= st + hi]
    if not cands:
        return None
    en = min(cands, key=lambda x: abs(x - float(c["end"])))
    return st, en



REFINE_PROMPT = """You are editing ONE viral short from a long interview/podcast for a US audience.
Below is the transcript around a candidate clip with times in seconds (each line starts with the time of its first word).
Candidate: start={s:.1f}, end={e:.1f}.
Choose the FINAL start and end so that:
1. The clip opens on the speaker's strongest, most attention-grabbing line (a cold open). Cut away any interviewer/host
   question, setup, greeting or filler before it. Keep a question ONLY if the answer is meaningless without it, and then
   keep just the shortest part of the question that is needed.
2. It ends right after the punchline / payoff / emotional peak (no trailing small talk, no next question).
3. Final length is 15-60 seconds.
4. Set "keep" to false unless the clip is genuinely HIGH ENERGY, a CONTROVERSIAL hot take, or emotionally powerful real-life advice.
Use times that appear in the transcript. Return ONLY JSON: {{"start": seconds, "end": seconds, "keep": true}}

TRANSCRIPT:
{t}
"""


def _window_text(segments, lo, hi):
    words = [w for sg in segments for w in sg["words"] if w["e"] >= lo and w["s"] <= hi]
    lines = []
    for i in range(0, len(words), 7):
        chunk = words[i:i + 7]
        lines.append(f"[{chunk[0]['s']:.1f}] " + " ".join(x["w"] for x in chunk))
    return "\n".join(lines), words


def _refine(c, segments, cfg):
    text, words = _window_text(segments, c["start"] - 30, c["end"] + 15)
    if not words:
        return c
    try:
        r = _parse_obj(_call(cfg, REFINE_PROMPT.format(s=c["start"], e=c["end"], t=text)))
    except Exception as ex:
        print("refine skip:", str(ex)[:120])
        return c
    if not r.get("keep", True):
        return None
    try:
        st = min(words, key=lambda w: abs(w["s"] - float(r["start"])))["s"]
        en = min(words, key=lambda w: abs(w["e"] - float(r["end"])))["e"]
    except (KeyError, ValueError, TypeError):
        return c
    if not (15 <= en - st <= cfg["max_clip_sec"] + 5):
        return c
    c = dict(c)
    c["start"], c["end"] = st, en
    return c


def _parse_obj(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    d = json.loads(text)
    return d[0] if isinstance(d, list) and d else d


def pick(segments, cfg, video_name=""):
    lo, hi = cfg["min_clip_sec"], cfg["max_clip_sec"]
    irl = bool(cfg.get("_irl"))
    min_score = cfg.get("irl_min_score", 7) if irl else cfg.get("min_score", 8)
    transcript = "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in segments)
    raw = _parse(_call(cfg, PROMPT.format(n=cfg["clips_per_video"], lo=lo, hi=hi, t=transcript, name=video_name,
                                          extra=_extra(cfg), min_score=min_score)))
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
        cands.append({"start": st, "end": en, "score": float(c.get("score", 0) or 0),
                      "title": str(c.get("title", "Clip"))[:100],
                      "hook": str(c.get("hook") or c.get("title", ""))[:80],
                      "emojis": _emojis(c),
                      "description": str(c.get("description", "")),
                      "hashtags": [str(h).lstrip("#").replace(" ", "") for h in c.get("hashtags", [])][:8]})
    clips = [c for c in cands if c["score"] >= min_score]
    if not clips and cands:                      # har video se kam az kam 1 (sab se behtar) clip
        clips = cands[:cfg.get("min_clips_per_video", 1)]
    best = list(clips)
    if cfg.get("refine", True):
        out = []
        for c in clips:
            time.sleep(3)
            r = _refine(c, segments, cfg)
            if r and not any(r["start"] < k["end"] and r["end"] > k["start"] for k in out):
                out.append(r)
        clips = out
    if not clips and best:                       # refine ne sab radd kar di to bhi sab se achhi 1 rakho
        clips = best[:cfg.get("min_clips_per_video", 1)]
    return clips
