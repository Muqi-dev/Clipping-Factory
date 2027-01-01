import os, time, json, base64, datetime, requests
from factory.errors import Blocked
from factory import cta

GRAPH = "https://graph.facebook.com/v25.0"
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/v25.0"
BUFFER_API = "https://api.buffer.com"
BUFFER_UPLOAD = "https://uploads.buffer.com/uploads"


def _ok(r):
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
    return r


def caption(clip, limit):
    tags = " ".join("#" + h for h in clip["hashtags"])
    credit = f"\n\nCredit: {clip['credit']}" if clip.get("credit") else ""
    return f"{clip['title']}\n\n{cta.with_cta(clip['description'])}\n\n{tags}{credit}"[:limit]


# ---------------- YouTube ----------------
def youtube(path, clip, privacy="public"):
    from factory import youtube_upload
    return youtube_upload.upload(path, clip, privacy)


# ---------------- Facebook Reels ----------------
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


# ---------------- Instagram Reels (resumable, fallback: video_url) ----------------
def _ig_wait_and_publish(ig, cid, tok):
    for _ in range(40):
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=60).json()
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


def _ig_resumable(path, clip, ig, tok):
    data = {"media_type": "REELS", "upload_type": "resumable", "share_to_feed": "true",
            "caption": caption(clip, 2200), "access_token": tok}
    if clip.get("cover") and os.environ.get("GH_REPO"):
        data["cover_url"] = f"https://github.com/{os.environ['GH_REPO']}/releases/download/queue/{clip['cover']}"
    d = _ok(requests.post(f"{GRAPH}/{ig}/media", data=data, timeout=60)).json()
    cid = d["id"]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        _ok(requests.post(f"{RUPLOAD}/{cid}", headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
                          data=f, timeout=1800))
    return _ig_wait_and_publish(ig, cid, tok)


def _ig_url(clip, ig, tok):
    repo = os.environ.get("GH_REPO", "")
    if not repo or not clip.get("file"):
        raise RuntimeError("video_url fallback ke liye repo/file nahi")
    url = f"https://github.com/{repo}/releases/download/queue/{clip['file']}"
    data = {"media_type": "REELS", "video_url": url, "share_to_feed": "true",
            "caption": caption(clip, 2200), "access_token": tok}
    if clip.get("cover"):
        data["cover_url"] = f"https://github.com/{repo}/releases/download/queue/{clip['cover']}"
    d = _ok(requests.post(f"{GRAPH}/{ig}/media", data=data, timeout=60)).json()
    return _ig_wait_and_publish(ig, d["id"], tok)


def instagram(path, clip):
    ig, tok = os.environ["IG_USER_ID"], os.environ["META_PAGE_TOKEN"]
    errs = []
    for attempt in range(2):
        try:
            return _ig_resumable(path, clip, ig, tok)
        except Exception as ex:
            errs.append(f"resumable#{attempt + 1}: {str(ex)[:160]}")
            time.sleep(20)
    try:
        return _ig_url(clip, ig, tok)
    except Exception as ex:
        errs.append(f"video_url: {str(ex)[:160]}")
    raise RuntimeError(f"file={os.path.getsize(path) // 1024}KB | " + " || ".join(errs))


# ---------------- TikTok via Buffer ----------------
def _bq(key, query):
    r = requests.post(BUFFER_API, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                      json={"query": query}, timeout=60)
    _ok(r)
    d = r.json()
    if d.get("errors"):
        raise RuntimeError("Buffer GraphQL: " + json.dumps(d["errors"])[:400])
    return d["data"]


def buffer_ids(key):
    org = os.environ.get("BUFFER_ORG_ID", "").strip()
    if not org:
        orgs = _bq(key, "query { account { organizations { id } } }")["account"]["organizations"]
        if not orgs:
            raise RuntimeError("Buffer me koi organization nahi mili")
        org = orgs[0]["id"]
    ch = os.environ.get("BUFFER_TIKTOK_CHANNEL_ID", "").strip()
    if not ch:
        chans = _bq(key, "query { channels(input: { organizationId: %s }) { id service type } }" % json.dumps(org))["channels"]
        t = [c for c in chans if str(c.get("service", "")).lower() == "tiktok"]
        if not t:
            raise RuntimeError("Buffer me TikTok channel connect nahi hai")
        ch = t[0]["id"]
    return org, ch


