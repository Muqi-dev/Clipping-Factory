import os, re, requests
from factory.errors import Blocked
from factory import cta

LIMIT_WORDS = ("uploadLimitExceeded", "quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded")


def _access_token():
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"].strip(), "client_secret": os.environ["YT_CLIENT_SECRET"].strip(),
        "refresh_token": os.environ["YT_REFRESH_TOKEN"].strip(), "grant_type": "refresh_token"}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"YouTube token HTTP {r.status_code}: {r.text[:300]} (refresh token expire/galat? OAuth Playground se naya lo)")
    return r.json()["access_token"]


def _check(r, what):
    if r.status_code >= 400:
        body = r.text[:450]
        if any(k in body for k in LIMIT_WORDS):
            raise Blocked(f"YouTube {what}: {body}")
        raise RuntimeError(f"YouTube {what} HTTP {r.status_code}: {body}")
    return r


def _clean(s, limit):
    s = re.sub(r"[<>]", "", str(s or ""))
    s = re.sub(r"[\r\t]+", " ", s).strip()
    return s[:limit]


def upload(path, clip, privacy="public"):
    tok = _access_token()
    title = re.sub(r"\s+", " ", _clean(clip.get("title"), 100)) or "Clip"
    tags = " ".join("#" + re.sub(r"[^\w]", "", h) for h in clip.get("hashtags", []) if re.sub(r"[^\w]", "", h))
    desc = f"{_clean(cta.with_cta(clip.get('description')), 1500)}\n\n{tags} #Shorts"
    if clip.get("credit"):
        desc += f"\n\nCredit: {_clean(clip['credit'], 100)}"
    meta = {"snippet": {"title": title, "description": desc[:4500], "categoryId": "22"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    size = os.path.getsize(path)
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}
    r = _check(requests.post("https://www.googleapis.com/upload/youtube/v3/videos",
                             params={"uploadType": "resumable", "part": "snippet,status"}, headers=h, json=meta, timeout=60), "init")
    with open(path, "rb") as f:
        up = _check(requests.put(r.headers["Location"], data=f, headers={"Content-Type": "video/mp4"}, timeout=1800), "upload")
    vid = up.json().get("id")
    # P-B auto cover as thumbnail: best-effort, fail ho to upload phir bhi OK.
    cover_path = clip.get("cover_path") or ""
    if vid and cover_path and os.path.exists(cover_path):
        try:
            with open(cover_path, "rb") as f:
                tr = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                                   params={"videoId": vid, "uploadType": "media"},
                                   headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"},
                                   data=f, timeout=120)
            print(f"[cover] YouTube thumbnail {'OK' if tr.status_code < 400 else 'skip HTTP ' + str(tr.status_code)}")
        except Exception as ex:
            print("[cover] YouTube thumbnail skip:", str(ex)[:160])
    return vid


upload_private = lambda path, clip: upload(path, clip, "private")
