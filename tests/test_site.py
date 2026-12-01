import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent import config, content, digest, site


def make_digest(day: str, title: str = "Paper") -> dict:
    return {
        "date": day,
        "generated_at": f"{day}T22:20:00+00:00",
        "candidates": {},
        "usage": {},
        "items": [
            {
                "id": "arxiv:2611.00001",
                "title": title,
                "url": "https://arxiv.org/abs/2611.00001",
                "category": "VLM",
                "sources": ["hf_daily", "hackernews"],
                "signals": {"hf_upvotes": 12, "hn_points": 80},
                "links": {"arxiv": "https://arxiv.org/abs/2611.00001", "code": "javascript:alert(1)"},
                "media": {"type": "image", "url": "https://cdn.example/fig.png"},
                "headline": "핵심 한 줄",
                "tldr": "요약",
                "key_points": ["a", "b", "c"],
                "efficiency": "2x 빠름",
                "tags": ["quantization"],
            }
        ],
    }


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        patches = [
            mock.patch.object(config, "DIGEST_DIR", root / "digests"),
            mock.patch.object(config, "SITE_DIR", root / "_site"),
            mock.patch.object(config, "ROOT", root),
            mock.patch.object(config, "SITE_URL", "https://example.github.io/repo"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        config.DIGEST_DIR.mkdir()

    def save(self, data: dict) -> None:
        (config.DIGEST_DIR / f"{data['date']}.json").write_text(json.dumps(data), encoding="utf-8")

    def test_builds_home_day_archive_and_feed(self):
        self.save(make_digest("2026-11-24"))
        self.save(make_digest("2026-11-25", title="<script>x</script>"))
        self.assertEqual(site.build(), 2)

        home = (config.SITE_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("2026년 11월 25일 (수)", home)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", home)  # titles from the web are escaped
        self.assertNotIn("javascript:", home)  # and non-http links are dropped
        self.assertIn("HF Daily Papers ▲12 · Hacker News 80pts", home)
        self.assertIn('href="./2026-11-24/"', home)
        self.assertEqual(home.count('<a href="https://cdn.example/fig.png" target="_blank" rel="noopener"><img src='), 1)

        archive = (config.SITE_DIR / "archive/index.html").read_text(encoding="utf-8")
        self.assertIn('<a href="../2026-11-24/" title="2026년 11월 24일 (화)">24</a>', archive)
        self.assertIn('<span class="empty">23</span>', archive)
        for path in ("2026-11-24/index.html", "2026-11-25/index.html", "archive/index.html", "feed.xml", "assets/style.css"):
            self.assertTrue((config.SITE_DIR / path).exists(), path)

    def test_builds_placeholder_without_digests(self):
        self.assertEqual(site.build(), 0)
        self.assertIn("아직 다이제스트가 없습니다", (config.SITE_DIR / "index.html").read_text(encoding="utf-8"))

    def test_featured_items_are_not_repeated(self):
        self.save(make_digest("2026-11-24"))
        seen = digest.seen_keys(digest.load_digests(), exclude_date="2026-11-25")
        self.assertIn("arxiv:2611.00001", seen)
        self.assertEqual(digest.seen_keys(digest.load_digests(), exclude_date="2026-11-24"), set())


class ReadableTests(unittest.TestCase):
    def test_unreadable_items_are_replaced_by_spares(self):
        from agent.sources import Candidate

        ranked = [(Candidate(id=name, title=name, url=f"https://x/{name}"), "LLM") for name in "abcd"]
        texts = {"a": "x" * 500, "b": "", "c": "short", "d": "y" * 500}
        image = {"type": "image", "url": "https://x/i.png"}
        with mock.patch.object(digest, "read_source", lambda candidate: (texts[candidate.id], image)):
            picked = digest.readable(ranked, count=2)
        self.assertEqual([pick.candidate.id for pick in picked], ["a", "d"])
        self.assertEqual(picked[0].media, image)


class TargetDateTests(unittest.TestCase):
    def test_next_days_digest_opens_at_three_in_the_afternoon_kst(self):
        from datetime import date, datetime, timezone

        def at(hour_utc: int) -> date:
            return digest.target_date(datetime(2026, 11, 30, hour_utc, 30, tzinfo=timezone.utc))

        self.assertEqual(at(5), date(2026, 11, 30))  # 14:30 KST -> still today's
        self.assertEqual(at(6), date(2026, 12, 1))  # 15:30 KST -> tomorrow's
        self.assertEqual(at(23), date(2026, 12, 1))  # 08:30 KST on Dec 1 -> Dec 1


class ContentTests(unittest.TestCase):
    def test_page_text_prefers_article_and_skips_scripts(self):
        body = "word " * 150
        html = f"<html><nav>Menu</nav><script>var x=1</script><article><p>{body}</p></article><p>Sidebar</p></html>"
        text, image = content.parse_page(html)
        self.assertTrue(text.startswith("word word"))
        self.assertNotIn("Menu", text)
        self.assertNotIn("var x", text)
        self.assertNotIn("Sidebar", text)
        self.assertEqual(image, "")

    def test_page_image_comes_from_preview_meta_and_is_made_absolute(self):
        html = '<head><meta property="og:image" content="/img/cover.jpg"><meta name="twitter:image" content="x"></head>'
        self.assertEqual(content.parse_page(html, "https://blog.example/post/1")[1], "https://blog.example/img/cover.jpg")

    def test_media_kind_and_https_only(self):
        self.assertEqual(content.media("https://c/x.MP4")["type"], "video")
        self.assertEqual(content.media("https://c/preview?id=3")["type"], "image")
        self.assertIsNone(content.media("http://c/x.png"))
        self.assertIsNone(content.media(""))


if __name__ == "__main__":
    unittest.main()
