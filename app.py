#!/usr/bin/env python3
"""威软科技 · RSS 关键词推送 Bot (weiruan-rss-bot)

订阅多个 RSS 2.0 / Atom 源，按关键词（包含/排除/正则）过滤，
新条目推送 Telegram / ntfy / 邮件(SMTP)。零依赖（Python 标准库）。
首次运行默认只建基线不推送历史，避免刷屏（--push-existing 可改）。
"""
import argparse, hashlib, html, json, os, re, smtplib, sys, time
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from email.message import EmailMessage
from pathlib import Path

VERSION = "1.0.0"
UA = {"User-Agent": "weiruan-rss-bot/1.0 (+https://weiruan.org)"}
ATOM = "{http://www.w3.org/2005/Atom}"


def _text(el, *tags):
    for t in tags:
        child = el.find(t)
        if child is not None and child.text:
            return child.text.strip()
    return ""


def _strip_html(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def parse_feed(xml_bytes, feed_name=""):
    """解析 RSS 2.0 / Atom，返回 [{id,title,link,summary,published,feed}]。"""
    root = ET.fromstring(xml_bytes)
    items = []
    channel = root.find("channel")
    entries = channel.findall("item") if channel is not None else root.findall(f"{ATOM}entry")
    for e in entries:
        title = _text(e, "title", f"{ATOM}title")
        link = _text(e, "link")
        if not link:  # Atom link 是属性
            for ln in e.findall(f"{ATOM}link"):
                if ln.get("rel") in (None, "alternate") and ln.get("href"):
                    link = ln.get("href")
                    break
        summary = _strip_html(_text(e, "description", f"{ATOM}summary", f"{ATOM}content"))
        published = _text(e, "pubDate", f"{ATOM}published", f"{ATOM}updated")
        guid = _text(e, "guid", f"{ATOM}id") or link or title
        uid = hashlib.sha256(f"{feed_name}|{guid}".encode()).hexdigest()[:24]
        if title or link:
            items.append({"id": uid, "title": title, "link": link, "summary": summary[:500],
                          "published": published, "feed": feed_name})
    return items


def match_item(item, include=(), exclude=(), regex=False):
    """include 为空=全收；命中任一 include 且不命中 exclude 才推送（大小写不敏感）。"""
    hay = f"{item.get('title','')}\n{item.get('summary','')}"
    def hit(words):
        for w in words:
            if not w:
                continue
            if regex:
                if re.search(w, hay, re.I):
                    return w
            elif w.lower() in hay.lower():
                return w
        return None
    if hit(exclude):
        return None
    if include:
        return hit(include)
    return ""  # 全收模式，命中词为空串


def fetch(url, timeout=20, opener=None):
    req = urllib.request.Request(url, headers=UA)
    with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
        return r.read()


class State:
    def __init__(self, path):
        self.path = Path(path)
        self.seen = set()
        self.initialized = self.path.exists()
        if self.initialized:
            try:
                self.seen = set(json.loads(self.path.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                self.seen, self.initialized = set(), False

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(self.seen), indent=1), encoding="utf-8")
        tmp.replace(self.path)


def format_message(matches):
    """matches: [(item, keyword)]"""
    lines = [f"📰 RSS 关键词提醒（{len(matches)} 条）"]
    for item, kw in matches:
        lines.append(f"\n【{item['feed']}】{item['title']}"
                     + (f"  ·命中「{kw}」" if kw else "")
                     + (f"\n{item['link']}" if item["link"] else ""))
    lines.append("\n— 威软科技 weiruan.org")
    return "\n".join(lines)


# ---------- 推送通道 ----------
def notify_telegram(text, token, chat_id, opener=None):
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text,
                                   "disable_web_page_preview": "true"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, headers=UA)
    with (opener or urllib.request.urlopen)(req, timeout=20) as r:
        return r.status


def notify_ntfy(text, server, topic, opener=None):
    req = urllib.request.Request(f"{server.rstrip('/')}/{topic}", data=text.encode(),
                                 headers={**UA, "Title": "RSS Bot", "Tags": "newspaper"}, method="POST")
    with (opener or urllib.request.urlopen)(req, timeout=20) as r:
        return r.status


def build_email(text, sender, recipients, subject="RSS 关键词提醒"):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(recipients), subject
    msg.set_content(text)
    return msg


def notify_email(text, cfg, smtp_factory=None):
    msg = build_email(text, cfg["from"], cfg["to"])
    factory = smtp_factory or (smtplib.SMTP_SSL if cfg.get("ssl", True) else smtplib.SMTP)
    with factory(cfg["host"], int(cfg.get("port", 465)), timeout=20) as s:
        if cfg.get("starttls"):
            s.starttls()
        if cfg.get("user"):
            s.login(cfg["user"], cfg.get("password", ""))
        s.send_message(msg)
    return True


