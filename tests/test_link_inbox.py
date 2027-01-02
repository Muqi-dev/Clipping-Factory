"""Link inbox (yt-dlp bridge) tests. unittest style: pytest aur unittest dono chalein."""
import os, sys, types, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.chdir(os.path.join(os.path.dirname(__file__), ".."))  # campaigns/approved yaml yahin hain


class TestParse(unittest.TestCase):
    def test_full_line(self):
        from factory import sources
        it = sources.parse_link_line(
            "Silky | https://www.twitch.tv/videos/123 | campaign=silky-reach-pool | start=00:42:00 end=01:05:00")
        self.assertEqual(it["kind"], "link")
        self.assertEqual(it["creator"], "Silky")
        self.assertEqual(it["campaign_id"], "silky-reach-pool")
        self.assertEqual((it["section_start"], it["section_end"]), (2520, 3900))
        self.assertTrue(it["id"].startswith("link:"))

    def test_comment_and_garbage_skip(self):
        from factory import sources
        self.assertIsNone(sources.parse_link_line("# comment"))
        self.assertIsNone(sources.parse_link_line("koi link nahi"))
        self.assertIsNone(sources.parse_link_line("Lacy | https://x.tv/v | start=02:00 end=01:00"))

    def test_same_link_same_id(self):
        from factory import sources
        a = sources.parse_link_line("Lacy | https://youtu.be/abc")
        b = sources.parse_link_line("Lacy | https://youtu.be/abc")
        self.assertEqual(a["id"], b["id"])


class TestGate(unittest.TestCase):
    def _item(self, line):
        from factory import sources
        return sources.parse_link_line(line)

    def test_live_joined_campaign_ok(self):
        from factory import sources
        it = self._item("Silky | https://www.twitch.tv/videos/1 | campaign=silky-reach-pool")
        ok, reason = sources.validate_link_item(it)
        self.assertTrue(ok, reason)
        self.assertIn("Credit: Silky", it["caption_requirements"])

    def test_no_campaign_no_permission_refused(self):
        from factory import sources
        it = self._item("IShowSpeed | https://www.youtube.com/watch?v=xyz")
        ok, _ = sources.validate_link_item(it)
        self.assertFalse(ok)   # non-permitted Speed link kabhi nahi chalega

    def test_mrbeast_always_refused(self):
        from factory import sources
        it = self._item("MrBeast | https://www.youtube.com/watch?v=xyz | campaign=silky-reach-pool")
        ok, _ = sources.validate_link_item(it)
        self.assertFalse(ok)

    def test_approved_creator_permission_ok(self):
        from factory import sources
        it = self._item("Lacy | https://www.youtube.com/watch?v=abc | date=2027-01-02")
        ok, reason = sources.validate_link_item(it)
        self.assertTrue(ok, reason)
        self.assertIn("Lacy", it["permission"])

    def test_unknown_campaign_refused(self):
        from factory import sources
        it = self._item("Silky | https://www.twitch.tv/videos/1 | campaign=nahi-hai")
        ok, _ = sources.validate_link_item(it)
        self.assertFalse(ok)

    def test_bare_url_refused(self):
        from factory import sources
        it = self._item("https://www.youtube.com/watch?v=abc")
        ok, _ = sources.validate_link_item(it)
        self.assertFalse(ok)


class TestDiscoverAndGateItems(unittest.TestCase):
    def test_text_inbox_dedup_and_skip(self):
        from factory import sources
        text = ("# comment\n"
                "Silky | https://www.twitch.tv/videos/9 | campaign=silky-reach-pool\n"
                "IShowSpeed | https://www.youtube.com/watch?v=nope\n")
        items = sources._link_items_from_text(text, done={})
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["link_validated"])
        again = sources._link_items_from_text(text, done={items[0]["id"]: {}})
        self.assertEqual(again, [])   # processed link dobara nahi

    def test_tier_a_gate_keeps_validated_link_and_drive(self):
        from factory import campaigns, sources
        link = sources._link_items_from_text(
            "Lacy | https://www.youtube.com/watch?v=abc", done={})[0]
        drive = {"id": "drive:1", "kind": "drive", "name": "Lacy - ep.mp4",
                 "creator": "Lacy", "created": "2027-01-02T00:00:00+00:00"}
        kept = campaigns.gate_items([drive, link], campaigns.load_roster(),
                                    log=lambda *a: None)
        self.assertEqual({i["kind"] for i in kept}, {"drive", "link"})


class TestFetchMock(unittest.TestCase):
    def test_fetch_uses_ytdlp_with_section_and_cookies(self):
        import base64, tempfile
        from factory import sources
        captured = {}

        class FakeYDL:
            def __init__(self, opts):
                captured.update(opts)
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def extract_info(self, url, download=False):
                return {"duration": 7200, "live_status": "was_live"}
            def download(self, urls):
                captured["urls"] = urls
                with open(os.path.join(captured["_dest"], "source.mp4"), "wb") as f:
                    f.write(b"x")

        fake = types.ModuleType("yt_dlp")
        fake.YoutubeDL = FakeYDL
        utils = types.ModuleType("yt_dlp.utils")
        utils.download_range_func = lambda chapters, ranges: ("ranges", ranges)
        fake.utils = utils
        sys.modules["yt_dlp"] = fake
        sys.modules["yt_dlp.utils"] = utils
        os.environ["YTDLP_COOKIES_B64"] = base64.b64encode(b"# cookies").decode()
        try:
            with tempfile.TemporaryDirectory() as d:
                captured["_dest"] = d
                it = sources.parse_link_line(
                    "Silky | https://www.twitch.tv/videos/9 | campaign=silky-reach-pool | start=00:10:00 end=00:20:00")
                out = sources.fetch(it, d, {"min_source_minutes": 10, "link_max_height": 1080})
                self.assertTrue(out.endswith("source.mp4"))
                self.assertEqual(captured["download_ranges"], ("ranges", [(600, 1200)]))
                self.assertTrue(captured["force_keyframes_at_cuts"])
                self.assertTrue(os.path.exists(captured["cookiefile"]))
                self.assertNotIn("extractor_args", captured)  # Twitch par YT clients nahi
        finally:
            os.environ.pop("YTDLP_COOKIES_B64", None)
            sys.modules.pop("yt_dlp", None)
            sys.modules.pop("yt_dlp.utils", None)


if __name__ == "__main__":
    unittest.main()
