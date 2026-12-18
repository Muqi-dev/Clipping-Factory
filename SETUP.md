# Clipping Factory v4 — Auto Post (YouTube + Facebook + Instagram), US-time schedule

Flow: Drive me long videos -> render workflow roz clips banata hai aur GitHub Release "queue" me rakhta hai ->
poster workflow har ghante US-time slot par YouTube / Facebook Reels / Instagram Reels par post karta hai.
TikTok: abhi Telegram se (neeche note).

## 0. Pehle Telegram 404 theek karo (optional, ab sirf notification/backup)
404 ka matlab bot token galat/khali hai. Check:
1. Repo -> Settings -> Secrets: naam bilkul `TELEGRAM_BOT_TOKEN`.
2. Value format `123456789:AAH...` — bina "bot" lafz, space, quotes ke.
3. Browser me kholo: https://api.telegram.org/bot<TOKEN>/getMe  -> `"ok":true` aana chahiye.
4. `TELEGRAM_CHAT_ID`: bot ko /start bhejo, phir .../getUpdates me `"chat":{"id":...}`.
(Node.js 20 deprecated warning bekaar hai, ignore karo.)

## 1. Pehle se chal rahe secrets
GEMINI_API_KEY, GDRIVE_SA_JSON, DRIVE_FOLDER_ID (aur Telegram wale).

## 2. Facebook Page + Instagram (official API, free)
Zarurat: Instagram account Business/Creator ho aur ek Facebook Page se linked ho.
1. developers.facebook.com -> My Apps -> Create App (type: Business). App ko **Development mode** me rehne do
   (apne hi accounts ke liye App Review nahi chahiye; tum app ke admin ho).
2. Tools -> Graph API Explorer: apni app select karo, User Token lo, permissions tick karo:
   `pages_show_list, pages_read_engagement, pages_manage_posts, instagram_basic, instagram_content_publish`
   (zarurat par `business_management`). Generate Access Token.
3. PC par: `pip install requests` phir
   `python tools_meta_tokens.py APP_ID APP_SECRET <wo short token>`
   Output me aayega: `FB_PAGE_ID`, `META_PAGE_TOKEN`, `IG_USER_ID`. Teeno GitHub Secrets me daalo.
4. config.yaml: `platforms.facebook / instagram: true` (default true).

## 3. YouTube (auto-public ke liye audit chahiye)
1. console.cloud.google.com -> project -> "YouTube Data API v3" Enable.
2. OAuth consent screen: External -> **Publish app (In production)**.
3. Credentials -> OAuth client -> Desktop app -> Client ID/Secret.
4. PC par: `python tools_get_youtube_token.py CLIENT_ID CLIENT_SECRET` -> refresh token.
5. Secrets: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.
6. **Dhyan**: Google naye unverified API projects ki uploads private lock kar deta hai jab tak "YouTube API Services audit"
   pass na ho (form bharna hota hai, free hai, kuch hafte lag sakte hain). Tab tak upload private jati hai aur tum Studio se public karte ho.
   Audit ke liye apply karo; pass hone par kuch badalna nahi, khud public hone lagegi.
   Quota ab Google ke docs ke mutabiq ~100 uploads/din hai, 10 clips ke liye kaafi.

## 4. TikTok
TikTok ki apni API unaudited app ko sirf private posts deti hai, aur audit ke rules personal/internal tools ke liye nahi hain.
Isliye abhi: `telegram_send_clips: true` rakho, clips Telegram par aati hain, TikTok par ek tap me post karo.
Agla option: Buffer (free plan me 3 channels, API bhi free plan me) — chaho to alag se wire kar denge.

## 5. Schedule (US audience)
`config.yaml` -> `timezone: America/New_York`, `post_hours: [...]`. Entries ki ginti = roz ke clips.
Presets file me likhe hain (10 / 5 / 4 clips). Ye general andaze hain, apne analytics se badlo.
Render roz 07:30 aur 13:30 Pakistan time par chalta hai; poster US 9am se raat tak har ghante.

## 6. Music
`music/` folder me royalty-free mp3 daalo. Har clip par random track halki volume par chalta hai aur bolte waqt dheema ho jata hai.
Popular gaane mat daalo (claim/mute/strike). Folder khali ho to music nahi lagta.

## 7. Titles
Video ka naam `IShowSpeed - Podcast Ep 3.mp4` jaisa rakho: AI naam ko title aur hashtag me daalta hai (jab transcript se bhi match kare).

