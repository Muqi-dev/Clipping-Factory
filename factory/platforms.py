import os, time, requests

GRAPH = "https://graph.facebook.com/v25.0"
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/v25.0"


def _ok(r):
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
    return r


def caption(clip, limit):
    tags = " ".join("#" + h for h in clip["hashtags"])
    credit = f"\n\nCredit: {clip['credit']}" if clip.get("credit") else ""
    return f"{clip['title']}\n\n{clip['description']}\n\n{tags}{credit}"[:limit]


def youtube(path, clip, privacy="public"):
    from factory import youtube_upload
    return youtube_upload.upload(path, clip, privacy)


def facebook(path, clip):
    page, tok = os.environ["FB_PAGE_ID"], os.environ["META_PAGE_TOKEN"]
    d = _ok(requests.post(f"{GRAPH}/{page}/video_reels", json={"upload_phase": "start", "access_token": tok}, timeout=60)).json()
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        _ok(requests.post(d["upload_url"], headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
                          data=f, timeout=1800))
    _ok(requests.post(f"{GRAPH}/{page}/video_reels", params={
        "access_token": tok, "video_id": d["video_id"], "upload_phase": "finish", "video_state": "PUBLISHED",
        "description": caption(clip, 2000), "title": clip["title"][:100]}, timeout=120))
    return d["video_id"]


def instagram(path, clip):
    ig, tok = os.environ["IG_USER_ID"], os.environ["META_PAGE_TOKEN"]
    d = _ok(requests.post(f"{GRAPH}/{ig}/media", data={
        "media_type": "REELS", "upload_type": "resumable", "share_to_feed": "true",
        "caption": caption(clip, 2200), "access_token": tok}, timeout=60)).json()
    cid = d["id"]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        _ok(requests.post(f"{RUPLOAD}/{cid}", headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
                          data=f, timeout=1800))
    for _ in range(40):
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": tok}, timeout=60).json()
        code = s.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container {code}: {s}")
        time.sleep(15)
    else:
        raise RuntimeError("Instagram processing timeout")
    pub = _ok(requests.post(f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60)).json()
    return pub["id"]
