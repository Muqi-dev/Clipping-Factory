import os, requests


def _api(method):
    return f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}"


def send_text(msg):
    requests.post(_api("sendMessage"), data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": msg[:4000]}, timeout=60)


def send_video(path, clip):
    tags = " ".join("#" + h for h in clip["hashtags"])
    credit = f"\n\nCredit: {clip['credit']}" if clip.get("credit") else ""
    caption = f"{clip['title']}\n\n{clip['description']}\n\n{tags}{credit}"[:1024]
    with open(path, "rb") as f:
        r = requests.post(_api("sendVideo"),
                          data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "caption": caption,
                                "supports_streaming": "true", "width": 1080, "height": 1920},
                          files={"video": f}, timeout=900)
    r.raise_for_status()
