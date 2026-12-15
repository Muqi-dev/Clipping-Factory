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


def build_ass(words, W, H, path, style, hook_text=""):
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


def _track_faces(path, W0, H0):
    """Har frame ke liye smoothed (x, y) face center. Face na mile to frame center."""
    cascade = _load_cascade()
    cap = cv2.VideoCapture(path)
    if cascade is None:
        print("WARNING: face detection model nahi mila, center crop use hoga")
        n = max(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), 1)
        cap.release()
        return np.full(n, W0 / 2), np.full(n, H0 / 2)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, FPS // 3)
    idx, pts = 0, []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if idx % step == 0:
            sw = 640
            sh = int(sw * H0 / W0)
            g = cv2.cvtColor(cv2.resize(f, (sw, sh)), cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(g, 1.1, 5, minSize=(40, 40))
            if len(faces):
                x, y, w, h = max(faces, key=lambda b: b[2] * b[3])
                pts.append((idx, (x + w / 2) / sw * W0, (y + h / 2) / sh * H0))
        idx += 1
    cap.release()
    total = max(idx, n, 1)
    if not pts:
        return np.full(total, W0 / 2), np.full(total, H0 / 2)
    xi = [p[0] for p in pts]
    cx = np.interp(np.arange(total), xi, [p[1] for p in pts])
    cy = np.interp(np.arange(total), xi, [p[2] for p in pts])
    return _smooth(cx, FPS * 1.2), _smooth(cy, FPS * 1.2)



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


def render_clip(src, start, end, words, out_path, cfg, workdir, hook=""):
    OW, OH = cfg["out_w"], cfg["out_h"]
    dur = end - start
    tmp = os.path.join(workdir, "cut.mp4")
    ass = "captions.ass"
    rel_abs = [{"w": w["w"], "s": w["s"] - start, "e": w["e"] - start}
               for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    ranges, rel = _keep_ranges(rel_abs, dur, cfg)
    # 1) accurate cut (+ pause trimming), constant 30fps (audio/video sync ke liye)
    if len(ranges) == 1:
        a, b = ranges[0]
        cut = ["ffmpeg", "-y", "-ss", f"{start + a:.3f}", "-i", src, "-t", f"{b - a:.3f}", "-r", str(FPS),
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", tmp]
    else:
        expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in ranges)
        cut = ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{dur:.3f}",
               "-vf", f"fps={FPS},select='{expr}',setpts=N/FRAME_RATE/TB",
               "-af", f"aselect='{expr}',asetpts=N/SR/TB",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", tmp]
    r = subprocess.run(cut, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("cut fail: " + r.stderr[-400:])
    build_ass(rel, OW, OH, os.path.join(workdir, ass), cfg.get("style", {}), hook)

    cap = cv2.VideoCapture(tmp)
    W0, H0 = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    cx, cy = _track_faces(tmp, W0, H0)
    n = len(cx)
    # smart zoom: har 5 sec par punch-in / punch-out, smooth transition
    step = np.array([1.0 if (int(i / FPS / 5) % 2 == 0) else cfg["zoom_level"] for i in range(n)])
    z = _smooth(step, FPS * 0.4)
    base_h = min(H0, W0 * 16 / 9)

    music = _pick_music()
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OW}x{OH}", "-r", str(FPS), "-i", "-",
           "-i", "cut.mp4"]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        gap = cfg.get("music_lufs", -22)
        spk = cfg.get("speech_lufs", -14)
        fc = (f"[0:v]ass={ass}[v];"
              f"[1:a]loudnorm=I={spk}:TP=-1.5:LRA=11,aresample=44100,asplit=2[sc][sp];"
              f"[2:a]loudnorm=I={gap}:TP=-3:LRA=7,aresample=44100[m];"
              f"[m][sc]sidechaincompress=threshold=0.05:ratio={cfg.get('music_duck_ratio', 2.5)}:attack=15:release=300[md];"
              "[sp][md]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a?", "-vf", f"ass={ass}",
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
