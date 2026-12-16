import os, random, subprocess, cv2, numpy as np, requests

FPS = 30
MUSIC_EXT = (".mp3", ".m4a", ".wav", ".ogg", ".aac")


def _pick_music():
    d = os.path.abspath("music")
    if not os.path.isdir(d):
        return None
    files = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(MUSIC_EXT)]
    return random.choice(files) if files else None


def _smooth(a, win):
    win = max(1, int(win))
    if win == 1 or len(a) < 2:
        return np.asarray(a, dtype=float)
    pad = np.pad(a, (win, win), mode="edge")
    k = np.ones(win) / win
    return np.convolve(pad, k, mode="same")[win:-win]


def _ass_time(t):
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _hex(c, ass_tag=False):
    c = c.lstrip("#")
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{b}{g}{r}&" if ass_tag else f"&H00{b}{g}{r}"


def build_ass(words, W, H, path, style, hook_text="", dur=0.0):
    st = style
    size, per = st.get("font_size", 84), st.get("words_per_line", 3)
    text_c, hi_c, out_c = st.get("text_color", "#FFFFFF"), st.get("highlight_color", "#FFE600"), st.get("outline_color", "#000000")
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,{st.get('font', 'Montserrat')},{size},{_hex(text_c)},{_hex(text_c)},{_hex(out_c)},&H64000000,-1,0,0,0,100,100,0,0,1,{st.get('outline', 6)},2,2,60,60,{st.get('caption_margin_bottom', 520)},1
Style: Hook,{st.get('font', 'Montserrat')},{st.get('hook_font_size', 64)},&H00FFFFFF,&H00FFFFFF,&HB0000000,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,8,70,70,{st.get('hook_margin_top', 330)},1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    clean = lambda s_: s_.replace("{", "").replace("}", "").replace("\\", "").upper()
    hi_tag = "{\\c" + _hex(hi_c, True)
    pop = "\\fscx82\\fscy82\\t(0,90,\\fscx112\\fscy112)\\t(90,170,\\fscx100\\fscy100)" if st.get("pop_animation", True) else ""
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= per or w["s"] - cur[-1]["e"] > 0.7):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    lines = []
    if dur > 0 and st.get("progress_bar", True):
        bar = _hex(hi_c, True)
        lines.append(f"Dialogue: 3,{_ass_time(0)},{_ass_time(dur + 0.3)},Default,,0,0,0,,"
                     "{\\an7\\pos(0," + str(H - 18) + ")\\1c" + bar + "\\bord0\\shad0\\fscx0\\t(0," + str(int(dur * 1000)) +
                     ",\\fscx100)\\p1}m 0 0 l " + str(W) + " 0 " + str(W) + " 18 0 18{\\p0}")
    if hook_text and st.get("hook_title", True):
        secs = st.get("hook_seconds", 3.0)
        lines.append(f"Dialogue: 1,{_ass_time(0.1)},{_ass_time(secs)},Hook,,0,0,0,,{{\\fad(200,250)}}{clean(hook_text)}")
    for g in groups:
        for i, w in enumerate(g):
            end_t = g[i + 1]["s"] if i + 1 < len(g) else w["e"] + 0.15
            parts = []
            for j, x in enumerate(g):
                t = clean(x["w"])
                parts.append(hi_tag + pop + "}" + t + "{\\r}" if j == i else t)
            lines.append(f"Dialogue: 0,{_ass_time(w['s'])},{_ass_time(max(end_t, w['s'] + 0.05))},Default,,0,0,0,,{' '.join(parts)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(lines) + "\n")


YUNET_URLS = [
    "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
]


def _load_cascade():
    name = "haarcascade_frontalface_default.xml"
    paths = []
    try:
        paths.append(cv2.data.haarcascades + name)
    except Exception:
        pass
    paths.append("/tmp/" + name)
    for p in paths:
        if os.path.exists(p):
            c = cv2.CascadeClassifier(p)
            if not c.empty():
                return c
    try:
        r = requests.get("https://raw.githubusercontent.com/opencv/opencv/4.x/data/haarcascades/" + name, timeout=30)
        r.raise_for_status()
        with open("/tmp/" + name, "wb") as f:
            f.write(r.content)
        c = cv2.CascadeClassifier("/tmp/" + name)
        if not c.empty():
            return c
    except Exception as ex:
        print("Face model download fail:", ex)
    return None


def _load_yunet():
    """Behtar face detector (door/chhote chehre bhi). Download na ho to None -> Haar use hota hai."""
    path = "/tmp/yunet.onnx"
    try:
        if not os.path.exists(path) or os.path.getsize(path) < 100000:
            for url in YUNET_URLS:
                try:
                    r = requests.get(url, timeout=40)
                    if r.status_code == 200 and len(r.content) > 100000 and not r.content.startswith(b"version https://git-lfs"):
                        with open(path, "wb") as f:
                            f.write(r.content)
                        break
                except Exception:
                    continue
        if os.path.exists(path) and os.path.getsize(path) > 100000:
            return cv2.FaceDetectorYN.create(path, "", (320, 320), 0.6, 0.3, 50)
    except Exception as ex:
        print("YuNet load fail:", ex)
    return None


class Detector:
    """Chehre dhoondho (YuNet > Haar); na milen to poora insaan (HOG). Return: [(cx, cy, w, h, kind)]."""

    def __init__(self):
        self.yunet = _load_yunet()
        self.haar = None if self.yunet is not None else _load_cascade()
        self.hog = None
        print("Face detector:", "YuNet" if self.yunet is not None else ("Haar" if self.haar is not None else "none"))

    def faces(self, frame):
        H, W = frame.shape[:2]
        sw = min(W, 960)
        sc = sw / W
        small = cv2.resize(frame, (sw, int(H * sc))) if sc != 1 else frame
        out = []
        if self.yunet is not None:
            try:
                self.yunet.setInputSize((small.shape[1], small.shape[0]))
                _, res = self.yunet.detect(small)
                if res is not None:
                    out = [((r[0] + r[2] / 2) / sc, (r[1] + r[3] / 2) / sc, r[2] / sc, r[3] / sc, "face") for r in res]
            except Exception as ex:
                print("YuNet detect error, Haar par switch:", ex)
                self.yunet, self.haar = None, _load_cascade()
        elif self.haar is not None:
            g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            rects = self.haar.detectMultiScale(g, 1.08, 4, minSize=(24, 24))
            out = [((x + w / 2) / sc, (y + h / 2) / sc, w / sc, h / sc, "face") for x, y, w, h in rects]
        if not out:                                     # wide shot: poora insaan dhoondho
            if self.hog is None:
                self.hog = cv2.HOGDescriptor()
                self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
            pw = 640
            ps = pw / W
            ps_img = cv2.resize(frame, (pw, int(H * ps)))
            rects, _ = self.hog.detectMultiScale(ps_img, winStride=(8, 8), padding=(8, 8), scale=1.05)
            for x, y, w, h in rects:
                out.append(((x + w / 2) / ps, (y + h * 0.14) / ps, w * 0.35 / ps, h * 0.2 / ps, "body"))
        return out


def _mouth_roi(frame, f):
    cx, cy, w, h = f[0], f[1], f[2], f[3]
    x0, x1 = int(cx - w * 0.3), int(cx + w * 0.3)
    y0, y1 = int(cy + h * 0.05), int(cy + h * 0.5)
    H, W = frame.shape[:2]
    x0, x1, y0, y1 = max(x0, 0), min(x1, W), max(y0, 0), min(y1, H)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    g = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (32, 16)).astype(np.float32)
    return g - g.mean()


