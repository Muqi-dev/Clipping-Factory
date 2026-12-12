from faster_whisper import WhisperModel


def transcribe(path, model_name="base", language=None):
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, info = model.transcribe(path, word_timestamps=True, vad_filter=True, language=language)
    out = []
    for s in segs:
        out.append({
            "start": s.start, "end": s.end, "text": s.text.strip(),
            "words": [{"w": w.word.strip(), "s": w.start, "e": w.end} for w in (s.words or []) if w.word.strip()],
        })
    return out
