import os, json, datetime, email.utils, requests, yaml
import xml.etree.ElementTree as ET

DROPBOX_API = "https://api.dropboxapi.com/2"
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
_dbx_token = None


class Skip(Exception):
    """Video permanently skip (chhoti, short, wagera) - processed mark ho jati hai."""


class NotReady(Exception):
    """Abhi live/upcoming hai - agli run par dobara try hoga."""


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def load_creators():
    data = yaml.safe_load(open("approved_creators.yaml")) or {}
    out = []
    for c in data.get("creators", []):
        if c.get("approved") is True and str(c.get("permission_proof", "")).strip():
            out.append(c)
        else:
            print(f"Skip (approval/proof nahi): {c.get('name')}")
    return out


def _fresh(pub_dt, cfg):
    return (_utcnow() - pub_dt) <= datetime.timedelta(days=cfg["max_age_days"])


def _youtube_items(c, cfg, done):
    r = requests.get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": c["channel_id"]}, timeout=60)
    r.raise_for_status()
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    items = []
    for e in ET.fromstring(r.content).findall("a:entry", ns):
        vid = e.find("yt:videoId", ns).text
        pub = datetime.datetime.fromisoformat(e.find("a:published", ns).text.replace("Z", "+00:00"))
        iid = f"yt:{vid}"
        if iid in done or not _fresh(pub, cfg):
            continue
        items.append({"id": iid, "kind": "youtube", "created": pub.isoformat(), "creator": c["name"], "name": e.find("a:title", ns).text,
                      "url": f"https://www.youtube.com/watch?v={vid}", "guest_ok": c.get("guest_ok", False)})
    return items


def _rss_items(c, cfg, done):
    r = requests.get(c["feed_url"], timeout=60)
    r.raise_for_status()
    items = []
    for it in ET.fromstring(r.content).iter("item"):
        enc = it.find("enclosure")
        if enc is None or not (enc.get("type") or "").startswith("video"):
            continue
        guid = (it.findtext("guid") or enc.get("url"))
        pub_txt = it.findtext("pubDate")
        pub = email.utils.parsedate_to_datetime(pub_txt) if pub_txt else _utcnow()
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=datetime.timezone.utc)
        iid = f"rss:{guid}"
        if iid in done or not _fresh(pub, cfg):
            continue
        items.append({"id": iid, "kind": "rss", "created": pub.isoformat(), "creator": c["name"], "name": it.findtext("title") or "episode",
                      "url": enc.get("url"), "guest_ok": c.get("guest_ok", False)})
    return items


def _dropbox_token():
    global _dbx_token
    if _dbx_token is None:
        r = requests.post("https://api.dropboxapi.com/oauth2/token",
                          data={"grant_type": "refresh_token", "refresh_token": os.environ["DROPBOX_REFRESH_TOKEN"]},
                          auth=(os.environ["DROPBOX_APP_KEY"], os.environ["DROPBOX_APP_SECRET"]), timeout=60)
        r.raise_for_status()
        _dbx_token = r.json()["access_token"]
    return _dbx_token


def _dropbox_items(cfg, done):
    h = {"Authorization": f"Bearer {_dropbox_token()}"}
    r = requests.post(f"{DROPBOX_API}/files/list_folder", headers=h,
                      json={"path": cfg["dropbox_inbox"], "recursive": True}, timeout=60)
    if r.status_code == 409:
        print("Dropbox inbox folder nahi mila")
        return []
    r.raise_for_status()
    d = r.json()
    entries = d["entries"]
    while d.get("has_more"):
        r = requests.post(f"{DROPBOX_API}/files/list_folder/continue", headers=h, json={"cursor": d["cursor"]}, timeout=60)
        r.raise_for_status()
        d = r.json()
        entries += d["entries"]
    min_age = datetime.timedelta(minutes=cfg.get("min_file_age_minutes", 10))
    items = []
    for e in entries:
        if e[".tag"] != "file" or not e["name"].lower().endswith(VIDEO_EXT) or f"dbx:{e['id']}" in done:
            continue
        mod = datetime.datetime.fromisoformat(e["server_modified"].replace("Z", "+00:00"))
        if _utcnow() - mod < min_age:
            continue
        items.append({"id": f"dbx:{e['id']}", "kind": "dropbox", "created": mod.isoformat(), "creator": "", "name": e["name"],
                      "dbx_id": e["id"], "guest_ok": True})
    return items


_drive_creds = None


def _drive_headers():
    global _drive_creds
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    if _drive_creds is None:
        info = json.loads(os.environ["GDRIVE_SA_JSON"])
        _drive_creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    if not _drive_creds.valid:
        _drive_creds.refresh(Request())
    return {"Authorization": f"Bearer {_drive_creds.token}"}