def _track_faces(path, W0, H0):
    """Speaker follow: har frame ke liye smoothed (x, y, face_height). Kai log hon to jis ka munh zyada hil raha ho wo speaker."""
    det = Detector()
    cap = cv2.VideoCapture(path)
    step = max(1, FPS // 3)
    idx, samples, tracks, cur = 0, [], [], None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if idx % step == 0:
            fl = det.faces(f)
            for t in tracks:
                t["seen"] = False
            for d in fl:
                best = min(tracks, key=lambda t: abs(t["x"] - d[0]), default=None)
                if best is None or abs(best["x"] - d[0]) > 0.12 * W0 or best["seen"]:
                    best = {"x": d[0], "y": d[1], "h": d[3], "roi": None, "ema": 0.0, "last": idx, "seen": True, "kind": d[4]}
                    tracks.append(best)
                roi = _mouth_roi(f, d) if d[4] == "face" else None
                if roi is not None and best["roi"] is not None:
                    best["ema"] = 0.6 * best["ema"] + 0.4 * float(np.abs(roi - best["roi"]).mean())
                best.update({"x": d[0], "y": d[1], "h": d[3], "roi": roi, "last": idx, "seen": True, "kind": d[4]})
            tracks = [t for t in tracks if idx - t["last"] < FPS * 3]
            live = [t for t in tracks if t["seen"]]
            if live:
                top = max(live, key=lambda t: (t["ema"], t["h"]))
                if cur is None or cur not in live or (top is not cur and top["ema"] > 1.3 * cur["ema"] + 0.5):
                    cur = top
                samples.append((idx, cur["x"], cur["y"], cur["h"]))
        idx += 1
    cap.release()
    total = max(idx, 1)
    if not samples:
        print("WARNING: koi chehra/insaan nahi mila, center crop")
        return np.full(total, W0 / 2), np.full(total, H0 / 2), np.full(total, 0.0)
    xi = [p[0] for p in samples]
    fr = np.arange(total)
    cx = _smooth(np.interp(fr, xi, [p[1] for p in samples]), FPS * 0.7)
    cy = _smooth(np.interp(fr, xi, [p[2] for p in samples]), FPS * 0.7)
    fh = _smooth(np.interp(fr, xi, [p[3] for p in samples]), FPS * 0.7)
    return cx, cy, fh


def _keep_ranges(rel, dur, cfg):
    """Bolne wale hisse rakho, lambi khamoshi (pause) kaat do. Words ke times bhi nayi timeline par shift."""
    if not rel or not cfg.get("jump_cuts", True):
        return [(0.0, dur)], rel
    pause, pin, pout = cfg.get("pause_cut_sec", 0.55), 0.10, 0.22
    ranges, a = [], max(0.0, rel[0]["s"] - pin)
    for prev, w in zip(rel, rel[1:]):
        if w["s"] - prev["e"] > pause:
            b = min(dur, prev["e"] + pout)
            ranges.append((a, b))
            a = max(b, w["s"] - pin)
    ranges.append((a, min(dur, rel[-1]["e"] + pout)))
    if len(ranges) > 25:
        ranges = [(ranges[0][0], ranges[-1][1])]
    # har range ki lambai ka cumulative offset words par lagao
    out, acc = [], 0.0
    for ra, rb in ranges:
        for w in rel:
            if ra - 0.01 <= w["s"] <= rb + 0.01:
                out.append({"w": w["w"], "s": w["s"] - ra + acc, "e": min(w["e"], rb) - ra + acc})
        acc += rb - ra
    return ranges, out


def _cut_cmd(src, start, dur, ranges, tmp):
    """Frame-snapped trim/atrim + concat: audio aur video har cut par bilkul barabar rehte hain (sync drift nahi)."""
    snap = lambda x: round(x * FPS) / FPS
    rs = [(snap(a), snap(b)) for a, b in ranges if snap(b) - snap(a) >= 1.0 / FPS]
    enc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", tmp]
    if len(rs) <= 1:
        a, b = rs[0] if rs else (0.0, dur)
        return ["ffmpeg", "-y", "-ss", f"{start + a:.3f}", "-i", src, "-t", f"{b - a:.3f}", "-r", str(FPS)] + enc
    k = len(rs)
    g = [f"[0:v]fps={FPS},split={k}" + "".join(f"[vs{i}]" for i in range(k)),
         f"[0:a]asplit={k}" + "".join(f"[as{i}]" for i in range(k))]
    for i, (a, b) in enumerate(rs):
        g.append(f"[vs{i}]trim=start={a:.5f}:end={b:.5f},setpts=PTS-STARTPTS[v{i}]")
        g.append(f"[as{i}]atrim=start={a:.5f}:end={b:.5f},asetpts=PTS-STARTPTS[a{i}]")
    g.append("".join(f"[v{i}][a{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=1[v][a]")
    return ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{dur:.3f}",
            "-filter_complex", ";".join(g), "-map", "[v]", "-map", "[a]"] + enc


def render_clip(src, start, end, words, out_path, cfg, workdir, hook=""):
    OW, OH = cfg["out_w"], cfg["out_h"]
    dur = end - start
    tmp = os.path.join(workdir, "cut.mp4")
    ass = "captions.ass"
    rel_abs = [{"w": w["w"], "s": w["s"] - start, "e": w["e"] - start}
               for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    ranges, rel = _keep_ranges(rel_abs, dur, cfg)
    # 1) accurate cut (+ pause trimming), constant 30fps (audio/video sync ke liye)
    cut = _cut_cmd(src, start, dur, ranges, tmp)
    r = subprocess.run(cut, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("cut fail: " + r.stderr[-400:])
    cap = cv2.VideoCapture(tmp)
    W0, H0 = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    cx, cy, fh = _track_faces(tmp, W0, H0)
    n = len(cx)
    build_ass(rel, OW, OH, os.path.join(workdir, ass), cfg.get("style", {}), hook, n / FPS)
    # smart zoom: har 5 sec par punch-in / punch-out, smooth transition
    step = np.array([1.0 if (int(i / FPS / 5) % 2 == 0) else cfg["zoom_level"] for i in range(n)])
    z = _smooth(step, FPS * 0.4)
    cw1 = min(H0, W0 * 16 / 9) * 9 / 16
    zf = np.where(fh > 0, np.clip(0.20 / np.maximum(fh * 0.8 / cw1, 1e-3), 1.0, 1.8), 1.0)   # chhota chehra (wide shot) -> speaker par zoom
    z = np.maximum(z, _smooth(zf, FPS * 0.8))
    base_h = min(H0, W0 * 16 / 9)

    grade = ("eq=contrast=1.06:saturation=1.15,unsharp=5:5:0.5:5:5:0.0," if cfg.get("style", {}).get("grade", True) else "")
    music = _pick_music()
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OW}x{OH}", "-r", str(FPS), "-i", "-",
           "-i", "cut.mp4"]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        gap = cfg.get("music_lufs", -22)
        spk = cfg.get("speech_lufs", -14)
        fc = (f"[0:v]{grade}ass={ass}[v];"
              f"[1:a]loudnorm=I={spk}:TP=-1.5:LRA=11,aresample=44100,asplit=2[sc][sp];"
              f"[2:a]loudnorm=I={gap}:TP=-3:LRA=7,aresample=44100[m];"
              f"[m][sc]sidechaincompress=threshold=0.05:ratio={cfg.get('music_duck_ratio', 2.5)}:attack=15:release=300[md];"
              "[sp][md]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a?", "-vf", f"{grade}ass={ass}",
                "-af", f"loudnorm=I={cfg.get('speech_lufs', -14)}:TP=-1.5:LRA=11,aresample=44100"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "5M", "-bufsize", "10M",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", "-shortest",
            os.path.abspath(out_path)]
    logf = open(os.path.join(workdir, "ffmpeg.log"), "wb")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=logf, cwd=workdir)
    cap = cv2.VideoCapture(tmp)
    for i in range(n):
        ok, f = cap.read()
        if not ok:
            break
        ch = base_h / z[i]
        cw = ch * 9 / 16
        x0 = int(np.clip(cx[i] - cw / 2, 0, max(W0 - cw, 0)))
        cyy = cy[i] + 0.10 * ch if z[i] > 1.01 else H0 / 2
        y0 = int(np.clip(cyy - ch / 2, 0, max(H0 - ch, 0)))
        crop = f[y0:y0 + int(ch), x0:x0 + int(cw)]
        proc.stdin.write(cv2.resize(crop, (OW, OH), interpolation=cv2.INTER_CUBIC).tobytes())
    cap.release()
    proc.stdin.close()
    proc.wait()
    logf.close()
    if proc.returncode != 0:
        tail = open(os.path.join(workdir, "ffmpeg.log"), errors="ignore").read()[-600:]
        raise RuntimeError("ffmpeg render fail: " + tail)
    return out_path