def channels_from_env(env=None):
    env = env if env is not None else os.environ
    ch = {}
    if env.get("TG_BOT_TOKEN") and env.get("TG_CHAT_ID"):
        ch["telegram"] = lambda text: notify_telegram(text, env["TG_BOT_TOKEN"], env["TG_CHAT_ID"])
    if env.get("NTFY_TOPIC"):
        ch["ntfy"] = lambda text: notify_ntfy(text, env.get("NTFY_SERVER", "https://ntfy.sh"), env["NTFY_TOPIC"])
    if env.get("SMTP_HOST") and env.get("MAIL_TO"):
        cfg = {"host": env["SMTP_HOST"], "port": env.get("SMTP_PORT", "465"),
               "user": env.get("SMTP_USER", ""), "password": env.get("SMTP_PASSWORD", ""),
               "from": env.get("MAIL_FROM") or env.get("SMTP_USER", ""),
               "to": [x.strip() for x in env["MAIL_TO"].split(",") if x.strip()],
               "ssl": env.get("SMTP_SSL", "1") != "0", "starttls": env.get("SMTP_STARTTLS") == "1"}
        ch["email"] = lambda text: notify_email(text, cfg)
    return ch


# ---------- 主流程 ----------
def run_once(config, state, fetcher=None, channels=None, dry_run=False, push_existing=False):
    """返回 (matches, errors, baseline_only)。推送成功/干跑后才标记已见。"""
    fetcher = fetcher or fetch
    matches, errors, all_ids = [], {}, []
    for feed in config.get("feeds", []):
        name, url = feed.get("name") or feed.get("url", ""), feed.get("url", "")
        try:
            items = parse_feed(fetcher(url), name)
        except Exception as e:
            errors[name] = f"{type(e).__name__}: {e}"
            continue
        for item in items:
            all_ids.append(item["id"])
            if item["id"] in state.seen:
                continue
            kw = match_item(item, feed.get("include", config.get("include", [])),
                            feed.get("exclude", config.get("exclude", [])),
                            feed.get("regex", config.get("regex", False)))
            if kw is not None:
                matches.append((item, kw))
    baseline = not state.initialized and not push_existing
    if baseline:
        state.seen.update(all_ids)
        if not dry_run:
            state.save()
        return [], errors, True
    if matches and not dry_run:
        text = format_message(matches)
        sent, failed = [], []
        for ch_name, fn in (channels or {}).items():
            try:
                fn(text); sent.append(ch_name)
            except Exception as e:
                failed.append(f"{ch_name}:{e}")
        if channels and not sent:
            errors["notify"] = "; ".join(failed)  # 全失败：不标记，下轮重试
            return matches, errors, False
        if failed:
            errors["notify_partial"] = "; ".join(failed)
    state.seen.update(all_ids)
    state.initialized = True
    if not dry_run:
        state.save()
    return matches, errors, False


def load_config(path):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg.get("feeds"), list) or not cfg["feeds"]:
        raise ValueError("config.feeds 须为非空数组")
    for f in cfg["feeds"]:
        if not str(f.get("url", "")).startswith(("http://", "https://")):
            raise ValueError(f"feed url 不合法：{f.get('url')!r}")
    return cfg


def main(argv=None):
    ap = argparse.ArgumentParser(description="RSS 关键词推送 Bot（TG/ntfy/邮件）· 威软科技")
    ap.add_argument("--config", default=os.environ.get("CONFIG_FILE", "config.json"))
    ap.add_argument("--state", default=os.environ.get("STATE_FILE", "data/seen.json"))
    ap.add_argument("--once", action="store_true", help="只跑一轮（默认循环）")
    ap.add_argument("--interval", type=int, default=int(os.environ.get("POLL_INTERVAL", "900")))
    ap.add_argument("--dry-run", action="store_true", help="只打印不推送、不写状态")
    ap.add_argument("--push-existing", action="store_true", help="首次运行也推送已有条目")
    args = ap.parse_args(argv)
    config = load_config(args.config)
    channels = {} if args.dry_run else channels_from_env()
    if not args.dry_run and not channels:
        print("[warn] 未配置任何推送通道（TG/ntfy/邮件），将只打印", file=sys.stderr)
    while True:
        state = State(args.state)
        matches, errors, baseline = run_once(config, state, channels=channels,
                                             dry_run=args.dry_run, push_existing=args.push_existing)
        if baseline:
            print("首次运行：已建基线，历史条目不推送。")
        elif matches:
            print(format_message(matches))
        else:
            print("本轮无新命中。")
        for k, v in errors.items():
            print(f"[warn] {k}: {v}", file=sys.stderr)
        if args.once:
            return 0
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