def _drive_items(cfg, done):
    folder = os.environ["DRIVE_FOLDER_ID"]
    params = {"q": f"'{folder}' in parents and trashed=false and mimeType contains 'video/'",
              "fields": "nextPageToken,files(id,name,createdTime,size)", "pageSize": 100,
              "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
    files, tok = [], None
    while True:
        if tok:
            params["pageToken"] = tok
        r = requests.get("https://www.googleapis.com/drive/v3/files", headers=_drive_headers(), params=params, timeout=60)
        r.raise_for_status()
        d = r.json()
        files += d.get("files", [])
        tok = d.get("nextPageToken")
        if not tok:
            break
    min_age = datetime.timedelta(minutes=cfg.get("min_file_age_minutes", 10))
    items = []
    for f in files:
        iid = f"drive:{f['id']}"
        created = datetime.datetime.fromisoformat(f["createdTime"].replace("Z", "+00:00"))
        if iid in done or _utcnow() - created < min_age:
            continue
        name = f["name"]
        credit = name.split(" - ")[0].strip() if " - " in name else ""   # "CreatorName - episode.mp4"
        items.append({"id": iid, "kind": "drive", "created": created.isoformat(), "creator": credit,
                      "name": name, "drive_id": f["id"], "guest_ok": True})
    return items


def discover(cfg, done):
    items = []
    for c in load_creators():
        try:
            if c["type"] == "youtube":
                items += _youtube_items(c, cfg, done)
            elif c["type"] == "rss":
                items += _rss_items(c, cfg, done)
        except Exception as ex:
            print(f"Discover error ({c.get('name')}): {ex}")
    if cfg.get("use_drive") and os.environ.get("GDRIVE_SA_JSON") and os.environ.get("DRIVE_FOLDER_ID"):
        try:
            items += _drive_items(cfg, done)
        except Exception as ex:
            print("Drive error:", ex)
    if cfg.get("use_dropbox_inbox") and os.environ.get("DROPBOX_REFRESH_TOKEN"):
        try:
            items += _dropbox_items(cfg, done)
        except Exception as ex:
            print("Dropbox error:", ex)
    return items


BOT_CHECK_MARKERS = ("sign in to confirm", "not a bot", "confirm you're not a bot",
                     "confirm you’re not a bot", "bot-check", "captcha")


def is_bot_check(ex):
    """True for YouTube's datacenter-IP bot wall (transient, source-specific)."""
    msg = str(ex).lower()
    return any(m in msg for m in BOT_CHECK_MARKERS)


def _dl_youtube(item, dest_dir, cfg):
    import yt_dlp
    base = {"format": "bv*[height<=1080]+ba/b[height<=1080]/b", "merge_output_format": "mp4",
            "outtmpl": os.path.join(dest_dir, "source.%(ext)s"), "quiet": True, "noplaylist": True,
            "sleep_interval_requests": 2, "sleep_interval": 3, "max_sleep_interval": 8,
            "force_ipv4": True, "retries": 3, "fragment_retries": 3}
    # GitHub runner IPs hit YouTube's bot wall on the default web client.
    # Alternate player clients often pass; try each before giving up.
    clients = [None, ["android_vr"], ["android"], ["ios"], ["tv"], ["mweb"], ["web_safari"]]
    last = None
    for client in clients:
        opts = dict(base)
        if client:
            opts["extractor_args"] = {"youtube": {"player_client": client}}
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(item["url"], download=False)
                if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
                    raise NotReady("live/upcoming")
                if (info.get("duration") or 0) < cfg["min_source_minutes"] * 60:
                    raise Skip("source bohat chhota / Short")
                y.download([item["url"]])
            for f in os.listdir(dest_dir):
                if f.startswith("source."):
                    return os.path.join(dest_dir, f)
            raise RuntimeError("yt-dlp ne file nahi di")
        except (NotReady, Skip):
            raise
        except Exception as ex:
            last = ex
            if is_bot_check(ex):
                print(f"YouTube bot-check (client={client or 'default'}), agla client try: {item['name']}")
                continue
            raise
    # All clients bot-blocked: transient skip, never fail the whole run.
    raise NotReady(f"YouTube bot-check, agli run me dobara: {item['name']}") from last


def _dl_url(url, dest):
    with requests.get(url, stream=True, timeout=900) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return dest


def fetch(item, dest_dir, cfg):
    if item["kind"] == "youtube":
        return _dl_youtube(item, dest_dir, cfg)
    if item["kind"] == "rss":
        return _dl_url(item["url"], os.path.join(dest_dir, "source.mp4"))
    if item["kind"] == "drive":
        dest = os.path.join(dest_dir, "source" + (os.path.splitext(item["name"])[1].lower() or ".mp4"))
        with requests.get(f"https://www.googleapis.com/drive/v3/files/{item['drive_id']}",
                          headers=_drive_headers(), params={"alt": "media", "supportsAllDrives": "true"},
                          stream=True, timeout=3600) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        return dest
    if item["kind"] == "dropbox":
        h = {"Authorization": f"Bearer {_dropbox_token()}", "Dropbox-API-Arg": json.dumps({"path": item["dbx_id"]})}
        dest = os.path.join(dest_dir, "source" + os.path.splitext(item["name"])[1].lower())
        with requests.post("https://content.dropboxapi.com/2/files/download", headers=h, stream=True, timeout=900) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        return dest
    raise RuntimeError("unknown source kind")


def cleanup(item, cfg):
    if item["kind"] == "dropbox" and cfg.get("delete_after_processing"):
        requests.post(f"{DROPBOX_API}/files/delete_v2", headers={"Authorization": f"Bearer {_dropbox_token()}"},
                      json={"path": item["dbx_id"]}, timeout=60)
