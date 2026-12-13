import os, requests


def _access_token():
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"}, timeout=60)
    r.raise_for_status()
    return r.json()["access_token"]


def upload(path, clip, privacy="public"):
    """Apne channel par PRIVATE draft upload. Public tum Studio se khud karoge
    (unverified API project ki uploads Google public karne nahi deta)."""
    tok = _access_token()
    tags = " ".join("#" + h for h in clip["hashtags"])
    desc = f"{clip['description']}\n\n{tags} #Shorts"
    if clip.get("credit"):
        desc += f"\n\nCredit: {clip['credit']}"
    meta = {"snippet": {"title": clip["title"][:100], "description": desc[:4900], "categoryId": "22"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/mp4"}
    r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos",
                      params={"uploadType": "resumable", "part": "snippet,status"}, headers=h, json=meta, timeout=60)
    r.raise_for_status()
    with open(path, "rb") as f:
        up = requests.put(r.headers["Location"], data=f, headers={"Content-Type": "video/mp4"}, timeout=1800)
    up.raise_for_status()
    return up.json().get("id")


upload_private = lambda path, clip: upload(path, clip, "private")
