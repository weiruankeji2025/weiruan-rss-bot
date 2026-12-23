# 📰 weiruan-rss-bot · RSS 关键词推送 Bot

威软科技出品。订阅任意 RSS 2.0 / Atom 源，按**关键词**过滤新条目，命中就推送 **Telegram / ntfy / 邮件**。适合盯论坛补货帖、抽奖帖、博客更新、价格/公告类信息流。

零依赖（Python 3.10+ 标准库），单文件 `app.py`。

## 功能

- 多源订阅，每源可单独设 `include` / `exclude` 关键词（缺省用全局），大小写不敏感；`include` 为空 = 全收
- 支持正则模式（`"regex": true`）
- 去重：已见条目存 `data/seen.json`，不重复推；**首次运行只建基线、不推历史**，避免刷屏
- 三通道推送：Telegram Bot、ntfy、SMTP 邮件，可同时开；全部推送失败时不标记已见，下一轮自动重试
- 单源拉取/解析失败只警告，不影响其他源
- `--dry-run` 先看命中效果再正式开推

## 快速开始

```bash
cp config.example.json config.json   # 改成你的订阅源和关键词
cp .env.example .env                 # 填推送通道（或直接 export 环境变量）

python3 app.py --once --dry-run --push-existing   # 预览：现有条目里哪些会命中
python3 app.py --once                             # 正式跑一轮（首次只建基线）
python3 app.py                                    # 常驻循环，默认每 15 分钟一轮
```

### Docker

```bash
cp config.example.json config.json && cp .env.example .env
docker compose up -d
docker compose logs -f
```

### cron（不用常驻时）

```bash
*/15 * * * * cd /path/to/weiruan-rss-bot && TG_BOT_TOKEN=... TG_CHAT_ID=... python3 app.py --once >> rss-bot.log 2>&1
```

## 配置

`config.json`：

```json
{
  "include": ["补货"],
  "exclude": ["已出"],
  "feeds": [
    {"name": "示例论坛", "url": "https://example.com/rss.xml",
     "include": ["补货", "DMIT", "抽奖"], "exclude": ["已出"]},
    {"name": "全收博客", "url": "https://example.org/feed/", "include": []}
  ]
}
```

推送通道走环境变量（见 `.env.example`）：`TG_BOT_TOKEN`+`TG_CHAT_ID`、`NTFY_SERVER`+`NTFY_TOPIC`、`SMTP_HOST/PORT/USER/PASSWORD`+`MAIL_FROM/MAIL_TO`（465=SSL；587 设 `SMTP_SSL=0`、`SMTP_STARTTLS=1`）。

| 参数/变量 | 默认 | 说明 |
|---|---|---|
| `--config` / `CONFIG_FILE` | `config.json` | 配置文件 |
| `--state` / `STATE_FILE` | `data/seen.json` | 去重状态 |
| `--interval` / `POLL_INTERVAL` | `900` | 循环间隔秒数（最小 60） |
| `--push-existing` | 关 | 首次运行也推已有条目 |
| `--dry-run` | 关 | 只打印、不推送、不写状态 |

> 凭据只放环境变量/`.env`，不要写进 `config.json` 提交到仓库。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

覆盖 RSS/Atom 解析、关键词包含/排除/正则、首次基线、增量推送不重复、单源失败隔离、推送全失败重试、通道配置与邮件构建。

## 许可

[GPL-3.0](LICENSE) · 威软科技 [weiruan.org](https://weiruan.org)
