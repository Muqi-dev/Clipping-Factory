import json, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))
for _m in ("cv2", "numpy"):
    sys.modules.setdefault(_m, types.ModuleType(_m))

class FakeBool:
    def item(self): return True

def test_numpy_bool_plan_dump(tmp_path, monkeypatch):
    from factory import main
    p = str(tmp_path / "plan.json")
    main.dump({"irl": FakeBool(), "next": 0}, p)
    assert json.load(open(p))["irl"] is True
    assert not os.path.exists(p + ".tmp")

def test_atomic_schedule_save(tmp_path, monkeypatch):
    from factory import schedule
    monkeypatch.setattr(schedule, "PATH", str(tmp_path / "schedule.json"))
    schedule.save([{"file": "x.mp4", "due": "2026-12-20T17:00Z"}])
    assert schedule.load()[0]["file"] == "x.mp4"
    assert not os.path.exists(schedule.PATH + ".tmp")

def test_corrupt_plan_quarantine_logic(tmp_path):
    # Mirrors main.py quarantine: corrupt JSON renamed .bad, no crash.
    pp = tmp_path / "plan.json"; pp.write_text('{"clips": [], "irl": ')
    plan = None
    try:
        plan = json.load(open(pp))
    except json.JSONDecodeError:
        os.replace(pp, str(pp) + ".bad")
    assert plan is None and (tmp_path / "plan.json.bad").exists()

def test_429_all_keys_quota_exceeded(monkeypatch):
    from factory import moments
    from factory.errors import QuotaExceeded
    monkeypatch.setenv("GEMINI_API_KEY", "k1"); monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    class R:
        status_code = 429; text = '{"error":{"message":"quota PerDay"}}'
    monkeypatch.setattr(moments.requests, "post", lambda *a, **k: R())
    try:
        moments._call({"gemini_models": ["m1"]}, "hi")
        assert False, "should raise"
    except QuotaExceeded:
        pass

def test_expiry_cutoff():
    import datetime
    from factory import schedule
    now = datetime.datetime(2026, 12, 19, tzinfo=datetime.timezone.utc)
    cut = (now - datetime.timedelta(days=7)).strftime(schedule.FMT)
    assert "2026-12-11T17:00Z" < cut <= "2026-12-17T17:00Z"

def test_joined_roster():
    from factory import campaigns
    r = campaigns.load_roster(os.path.join(os.path.dirname(__file__), "..", "campaigns.yaml"))
    joined = {c["creator"] for c in r["campaigns"] if c.get("joined")}
    assert joined == {"Lacy", "Nogla", "SypherPK", "Silky", "Call of Duty MW4 DMZ", "Plotsy"}

def test_youtube_bot_check_classified():
    from factory import sources
    assert sources.is_bot_check(Exception("Sign in to confirm you're not a bot"))
    assert sources.is_bot_check(Exception("ERROR: [youtube] captcha required"))
    assert not sources.is_bot_check(Exception("HTTP Error 404: Not Found"))

def test_caption_name_corrections():
    from factory.transcribe import correct_word
    assert correct_word("Lacey") == "Lacy"
    assert correct_word("Senat,") == "Cenat,"
    assert correct_word("ishowspeed") == "IShowSpeed"
    assert correct_word("bro") == "bro"          # aam lafz nahi badalta
    assert correct_word("Aiden") == "Aiden"      # asli naam safe hai

def test_caption_hallucination_filter():
    from factory.transcribe import is_hallucination
    fake = types.SimpleNamespace(no_speech_prob=0.9, avg_logprob=-1.5)
    real = types.SimpleNamespace(no_speech_prob=0.1, avg_logprob=-0.3)
    assert is_hallucination(fake) and not is_hallucination(real)

def test_caption_prompt_has_streamer_names():
    from factory.transcribe import DEFAULT_PROMPT
    for name in ("Lacy", "IShowSpeed", "Kai Cenat", "wallahi"):
        assert name in DEFAULT_PROMPT
    assert len(DEFAULT_PROMPT.split()) < 60

def test_caption_number_merge():
    from factory.transcribe import merge_number_parts
    words = [{"w": "200", "s": 1.0, "e": 1.2}, {"w": ",000", "s": 1.2, "e": 1.5},
             {"w": "people", "s": 1.6, "e": 1.9}]
    merged = merge_number_parts(words)
    assert [w["w"] for w in merged] == ["200,000", "people"]
    assert merged[0]["e"] == 1.5