## 8. Drive se purani video delete
Telegram par "Video complete" aaye ya `state/processed.json` me wo video "videos" me ho, tab delete karo (trash bhi khali karo).
Beech me delete mat karo: roz ka render usi file ko dobara download karta hai.

## 9. GitHub
Is zip ki files repo me daalo (purani overwrite). Actions me do workflows: "Clipping Factory (render)" aur "Auto Poster".
Pehle render ko Run workflow se chalao; Actions -> Releases me `queue` bante dekho; phir "Auto Poster" manual run se test (jab koi clip due ho).
Repo **public** rakho: render + poster ke minutes private repo ki 2000 min/month limit se zyada ho jate hain.
(Public me `queue` release ke clips post hone tak dikh sakte hain, post ke baad delete ho jate hain.)

## Gemini key (v4.2)
Run ke shuru me key check hota hai; galat ho to Telegram par saaf message aata hai aur run foran ruk jati hai (transcribe ka waqt zaaya nahi hota).
Key theek karne ke liye: aistudio.google.com/apikey -> Create API key (alag project me, taake dusre projects ki quota na bate)
-> browser me test: https://generativelanguage.googleapis.com/v1beta/models?key=TUMHARI_KEY  (models ki list aani chahiye)
-> GitHub secret `GEMINI_API_KEY` update karo (sirf key paste karo, aage peeche space ya quotes nahi).

## Clips ki tadaad
`minutes_per_clip: 2.0` => 11 min ~5-6 clips, 1 ghanta ~30 clips. 20-30 clips 11 min se nikalna mumkin nahi (30-60 sec ki clips = poori video).
Zyada chahiye to minutes_per_clip kam karo (1.2) aur min_clip_sec 20 karo; quality aur variety kam hogi.

## v5: kya naya hai
- Har ghante sirf 1 clip post hoti hai (config `max_posts_per_run`); backlog ek ek karke nikalta hai, ek sath nahi.
- Instagram: do baar resumable upload, phir `video_url` fallback; fail par Telegram message me file size aur har attempt ka error.
  Fail hui posts agle din dobara try hoti hain.
- Clipper: har clip ke liye 2nd AI pass (`refine`) jo clip ko sahi hook se shuru karta hai aur interviewer ka sawal hata deta hai;
  clip ke andar lambi khamoshi (`jump_cuts`) kat jati hai.
- Music: `music_lufs` (default -23) se bolne wale se kam par lekin saaf sunai deta hai; bolte waqt halka dabta hai.
- TikTok: Buffer ke zariye (neeche).

## TikTok via Buffer (free plan)
1. buffer.com par free account banao, **TikTok account connect** karo (Channels -> Connect).
2. publish.buffer.com/settings/api -> API key banao. **Scopes me assets:write, assets:read aur posts wale sab tick karo**
   (assets:write ke baghair upload 403 deta hai).
3. PC par check: `python tools_buffer_ids.py BUFFER_API_KEY`. Output me `"service": "tiktok"` wala channel dikhna chahiye.
4. GitHub secret: `BUFFER_API_KEY` (optional: `BUFFER_ORG_ID`, `BUFFER_TIKTOK_CHANNEL_ID`; na doge to khud dhoondh leta hai).
5. config.yaml me `platforms.tiktok: true`.
Buffer clip apne server par upload karta hai, aur tumhare US slot (ya kam az kam 3 min baad) par TikTok par bhejta hai.
Dhyan: Buffer me agar TikTok channel "reminders" par set ho to wo notification bhejta hai, khud post nahi karta.

## Kali / Linux par pip error
Kali "externally managed" kehta hai. Virtual env banao:
  cd ~/Downloads/Clipping-Factory        (jahan zip extract kiya)
  python3 -m venv ~/venv
  ~/venv/bin/pip install requests
  ~/venv/bin/python tools_get_youtube_token.py CLIENT_ID CLIENT_SECRET

