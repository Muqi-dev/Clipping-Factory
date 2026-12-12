# Clipping Factory v3 — Bulk Queue (Google Drive / Dropbox)

Tum ek sath 10+ long videos ek Drive folder me daalte ho. Factory unhe queue me ek ek karke chalati hai:
- Roz max 10 clips (config: max_clips_per_day)
- Har video par ~2 din (config: days_per_video). Video 1 ka plan banta hai (transcribe + AI moments, sirf ek baar), phir roz 10 clips render hoti hain.
- Video ke clips khatam -> Telegram par "Video complete" -> agli video.
- Beech me nayi video daalo to wo queue ke aakhir me lag jati hai (upload time ke hisab se; queue_order: "name" se file name order bhi ho sakta hai).

## A. Google Drive setup (15GB free, recommended)
1. Drive me folder banao, e.g. `Clipping Inbox`. Folder ke URL ka last hissa = `DRIVE_FOLDER_ID`
   (drive.google.com/drive/folders/<YEH_HISSA>).
2. console.cloud.google.com -> New Project -> APIs & Services -> Library -> **Google Drive API** -> Enable.
3. IAM & Admin -> Service Accounts -> Create (naam kuch bhi) -> Done.
4. Us service account par click -> Keys -> Add key -> Create new key -> JSON. File download hogi.
5. Us JSON file ka poora text = secret `GDRIVE_SA_JSON`.
6. JSON me `client_email` hai (xxx@yyy.iam.gserviceaccount.com). Drive folder ko is email ke saath **Share** karo (Viewer kafi hai).
7. Videos ke naam "CreatorName - episode 12.mp4" rakho to clip caption me "Credit: CreatorName" khud aa jata hai.

(Dropbox free sirf 2GB deta hai, 10 long videos ke liye kam. Dropbox optional hai; SETUP ka purana tareeqa niche.)

## B. Baaki keys
1. Gemini: https://aistudio.google.com/apikey -> `GEMINI_API_KEY`
2. Telegram: @BotFather -> /newbot -> `TELEGRAM_BOT_TOKEN`; bot ko message bhejo; phir
   `https://api.telegram.org/bot<TOKEN>/getUpdates` -> `"chat":{"id":...}` = `TELEGRAM_CHAT_ID`

## C. GitHub
1. Is folder ki sab files repo `Clipping-Factory` me push karo (.github/workflows/factory.yml samet).
2. Settings -> Secrets and variables -> Actions -> New secret:
   `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GDRIVE_SA_JSON`, `DRIVE_FOLDER_ID`
3. Actions -> "Clipping Factory" -> Run workflow (pehle sirf 1-2 videos daal kar test).
4. Uske baad roz 2 baar khud chalta hai (07:30 aur 19:30 Pakistan time). Clips Telegram par aati hain.

## D. Roz ka routine
Kuch nahi. Telegram se clips download karo aur post karo. Nayi videos bas Drive folder me daalte raho.

## E. Dhyan
- Drive 15GB: 10 long 1080p videos zyada ho sakti hain. Done videos Drive se delete karte raho, ya 2 batches me daalo.
- Quality: landscape se vertical crop me upscale hota hai. Source kam az kam 1080p rakho (720p dhundhla aayega).
- Actions minutes: private repo 2000 min/month. Roz ~30-60 min lagenge, yaani limit ke qareeb. Zyada pade to repo public kar do
  (runners free; secrets safe; state me sirf clip titles/timestamps aur un clips ke words rehte hain, poora transcript nahi).
- `state/` folder mat delete karna: isi me queue ki progress hai.
- Optional: apne channel par private YouTube draft upload (`youtube_upload: true`) — setup ke steps pichli SETUP me the; keys: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN, `tools_get_youtube_token.py` se token.
- Purane tareeqe (YouTube link / podcast RSS / Dropbox) abhi bhi code me hain, `approved_creators.yaml` aur DROPBOX_* secrets se.
