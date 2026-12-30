# 🔗 LinkFulltext

> Copy any article link → extract the full text → save clean **Markdown** and copy it to your clipboard.
> Includes a **WeChat Official Account archiver**: give it one article link and it pulls every article in that account's collection.

[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6.svg)](#requirements)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](requirements.txt)
[![Version](https://img.shields.io/badge/version-v2.2.0-orange.svg)](https://github.com/mastertian19/link-fulltext/releases)

![Main window](assets/screenshots/main-window.png)

## What it is

A tiny Windows desktop tool (single-file exe, no install, no Python needed):

- **One-click extraction** — paste a link (share text is fine — links are auto-detected), hit extract, get clean Markdown.
- **Many platforms** — WeChat Official Accounts, Zhihu, Xiaohongshu (RED), Douyin, Bilibili, Weibo, Toutiao, 36Kr, Huxiu, plus a dozen news/tech sites and any static web page.
- **WeChat Official Account archiver** — from a single article link, it discovers the account's collections (albums), lists every article in them, and extracts each one to Markdown + CSV/JSON indexes, without logging in.
- **Batch** — paste multiple links, process them one by one.
- **Local & private** — only visits the pages you paste; no login, no telemetry, nothing uploaded.

## Download

Grab the latest release from [**Releases**](https://github.com/mastertian19/link-fulltext/releases):

| File | Notes |
|---|---|
| `link-fulltext-v2.2.0-win64.zip` | Unzip and run `链接全文提取.exe` (~26 MB, portable) |

> The exe is unsigned: if Windows SmartScreen warns, click "More info → Run anyway".

## Quick start

1. Run `链接全文提取.exe`
2. Copy an article link (it is filled in automatically; multiple lines are fine)
3. Click **⚡ 一键提取** (or `Ctrl + Enter`)
   - Markdown is saved under `Documents\链接全文\` with a platform prefix, e.g. `[公众号]title.md`
   - The plain text is also copied to your clipboard

## WeChat Official Account archiver

![Archive window](assets/screenshots/archive-window.png)

Click **📦 公众号归档…**, paste **any article link** of the account, then click **▶ 开始归档**.

It will: identify the account → find all its collections (albums) → fetch the article list page by page (no login, permanent links) → extract every article with rate limiting (3–6 s each), automatic backoff on risk control, resumable after interruption → write:

```
公众号归档/<account>/
├─ _公众号信息.json     account info + all article metadata (machine readable)
├─ _文章目录.csv        one row per article (date / title / author / words / images / link / status)
├─ _文章目录.md         human-readable index with local links
├─ 文章/YYYY-MM-DD_title_hash.md
└─ images/<hash>/img_01.jpg…
```

**Honest limits:** the list comes from the account's collections (albums) — articles not put into a collection are not included. Full history, read counts, likes and comments require a WeChat login state; this tool does **not** bypass login. Archived content belongs to its authors — for personal reading and research only.

## Requirements

- Windows 10 / 11 (64-bit) for the packaged exe
- Python 3.10+ and `pip install -r requirements.txt` to run from source
- Chrome or Edge on the machine for Zhihu / 36Kr / Huxiu (headless CDP rendering)

## Run from source

```bash
pip install -r requirements.txt
python src/link_gui.py                 # desktop GUI
python src/link_fulltext.py --help     # CLI
python src/link_fulltext.py "https://..." -o out
python src/gzh_archive.py "<article link>" -o outdir --images --limit 10
```

Build the exe: `build.bat` (or `python build.py`; requires `pip install pyinstaller`).

## License

[MIT](LICENSE) © 2026 mastertian19

> For personal learning and reading/research use only. Respect each site's terms of service and content copyright — do not use it for bulk scraping or republishing.
