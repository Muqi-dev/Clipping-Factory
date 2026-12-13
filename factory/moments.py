import os, json, re, time, requests

PROMPT = """You are an expert short-form video editor (TikTok / Reels / Shorts).
Below is a timestamped transcript (seconds) of a long video.
Pick up to {n} of the best moments: emotional, funny, controversial, surprising or highly valuable.
Rules:
- Each clip must be {lo}-{hi} seconds long, make sense on its own, open with a strong hook, end on a complete thought.
- Clips must not overlap. Spread the picks across the WHOLE video, not just the beginning.
- Return ONLY a JSON array. Each item: {{"start": seconds, "end": seconds, "score": 1-10,
  "title": "max 70 chars, catchy but honest", "description": "1-2 sentences",
  "hashtags": ["5 to 8 tags without #"]}}
- The audience is mostly in the US: write title/description in English (unless the video is clearly not English).
- If the main guest/speaker/creator is identifiable (from the file name or transcript), put their NAME in the title naturally
  (e.g. "<Name> admits ...") and add their name as a hashtag. Never invent names or claims; titles must be truthful about the clip.

VIDEO FILE NAME (context): {name}

TRANSCRIPT:
{t}
"""


def _call(cfg, prompt):
    models = cfg.get("gemini_models") or [cfg["gemini_model"]]
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    key = os.environ["GEMINI_API_KEY"].strip()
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
        st, en = snapped
        if any(st < k["end"] and en > k["start"] for k in clips):
            continue
        clips.append({"start": st, "end": en, "score": c.get("score", 0),
                      "title": str(c.get("title", "Clip"))[:100],
                      "description": str(c.get("description", "")),
                      "hashtags": [str(h).lstrip("#").replace(" ", "") for h in c.get("hashtags", [])][:8]})
    return clips
