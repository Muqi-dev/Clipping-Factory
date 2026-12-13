import os, json, re, time, requests

PROMPT = """You are a top short-form video editor and viral title writer (TikTok / Reels / Shorts) for a US audience.
Below is a timestamped transcript (seconds) of a long video.
Pick up to {n} of the best moments: emotional, funny, shocking, controversial, surprising or highly valuable.
Rules:
- Each clip must be {lo}-{hi} seconds long, make sense on its own, open with a strong hook, end on a complete thought.
- Clips must not overlap. Spread the picks across the WHOLE video, not just the beginning.
- Quality over quantity: if fewer than {n} moments are genuinely good, return fewer.
- Return ONLY a JSON array. Each item:
  {{"start": seconds, "end": seconds, "score": 1-10 (how viral it could be),
    "title": "...", "hook": "...", "description": "...", "hashtags": ["5 to 8 tags without #"]}}
- TITLE: write a fresh, scroll-stopping title for THIS specific clip based on what actually happens in it
  (never reuse the file name). Max 70 chars. Use curiosity, emotion, a surprising detail or a question,
  and real names when known. Examples of the style: "He Never Expected This Question About His Money",
  "Sam Altman Admits What Scares Him Most". Must stay truthful to the clip (no fake claims).
- HOOK: 3-8 punchy words shown on screen during the first seconds of the clip (not the same as the title).
- Write everything in English (unless the video is clearly not English).
- If the main guest/speaker/creator is identifiable (from the file name or transcript), include their NAME
  in the title naturally and as a hashtag. Never invent names.

VIDEO FILE NAME (context only, do not copy it as the title): {name}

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


def pick(segments, cfg, video_name=""):
    lo, hi = cfg["min_clip_sec"], cfg["max_clip_sec"]
    transcript = "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in segments)
    raw = _parse(_call(cfg, PROMPT.format(n=cfg["clips_per_video"], lo=lo, hi=hi, t=transcript, name=video_name)))
    clips = []
    for c in sorted(raw, key=lambda x: -float(x.get("score", 0))):
        try:
            snapped = _snap(c, segments, lo, hi)
        except (KeyError, ValueError, TypeError):
            continue
        if not snapped:
            continue
        if float(c.get("score", 0)) < cfg.get("min_score", 0):
            continue
        st, en = snapped
        if any(st < k["end"] and en > k["start"] for k in clips):
            continue
        clips.append({"start": st, "end": en, "score": c.get("score", 0),
                      "title": str(c.get("title", "Clip"))[:100],
                      "hook": str(c.get("hook") or c.get("title", ""))[:80],
                      "description": str(c.get("description", "")),
                      "hashtags": [str(h).lstrip("#").replace(" ", "") for h in c.get("hashtags", [])][:8]})
    return clips
