"""Caption transcription (P-A fix, 2027-01-02).

Lacy11 captions ghalat aayi thin kyunki base model + auto language +
koi naam prompt nahi tha. Ab: small model, English lock, streamer
naam/slang prompt, beam search, hallucination filter, aur har word
ki confidence record hoti hai taake low-confidence words log me
nazar aayen (chup-chaap ghalat caption nahi jata).
"""
import re

from faster_whisper import WhisperModel

# Whisper ko naam ki sahi spelling sikhane ke liye. Sirf naam/slang,
# koi jumla nahi jo transcript me ghus jaye. 224 token se kam rakho.
DEFAULT_PROMPT = (
    "Lacy, Ron, IShowSpeed, Kai Cenat, JasonTheWeen, Adin Ross, Silky, "
    "Clix, YourRAGE, SypherPK, Jynxzi, CaseOh, MrBeast, Ronaldo, FaZe, "
    "AMP, CORE, chat, bro, wallahi, no cap, clip it, let's go, W, L"
)

# Sirf woh ghaltiyan jo hamesha ghalat hoti hain (asli lafz nahi banta).
# "aiden" jaisi cheezen nahi: woh asli naam bhi ho sakta hai.
CORRECTIONS = {
    "lacey": "Lacy",
    "senat": "Cenat",
    "ishowspeed": "IShowSpeed",
    "mrbeast": "MrBeast",
    "yourrage": "YourRAGE",
    "caseoh": "CaseOh",
    "sypherpk": "SypherPK",
    "jasontheween": "JasonTheWeen",
    "walahi": "wallahi",
    "wallah": "wallahi",
}

LOW_CONF = 0.35  # is se neeche word log me flag hoga


def correct_word(word):
    """Naam ki ghalat spelling theek karo, punctuation waisa hi rakho."""
    m = re.match(r"^([^\w']*)([\w']+)([^\w']*)$", word)
    if not m:
        return word
    pre, core, post = m.groups()
    fixed = CORRECTIONS.get(core.lower())
    return pre + fixed + post if fixed else word


def merge_number_parts(words):
    """Whisper "200" ",000" alag deta hai; caption me "200,000" ek word."""
    out = []
    for w in words:
        if out and re.match(r"^[,.]\d+$", w["w"]):
            out[-1]["w"] += w["w"]
            out[-1]["e"] = w["e"]
        else:
            out.append(dict(w))
    return out


def is_hallucination(seg):
    """Khamoshi par bana hua jumla: no-speech zyada + confidence kam."""
    return (getattr(seg, "no_speech_prob", 0.0) > 0.6
            and getattr(seg, "avg_logprob", 0.0) < -1.0)


def transcribe(path, model_name="small", language="en", initial_prompt=None):
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, info = model.transcribe(
        path,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        language=language or "en",
        initial_prompt=initial_prompt or DEFAULT_PROMPT,
        beam_size=5,
        best_of=5,
        temperature=[0.0, 0.2, 0.4],  # pehla fail ho tabhi garam try
        condition_on_previous_text=False,  # ek ghalti aage na ghusaye
        no_speech_threshold=0.6,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
        hallucination_silence_threshold=2.0,
    )
    out, low = [], []
    for s in segs:
        if is_hallucination(s):
            print(f"[caption] hallucination segment drop: {s.text.strip()!r}")
            continue
        words = []
        for w in (s.words or []):
            text = correct_word(w.word.strip())
            if not text:
                continue
            prob = float(getattr(w, "probability", 1.0) or 0.0)
            words.append({"w": text, "s": float(w.start),
                          "e": float(w.end), "p": round(prob, 3)})
            if prob < LOW_CONF:
                low.append(f"{text}({prob:.2f}@{w.start:.1f}s)")
        words = merge_number_parts(words)
        if words:
            out.append({"start": float(s.start), "end": float(s.end),
                        "text": " ".join(w["w"] for w in words),
                        "words": words})
    if low:
        print(f"[caption] LOW-CONFIDENCE {len(low)} words: " + ", ".join(low[:30]))
    print(f"[caption] {len(out)} segments, language={info.language} "
          f"({info.language_probability:.2f}), model={model_name}")
    return out
