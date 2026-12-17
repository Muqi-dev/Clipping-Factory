import os, requests


def _cfg():
    t = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip().strip("\"'")
    if t.lower().startswith("bot"):
        t = t[3:]
    return t, os.environ.get("TELEGRAM_CHAT_ID", "").strip().strip("\"'")


def _api(method):
    return f"https://api.telegram.org/bot{_cfg()[0]}/{method}"


def check():
    """Telegram ab sirf notification/backup hai. Galat ho to saaf message, kaam rukta nahi."""
    t, c = _cfg()
    if not t or not c:
        print("WARNING: TELEGRAM_BOT_TOKEN ya TELEGRAM_CHAT_ID secret khali hai (secret ka naam bilkul sahi likho).")
        return False
    r = requests.get(_api("getMe"), timeout=30)
    if r.status_code != 200:
        print(f"WARNING: Telegram token galat (HTTP {r.status_code}). Token ka format 123456789:AAH... hona chahiye, "
              "bina 'bot' lafz, space ya quotes ke.")
        return False
    return True


def send_text(msg):
    try:
        r = requests.post(_api("sendMessage"), data={"chat_id": _cfg()[1], "text": msg[:4000]}, timeout=60)
        if r.status_code != 200:
            print("Telegram text fail:", r.status_code, r.text[:200])
    except Exception as ex:
        print("Telegram text error:", ex)


def send_video(path, clip):
    if os.path.getsize(path) > 49 * 1024 * 1024:
        print("Telegram: clip 50MB se bari, skip")
        return
    tags = " ".join("#" + h for h in clip["hashtags"])
    credit = f"\n\nCredit: {clip['credit']}" if clip.get("credit") else ""
    cap = f"{clip['title']}\n\n{clip['description']}\n\n{tags}{credit}"[:1024]
    try:
        with open(path, "rb") as f:
            r = requests.post(_api("sendVideo"), data={"chat_id": _cfg()[1], "caption": cap, "supports_streaming": "true",
                                                       "width": 1080, "height": 1920}, files={"video": f}, timeout=900)
        if r.status_code != 200:
            print("Telegram video fail:", r.status_code, r.text[:200])
    except Exception as ex:
        print("Telegram video error:", ex)


def send_clip_report(path, caption):
    """Post hui clip ki video + status caption Telegram par. Caption lamba ho to alag text bhi bhejo."""
    short = caption if len(caption) <= 1000 else caption[:990] + "\n..."
    try:
        if os.path.getsize(path) > 49 * 1024 * 1024:
            send_text(caption)
            return
        with open(path, "rb") as f:
            r = requests.post(_api("sendVideo"), data={"chat_id": _cfg()[1], "caption": short, "supports_streaming": "true",
                                                       "width": 1080, "height": 1920}, files={"video": f}, timeout=900)
        if r.status_code != 200:
            print("Telegram report video fail:", r.status_code, r.text[:200])
            send_text(caption)
        elif len(caption) > 1000:
            send_text(caption)
    except Exception as ex:
        print("Telegram report error:", ex)
        send_text(caption)
