import os, random, subprocess, cv2, numpy as np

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


def build_ass(words, W, H, path, per=3):
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Montserrat,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,520,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    clean = lambda s: s.replace("{", "").replace("}", "").replace("\\", "").upper()
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= per or w["s"] - cur[-1]["e"] > 0.7):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    lines = []
    for g in groups:
        for i, w in enumerate(g):
            end = g[i + 1]["s"] if i + 1 < len(g) else w["e"] + 0.15
            parts = []
            for j, x in enumerate(g):
                t = clean(x["w"])
                parts.append("{\\c&H00FFFF&}" + t + "{\\c&HFFFFFF&}" if j == i else t)
            lines.append(f"Dialogue: 0,{_ass_time(w['s'])},{_ass_time(max(end, w['s'] + 0.05))},Default,,0,0,0,,{' '.join(parts)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(lines) + "\n")


def _track_faces(path, W0, H0):
    """Har frame ke liye smoothed (x, y) face center. Face na mile to frame center."""
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(path)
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


def render_clip(src, start, end, words, out_path, cfg, workdir):
    OW, OH = cfg["out_w"], cfg["out_h"]
    dur = end - start
    tmp = os.path.join(workdir, "cut.mp4")
    ass = "captions.ass"
    # 1) accurate cut, constant 30fps (audio/video sync ke liye)
    subprocess.run(["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{dur:.3f}", "-r", str(FPS),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", tmp],
                   check=True, capture_output=True)
    rel = [{"w": w["w"], "s": w["s"] - start, "e": w["e"] - start}
           for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    build_ass(rel, OW, OH, os.path.join(workdir, ass))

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
        fc = (f"[0:v]ass={ass}[v];[1:a]asplit=2[sc][sp];[2:a]volume={cfg.get('music_volume', 0.22)}[m];"
              "[m][sc]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[md];"
              "[sp][md]amix=inputs=2:duration=first:normalize=0[a]")
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a?", "-vf", f"ass={ass}"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "5M", "-bufsize", "10M",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest",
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
