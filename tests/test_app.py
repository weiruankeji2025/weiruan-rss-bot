import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>NodeSeek</title>
<item><title>DMIT \xe8\xa1\xa5\xe8\xb4\xa7\xe4\xba\x86</title><link>https://example.com/1</link>
<guid>post-1</guid><description>&lt;p&gt;CN2 GIA \xe6\x9c\x89\xe8\xb4\xa7&lt;/p&gt;</description>
<pubDate>Wed, 23 Dec 2026 10:00:00 +0800</pubDate></item>
<item><title>\xe6\x99\xae\xe9\x80\x9a\xe5\xb8\x96\xe5\xad\x90</title><link>https://example.com/2</link>
<guid>post-2</guid><description>hello</description></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>Epic Free Game</title><link rel="alternate" href="https://example.com/a"/>
<id>urn:1</id><summary>free now</summary><published>2026-12-23T00:00:00Z</published></entry>
</feed>"""

CONFIG = {"feeds": [{"name": "NodeSeek", "url": "https://example.com/rss",
                     "include": ["补货", "DMIT"], "exclude": ["已出"]}]}


class ParseTest(unittest.TestCase):
    def test_rss(self):
        items = app.parse_feed(RSS, "NodeSeek")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "DMIT 补货了")
        self.assertIn("CN2 GIA", items[0]["summary"])
        self.assertNotIn("<p>", items[0]["summary"])

    def test_atom(self):
        items = app.parse_feed(ATOM, "Blog")
        self.assertEqual(items[0]["link"], "https://example.com/a")
        self.assertEqual(items[0]["title"], "Epic Free Game")

    def test_bad_xml_raises(self):
        with self.assertRaises(Exception):
            app.parse_feed(b"not xml", "x")


class MatchTest(unittest.TestCase):
    def item(self, title, summary=""):
        return {"title": title, "summary": summary}

    def test_include_exclude_case_insensitive(self):
        self.assertEqual(app.match_item(self.item("dmit 补货"), ["DMIT"]), "DMIT")
        self.assertIsNone(app.match_item(self.item("无关"), ["DMIT"]))
        self.assertIsNone(app.match_item(self.item("DMIT 已出"), ["DMIT"], ["已出"]))
        self.assertEqual(app.match_item(self.item("任意"), []), "")  # 全收

    def test_regex(self):
        self.assertTrue(app.match_item(self.item("价格 $11.90/月"), [r"\$\d+\.\d+"], regex=True))
        self.assertIsNone(app.match_item(self.item("免费"), [r"\$\d+"], regex=True))


class RunOnceTest(unittest.TestCase):
    def fetcher(self, url):
        return RSS

    def test_baseline_then_new_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seen.json"
            sent = []
            channels = {"fake": sent.append}
            matches, errors, baseline = app.run_once(CONFIG, app.State(path), self.fetcher, channels)
            self.assertTrue(baseline)
            self.assertEqual((matches, sent), ([], []))  # 首次不刷历史
            matches, _, baseline = app.run_once(CONFIG, app.State(path), self.fetcher, channels)
            self.assertEqual(matches, [])  # 无新条目
            new_rss = RSS.replace(b"</channel>", b"""<item><title>DMIT \xe5\x8f\x88\xe8\xa1\xa5\xe8\xb4\xa7</title>
                <link>https://example.com/3</link><guid>post-3</guid></item></channel>""")
            matches, _, _ = app.run_once(CONFIG, app.State(path), lambda u: new_rss, channels)
            self.assertEqual(len(matches), 1)
            self.assertIn("DMIT 又补货", sent[0])
            # 已推送不重复
            matches, _, _ = app.run_once(CONFIG, app.State(path), lambda u: new_rss, channels)
            self.assertEqual(matches, [])

    def test_push_existing_and_dry_run(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seen.json"
            matches, _, baseline = app.run_once(CONFIG, app.State(path), self.fetcher,
                                                {}, dry_run=True, push_existing=True)
            self.assertFalse(baseline)
            self.assertEqual(len(matches), 1)  # 只有命中关键词那条
            self.assertFalse(path.exists())    # dry-run 不写状态

    def test_feed_failure_isolated(self):
        def bad(url):
            raise OSError("down")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seen.json"
            app.run_once(CONFIG, app.State(path), self.fetcher, {})
            matches, errors, _ = app.run_once(CONFIG, app.State(path), bad, {})
            self.assertEqual(matches, [])
            self.assertIn("NodeSeek", errors)

    def test_notify_all_fail_retries_next_round(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seen.json"
            app.run_once(CONFIG, app.State(path), self.fetcher, {})  # baseline
            new_rss = RSS.replace(b"post-1", b"post-9")
            def boom(text):
                raise OSError("tg down")
            matches, errors, _ = app.run_once(CONFIG, app.State(path),
                                              lambda u: new_rss, {"telegram": boom})
            self.assertIn("notify", errors)
            sent = []
            matches2, _, _ = app.run_once(CONFIG, app.State(path),
                                          lambda u: new_rss, {"telegram": sent.append})
            self.assertEqual(len(matches2), 1)  # 失败未标记，下轮重试成功
            self.assertEqual(len(sent), 1)


class ChannelTest(unittest.TestCase):
    def test_channels_from_env(self):
        ch = app.channels_from_env({"TG_BOT_TOKEN": "t", "TG_CHAT_ID": "1",
                                    "NTFY_TOPIC": "topic",
                                    "SMTP_HOST": "smtp.example.com", "MAIL_TO": "a@b.c, d@e.f",
                                    "SMTP_USER": "u@b.c"})
        self.assertEqual(sorted(ch), ["email", "ntfy", "telegram"])
        self.assertEqual(app.channels_from_env({}), {})

    def test_build_email(self):
        msg = app.build_email("正文", "from@x.com", ["a@b.c"])
        self.assertEqual(msg["To"], "a@b.c")
        self.assertIn("正文", msg.get_content())

    def test_load_config_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text('{"feeds":[{"url":"ftp://x"}]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                app.load_config(p)
            p.write_text('{"feeds":[{"name":"a","url":"https://x/rss"}]}', encoding="utf-8")
            self.assertEqual(app.load_config(p)["feeds"][0]["name"], "a")


if __name__ == "__main__":
    unittest.main()
