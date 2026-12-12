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
- Write title/description in the same language as the transcript.

TRANSCRIPT:
{t}
"""


def _call(cfg, prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['gemini_model']}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
    for attempt in range(5):
        r = requests.post(url, params={"key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=300)
        if r.status_code in (429, 500, 503):
            time.sleep(20 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    raise RuntimeError("Gemini API baar baar fail hui")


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


def pick(segments, cfg):
    lo, hi = cfg["min_clip_sec"], cfg["max_clip_sec"]
    transcript = "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in segments)
    raw = _parse(_call(cfg, PROMPT.format(n=cfg["clips_per_video"], lo=lo, hi=hi, t=transcript)))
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
