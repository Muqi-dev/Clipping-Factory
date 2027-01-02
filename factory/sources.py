import os, re, json, base64, hashlib, datetime, email.utils, requests, yaml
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


# ---- Link inbox (yt-dlp bridge) -------------------------------------------
# Muqeet bari video Drive par upload karne ke bajaye sirf LINK de sakta hai:
#   1) repo ki link_inbox.txt me ek line, ya
#   2) usi Google Drive folder me ek chhoti .txt file (links.txt) jis me lines hon.
# Har line:  Creator | URL | campaign=<campaigns.yaml wala id> | date=YYYY-MM-DD
#            Creator | URL | start=01:02:00 end=01:20:00   (sirf ye hissa download)
# Gate: link SIRF tab chalega jab campaign live+joined ho (campaigns.yaml) ya
# creator approved_creators.yaml me approved+permission_proof ke sath ho.
# Warna line log karke skip - Drive videos wali automation bilkul nahi rukti.
LINK_BLOCKED_CREATORS = ("mrbeast",)   # permission kabhi nahi mili, hamesha refuse
_roster_cache = None


def _parse_ts(txt):
    parts = [int(x) for x in str(txt).strip().split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return int(parts[0])


def parse_link_line(line):
    """Ek inbox line -> item dict ya None (comment/khali/ghalat line)."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    m = re.search(r"https?://\S+", line)
    if not m:
        print(f"[link-inbox] SKIP (URL nahi): {line[:80]}")
        return None
    url = m.group(0).rstrip(").,")
    creator, title, kv = "", "", {}
    for part in line.split("|"):
        part = part.strip()
        if not part or url in part:
            continue
        km = re.match(r"(campaign|date|start|end|title)\s*=\s*(.+)$", part, re.I)
        if km:
            key, val = km.group(1).lower(), km.group(2).strip()
            if key in ("start", "end"):   # "start=00:10:00 end=00:20:00" ek hisse me
                tm = re.match(r"[0-9:]+", val)
                val = tm.group(0) if tm else val
            kv[key] = val
        elif not creator:
            creator = part
        elif not title:
            title = part
    # start/end ek hi hisse me bhi aa sakte hain: "start=01:00 end=02:00"
    for key in ("start", "end"):
        if key not in kv:
            sm = re.search(rf"\b{key}\s*=\s*([0-9:]+)", line, re.I)
            if sm:
                kv[key] = sm.group(1)
    try:
        start = _parse_ts(kv["start"]) if kv.get("start") else None
        end = _parse_ts(kv["end"]) if kv.get("end") else None
    except ValueError:
        print(f"[link-inbox] SKIP (start/end ghalat): {line[:80]}")
        return None
    if start is not None and end is not None and end <= start:
        print(f"[link-inbox] SKIP (end <= start): {line[:80]}")
        return None
    iid = "link:" + hashlib.sha1(f"{url}|{start}|{end}".encode()).hexdigest()[:16]
    name = title or kv.get("title") or f"{creator or 'Unknown'} stream link"
    return {"id": iid, "kind": "link", "creator": creator, "name": name, "url": url,
            "campaign_id": kv.get("campaign", ""), "footage_date": kv.get("date", ""),
            "section_start": start, "section_end": end, "guest_ok": False,
            "created": _utcnow().isoformat()}


def _roster():
    global _roster_cache
    if _roster_cache is None:
        try:
            _roster_cache = yaml.safe_load(open("campaigns.yaml")) or {}
        except Exception as ex:
            print(f"[link-inbox] campaigns.yaml parh nahi saka: {ex}")
            _roster_cache = {}
    return _roster_cache


def validate_link_item(item):
    """(ok, reason). Campaign/permission gate - non-permitted link kabhi nahi chalega."""
    creator = (item.get("creator") or "").strip()
    if any(b in creator.lower() for b in LINK_BLOCKED_CREATORS):
        return False, "creator blocked (permission nahi hai)"
    if not creator:
        return False, "line me creator ka naam nahi (Creator | URL | campaign=... likho)"
    cid = (item.get("campaign_id") or "").strip()
    if cid:
        camp = next((c for c in _roster().get("campaigns", []) if c.get("id") == cid), None)
        if camp is None:
            return False, f"campaign id '{cid}' campaigns.yaml me nahi"
        if camp.get("status") != "accepting" or not camp.get("joined"):
            return False, f"campaign {cid} accepting/joined nahi (status={camp.get('status')}, joined={camp.get('joined')})"
        end = camp.get("end_date")
        if end and _utcnow().date() > datetime.date.fromisoformat(str(end)):
            return False, f"campaign {cid} khatam ho chuka ({end}) - roster update chahiye"
        allowed = [str(d) for d in (camp.get("allowed_dates") or [])]
        if allowed and item.get("footage_date") not in allowed:
            return False, f"footage date {item.get('footage_date') or 'unknown'} campaign {cid} ki allowed dates {allowed} me nahi"
        item["caption_requirements"] = list(camp.get("caption_requirements") or [])
        item["creator"] = creator or camp.get("creator", "")
        return True, f"covered by campaign {cid}"
    for c in load_creators():
        if c.get("name", "").lower() == creator.lower():
            item["permission"] = f"approved_creators.yaml: {c['name']} - {c.get('permission_proof', '')}"
            return True, f"approved creator permission ({c['name']})"
    return False, "campaign= id ya approved creator chahiye, warna clip nahi banegi"


def _link_items_from_text(text, done, created=None):
    items = []
    for line in (text or "").splitlines()[:200]:
        it = parse_link_line(line)
        if it is None or it["id"] in done:
            continue
        if created:
            it["created"] = created
        ok, reason = validate_link_item(it)
        if not ok:
            print(f"[link-inbox] SKIP {it['name']}: {reason}")
            continue
        it["link_validated"] = True
        print(f"[link-inbox] KEEP {it['name']}: {reason}")
        items.append(it)
    return items


def _repo_link_items(cfg, done):
    path = cfg.get("link_inbox_file", "link_inbox.txt")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", errors="ignore") as f:
        return _link_items_from_text(f.read(), done)


def _drive_link_items(cfg, done):
    """Usi Drive folder ki .txt files = link inbox. Video files wala rasta alag,
    bilkul waisa hi hai jaisa pehle tha (ye sirf text files parhta hai)."""
    folder = os.environ["DRIVE_FOLDER_ID"]
    params = {"q": f"'{folder}' in parents and trashed=false and mimeType='text/plain'",
              "fields": "files(id,name,createdTime,size)", "pageSize": 50,
              "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
    r = requests.get("https://www.googleapis.com/drive/v3/files",
                     headers=_drive_headers(), params=params, timeout=60)
    r.raise_for_status()
    items = []
    for f in r.json().get("files", []):
        if int(f.get("size") or 0) > 1_000_000:
            continue
        with requests.get(f"https://www.googleapis.com/drive/v3/files/{f['id']}",
                          headers=_drive_headers(),
                          params={"alt": "media", "supportsAllDrives": "true"},
                          timeout=120) as resp:
            resp.raise_for_status()
            text = resp.content.decode("utf-8", "ignore")
        print(f"[link-inbox] Drive text file: {f['name']}")
        items += _link_items_from_text(text, done, created=f.get("createdTime"))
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
    # Link inbox: alag try blocks - link file ka masla Drive/Dropbox ko nahi rokta.
    if cfg.get("use_link_inbox", True):
        try:
            items += _repo_link_items(cfg, done)
        except Exception as ex:
            print("[link-inbox] repo file error:", ex)
        if cfg.get("use_drive") and os.environ.get("GDRIVE_SA_JSON") and os.environ.get("DRIVE_FOLDER_ID"):
            try:
                items += _drive_link_items(cfg, done)
            except Exception as ex:
                print("[link-inbox] Drive text file error:", ex)
    return items


BOT_CHECK_MARKERS = ("sign in to confirm", "not a bot", "confirm you're not a bot",
                     "confirm you’re not a bot", "bot-check", "captcha")


def is_bot_check(ex):
    """True for YouTube's datacenter-IP bot wall (transient, source-specific)."""
    msg = str(ex).lower()
    return any(m in msg for m in BOT_CHECK_MARKERS)


def _dl_link(item, dest_dir, cfg):
    import yt_dlp
    height = int(cfg.get("link_max_height", 1080))
    base = {"format": f"bv*[height<={height}]+ba/b[height<={height}]/b", "merge_output_format": "mp4",
            "outtmpl": os.path.join(dest_dir, "source.%(ext)s"), "quiet": True, "noplaylist": True,
            "sleep_interval_requests": 2, "sleep_interval": 3, "max_sleep_interval": 8,
            "force_ipv4": True, "retries": 3, "fragment_retries": 3}
    # Optional cookies secret (YTDLP_COOKIES_B64): YouTube bot-check ka pakka hal.
    cookies_b64 = os.environ.get("YTDLP_COOKIES_B64") or os.environ.get("YT_COOKIES_B64")
    if cookies_b64:
        cpath = os.path.join(dest_dir, "yt-cookies.txt")
        with open(cpath, "wb") as f:
            f.write(base64.b64decode(cookies_b64))
        base["cookiefile"] = cpath
    # Section download: poori lambi VOD ke bajaye sirf chuna hua hissa.
    sec_start, sec_end = item.get("section_start"), item.get("section_end")
    if sec_start is not None or sec_end is not None:
        from yt_dlp.utils import download_range_func
        base["download_ranges"] = download_range_func(
            None, [(sec_start or 0, sec_end if sec_end is not None else float("inf"))])
        base["force_keyframes_at_cuts"] = True
    # GitHub runner IPs hit YouTube's bot wall on the default web client.
    # Alternate player clients often pass; try each before giving up.
    is_yt = "youtube." in item["url"] or "youtu.be" in item["url"]
    clients = [None, ["android_vr"], ["android"], ["ios"], ["tv"], ["mweb"], ["web_safari"]] if is_yt else [None]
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
                section_len = ((sec_end or info.get("duration") or 0) - (sec_start or 0)
                               if (sec_start is not None or sec_end is not None) else None)
                if section_len is not None:
                    if section_len < 60:
                        raise Skip("chuna hua section 60s se chhota hai")
                elif (info.get("duration") or 0) < cfg["min_source_minutes"] * 60:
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
    raise NotReady(f"yt-dlp bot-check, agli run me dobara: {item['name']}") from last


def _dl_url(url, dest):
    with requests.get(url, stream=True, timeout=900) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return dest


def fetch(item, dest_dir, cfg):
    if item["kind"] in ("youtube", "link"):
        return _dl_link(item, dest_dir, cfg)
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


_dl_youtube = _dl_link   # purana naam, compatibility ke liye