## YouTube token: manual tareeqa (OAuth Playground) — script ki zaroorat nahi
Web application client bilkul theek hai (redirect URI: https://developers.google.com/oauthplayground).
1. Google Cloud -> Google Auth Platform -> **Branding**: App name, User support email, Developer contact email,
   Application home page, Privacy policy link bharo -> Save. (docs/ folder GitHub Pages par daal kar links bana sakte ho.)
2. **Audience** -> Publish app -> In production -> Confirm.
3. developers.google.com/oauthplayground -> gear: Use your own OAuth credentials, Access type = Offline, Client ID/Secret paste.
4. Scope box: https://www.googleapis.com/auth/youtube.upload -> Authorize APIs -> apna Google account / channel chuno
   -> "not verified" par Advanced -> Continue -> Allow.
5. Exchange authorization code for tokens -> **Refresh token** copy -> GitHub secret YT_REFRESH_TOKEN
   (saath me YT_CLIENT_ID, YT_CLIENT_SECRET).
Agar "Access blocked / access_denied" aaye: app abhi Testing me hai. Audience -> Test users -> apni Gmail add karo, ya Publish karo.

## v6 (is chat ke fixes)
- A/V sync: pause-cut ab frame-snapped trim/concat se hota hai (pehle audio dheere dheere aage/peeche hota tha; test me confirm hua).
- Speaker focus: chehra (YuNet, na mile to Haar), wide shot me poora insaan (HOG); do log hon to jis ka munh zyada hil raha ho; chhota chehra ho to us par zoom.
- Look: zyada bold captions, halka colour grade + sharpness, neeche progress bar (config `style:`).
- Poster: duplicate file names ka bug fix (naye clips ke naam unique), Telegram par har post ki report (kahan OK, kahan fail + link),
  aur agar YouTube/TikTok ka secret nahi mila to wo bhi report me likha aata hai.
- YouTube tab chalega jab teeno secrets hon: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.

## v7
- Auto Poster: ek gum file poori queue nahi rokti (skip + Telegram note); crash par bhi Telegram alert.
- Hook text typewriter jaisa type hota hai + keyboard click awaaz (config `style.typing_sfx`).
- Livestream / IRL: lambi video (>90 min) ya naam me irl/stream/live => IRL mode. Layout auto: wide/task ho to split
  (upar poora scene, neeche speaker/task close-up). Prompt IRL ke liye alag.
- Render safe-mode: koi advanced feature fail ho to simple crop+captions se clip phir bhi ban jati hai.
- Har kharab clip skip hoti hai, baqi chalti hain; har skip/error Telegram par aata hai.
- Dhyan (lambi streams): Actions runner par ~14GB free disk (ab zyada free karte hain), job limit 6 ghante.
  Bohat bari file ho to Drive me 1080p/4-6 Mbps compress karke daalo.

## v8
- Sirf viral clips: high energy / controversial hot take / dil ko chhoone wali real-life advice. `min_score: 8`, `minutes_per_clip: 15`.
  1 ghante me 2-4 clips normal hai; koi viral moment na ho to video "0 clips" mark hoti hai (dobara retry nahi).
- Captions ke saath halke emojis (pop-in sticker), AI har sentence ke hisab se chunta hai (`style.emojis`).
- Do log alag alag baithe hon (ya wide/IRL): split layout, upar dono dikhte hain (halka punch-in zoom), neeche jo bol raha ho uska close-up.
- Telegram: har post par clip ki video + har platform ka status/link. Ek run me poori hui videos ka ek hi "Drive se delete kar sakte ho" message.
- Posting: roz 3 clips US Eastern 12:00, 16:00, 20:00; Facebook sirf 12:00 aur 20:00 (`platform_hours`).
- Queue reset: Actions -> "Reset Queue (manual)" -> flush_unposted (purani look wali clips hatao) / redo_videos (Drive ki videos naye code se dobara).
- Runner par `fonts-noto-color-emoji` (emoji ke liye) aur Pillow install hote hain.

## v9 (errors fix)
- Poster ab sirf SLOT par post karta hai: roz len(post_hours) clips (ab 3), har slot par ek. Backlog bhi isi raftaar se (pehle har ghante nikal raha tha).
- Aaj ki limit: TikTok/Buffer (15/din) ya YouTube upload limit lage to us platform ko aaj ke liye rok deta hai (error nahi, "WAIT"). Aaj 3 baar kisi platform par fail => aaj us par aur try nahi.
- Ek clip ek platform par sirf ek baar (duplicate entries se dobara post nahi). Ek clip ek platform par 6 baar fail => chhod di.
- YouTube error ab asli wajah (Google ka jawab) ke saath Telegram par aata hai; title/description saaf ho kar jata hai.
- Render: posting se alag, queue me `render_buffer_clips` (9) unposted clips rakhta hai; podcast/interview se kam az kam 1 clip; IRL/walking videos (naam me irl/walking/stream/live/vlog ya 90+ min) se ~5 min me 1 clip, alag alag log/jagah.
- Reset Queue: `clear_all` poori queue saaf karta hai.