def _buffer_upload(path, org, key):
    b64 = lambda s: base64.b64encode(s.encode()).decode()
    size = os.path.getsize(path)
    if size > 100 * 1024 * 1024:
        raise RuntimeError("clip 100MB se bari, Buffer single upload nahi leta")
    with open(path, "rb") as f:
        r = requests.post(BUFFER_UPLOAD, data=f, timeout=900, headers={
            "Authorization": f"Bearer {key}", "Tus-Resumable": "1.0.0",
            "Content-Type": "application/offset+octet-stream", "Upload-Length": str(size),
            "Upload-Metadata": f"filename {b64(os.path.basename(path))},organizationId {b64(org)}"})
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Buffer upload HTTP {r.status_code}: {r.text[:300]} (API key me assets:write scope chahiye)")
    a = r.json()
    wait = 5
    for _ in range(8):
        if a.get("status") == "ready":
            return a["id"]
        if a.get("status") == "failed":
            raise RuntimeError("Buffer asset failed")
        time.sleep(wait)
        wait = min(wait * 2, 60)
        q = 'query { assets(input: { organizationId: %s, ids: [%s] }) { edges { node { id status } } } }' % (json.dumps(org), json.dumps(a["id"]))
        edges = _bq(key, q)["assets"]["edges"]
        if edges:
            a["status"] = edges[0]["node"]["status"]
    raise RuntimeError("Buffer asset ready nahi hua")


def tiktok(path, clip, due=None):
    key = os.environ["BUFFER_API_KEY"].strip()
    org, ch = buffer_ids(key)
    asset_id = _buffer_upload(path, org, key)
    now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=3)
    when = now
    if due:
        d = datetime.datetime.strptime(due, "%Y-%m-%dT%H:%MZ").replace(tzinfo=datetime.timezone.utc)
        when = max(now, d)
    due_s = when.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    m = ('mutation { createPost(input: { text: %s channelId: %s schedulingType: automatic mode: customScheduled '
         'dueAt: %s assets: [ { video: { id: %s } } ] }) { ... on PostActionSuccess { post { id } } '
         '... on MutationError { message } } }') % (json.dumps(caption(clip, 2000)), json.dumps(ch),
                                                   json.dumps(due_s), json.dumps(asset_id))
    res = _bq(key, m)["createPost"]
    if not res.get("post"):
        msg = str(res.get("message", res))
        if "maximum number" in msg.lower() or "already scheduled" in msg.lower() or "limit" in msg.lower():
            raise Blocked("Buffer: " + msg)
        raise RuntimeError("Buffer: " + msg)
    return res["post"]["id"]


def link_for(platform, post_id):
    """Post ka link (best effort)."""
    try:
        if platform == "youtube":
            return f"https://youtu.be/{post_id}"
        if platform == "facebook":
            return f"https://www.facebook.com/reel/{post_id}"
        if platform == "instagram":
            r = requests.get(f"{GRAPH}/{post_id}", params={"fields": "permalink", "access_token": os.environ["META_PAGE_TOKEN"]}, timeout=30)
            return r.json().get("permalink", f"id {post_id}")
        if platform == "tiktok":
            return f"Buffer queue me (post {post_id})"
    except Exception:
        pass
    return f"id {post_id}"


# ---------------- CTA comment (best-effort; pin API se nahi hota) ----------------
def comment(platform, post_id, text):
    """Post ke neeche sawal+CTA comment. Fail ho to caller ignore karta hai, post nahi rukta."""
    if platform == "youtube":
        from factory import youtube_upload
        tok = youtube_upload._access_token()
        r = requests.post("https://www.googleapis.com/youtube/v3/commentThreads",
                          params={"part": "snippet"},
                          headers={"Authorization": f"Bearer {tok}"},
                          json={"snippet": {"videoId": post_id,
                                            "topLevelComment": {"snippet": {"textOriginal": text}}}},
                          timeout=60)
        return _ok(r).json().get("id")
    if platform in ("facebook", "instagram"):
        tok = os.environ["META_PAGE_TOKEN"]
        r = requests.post(f"{GRAPH}/{post_id}/comments",
                          data={"message": text, "access_token": tok}, timeout=60)
        return _ok(r).json().get("id")
    return None
