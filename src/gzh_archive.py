#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""gzh_archive.py — 公众号归档

从一个链接出发（该公众号的任意一篇文章，或一个合集链接）：
  1. 识别公众号（名称 / 微信号 / 原始 ID / 简介 / 头像）
  2. 自动找出文章所属的全部合集，逐页拉取合集内的文章清单（免登录，返回永久链接）
  3. 逐篇提取全文 + 元数据（限速，防风控；可中断续传）
  4. 输出：_公众号信息.json / _文章目录.csv / _文章目录.md / 文章/*.md / images/

清单来源的边界（如实说明）：
  - 合集只包含作者归入合集的文章。未归入合集的文章、以及该号的"全部历史"，
    需要微信登录态（微信读书网页版接口 / 微信客户端凭证），本模块不绕过登录。
  - 阅读数 / 点赞 / 在看 / 评论内容 需要微信登录态，匿名抓取时微信返回空值，本模块不提供。

命令行：
    python gzh_archive.py <文章或合集链接> [更多链接...] [-o 输出目录] [--images] [--limit N]
                           [--sleep-min 3] [--sleep-max 6] [--list-only]
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

from link_fulltext import (DESKTOP_UA, ExtractError, decode_html, discover_albums, extract_urls,
                           fetch_wechat_html, http_get, parse_wechat_article, safe_filename)

DEFAULT_OUT = str(Path.home() / "Documents" / "公众号归档")
ALBUM_PAGE_SIZE = 20          # 实测：接口单页上限 20 条
RISK_RETRIES = 4              # 遇到「环境异常」风控时的退避重试次数


def _ts(sec):
    try:
        return datetime.datetime.fromtimestamp(int(sec)).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return ""


def _short_hash(url):
    return hashlib.md5(url.encode()).hexdigest()[:6]


# ---------------------------------------------------------------- 合集清单
def album_page(biz, album_id, begin_msgid=0, begin_itemidx=0):
    url = ("https://mp.weixin.qq.com/mp/appmsgalbum?action=getalbum&__biz=%s&album_id=%s&count=%d"
           "&begin_msgid=%s&begin_itemidx=%s&f=json" % (biz, album_id, ALBUM_PAGE_SIZE, begin_msgid, begin_itemidx))
    r = http_get(url, headers={"Referer": "https://mp.weixin.qq.com/", "X-Requested-With": "XMLHttpRequest"},
                 timeout=25)
    j = r.json()
    base = j.get("base_resp") or {}
    if str(base.get("ret")) != "0":
        raise ExtractError("合集接口返回错误 ret=%s %s" % (base.get("ret"), base.get("errmsg") or ""))
    return j.get("getalbum_resp") or {}


def fetch_album(biz, album_id, log=None, should_stop=None, sleep=None, max_pages=2000, title_hint=""):
    """逐页拉取一个合集的全部文章。返回 (合集信息, 文章清单)。"""
    items, seen = [], set()
    begin_msgid, begin_itemidx = 0, 0
    info = {}
    pages = 0
    while pages < max_pages:
        if should_stop and should_stop():
            break
        g = album_page(biz, album_id, begin_msgid, begin_itemidx)
        pages += 1
        base_info = g.get("base_info") or {}
        # 实测：只有第 1 页带 base_info（文章总数/简介/头像），后续页为空 → 只在有内容时更新
        if base_info or not info:
            info = {
                "album_id": str(album_id),
                "title": base_info.get("title") or title_hint or info.get("title") or "",
                "description": base_info.get("description") or info.get("description") or "",
                "article_count": int(str(base_info.get("article_count") or 0) or 0) or info.get("article_count") or 0,
                "brand_icon": base_info.get("brand_icon") or info.get("brand_icon") or "",
            }
        lst = g.get("article_list") or []
        new = 0
        for it in lst:
            key = (str(it.get("msgid")), str(it.get("itemidx")))
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "title": (it.get("title") or "").strip(),
                "url": (it.get("url") or "").replace("http://", "https://", 1),
                "create_time": int(str(it.get("create_time") or 0) or 0),
                "cover": it.get("cover_img_1_1") or "",
                "msgid": str(it.get("msgid") or ""),
                "itemidx": str(it.get("itemidx") or ""),
                "item_show_type": str(it.get("item_show_type") or "0"),
                "album": info["title"],
                "album_id": str(album_id),
            })
            new += 1
        if log:
            log("   合集「%s」第 %d 页：+%d（累计 %d）" % (info["title"] or album_id, pages, new, len(items)))
        if str(g.get("continue_flag")) != "1" or not lst or new == 0:
            break
        last = lst[-1]
        begin_msgid, begin_itemidx = last.get("msgid"), last.get("itemidx")
        if sleep:
            sleep(1.5, 3.0)
    return info, items


def is_album_link(url):
    return "appmsgalbum" in url and "album_id=" in url


def album_id_of(url):
    m = re.search(r"album_id=(\d+)", url)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- 图片本地化
def localize_images(body, images, dest_dir, referer_url):
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    ok = 0
    if not images:
        return body, 0
    s = requests.Session()
    ref = "https://mp.weixin.qq.com/"
    s.headers.update({"User-Agent": DESKTOP_UA, "Referer": ref})
    for i, src in enumerate(images, 1):
        try:
            r = s.get(src, timeout=30)
            if r.status_code != 200 or not r.content:
                continue
            ctype = r.headers.get("Content-Type", "")
            ext = ".gif" if "gif" in ctype else ".jpg" if "jpeg" in ctype else ".webp" if "webp" in ctype else ".png"
            name = "img_%02d%s" % (i, ext)
            (dest_dir / name).write_bytes(r.content)
            rel = "../images/%s/%s" % (dest_dir.name, name)
            body = body.replace(src, rel).replace(src.replace("&", "&amp;"), rel)
            ok += 1
        except Exception:  # noqa: BLE001
            continue
    return body, ok


# ---------------------------------------------------------------- 归档主流程
class Archive:
    def __init__(self, out_root=None, with_images=False, limit=0, sleep_min=3.0, sleep_max=6.0,
                 log=None, should_stop=None, progress=None, list_only=False):
        self.out_root = Path(out_root or DEFAULT_OUT)
        self.with_images = with_images
        self.limit = int(limit or 0)
        self.sleep_min, self.sleep_max = float(sleep_min), float(sleep_max)
        self.log = log or (lambda msg: None)
        self.should_stop = should_stop or (lambda: False)
        self.progress = progress or (lambda done, total, title: None)
        self.list_only = list_only
        self.stop_reason = ""

    def _sleep(self, lo=None, hi=None):
        lo = self.sleep_min if lo is None else lo
        hi = self.sleep_max if hi is None else hi
        if hi < lo:
            hi = lo
        # 分段睡，便于及时响应「停止」
        end = time.time() + random.uniform(lo, hi)
        while time.time() < end:
            if self.should_stop():
                return
            time.sleep(0.25)

    # ---- 第 1 步：识别公众号
    def identify(self, url):
        html = fetch_wechat_html(url, allow_browser=False)
        art = parse_wechat_article(html, url)
        ex = art["extra"]
        biz = ex.get("biz")
        if not biz:
            raise ExtractError("无法从该链接识别公众号（缺少 __biz）")
        account = {
            "nickname": art["nickname"],
            "alias": ex.get("alias", ""),
            "user_name": ex.get("user_name", ""),
            "signature": ex.get("signature", ""),
            "head_img": ex.get("head_img", ""),
            "biz": biz,
        }
        albums = list(ex.get("albums") or [])
        for extra_album in (discover_albums(html) or []):
            if all(a["album_id"] != extra_album["album_id"] for a in albums):
                albums.append(extra_album)
        return account, albums, art

    # ---- 第 2 步：拉清单
    def build_list(self, biz, albums):
        all_items, seen = [], set()
        album_infos = []
        for alb in albums:
            if self.should_stop():
                break
            try:
                info, items = fetch_album(biz, alb["album_id"], log=self.log, should_stop=self.should_stop,
                                          sleep=self._sleep, title_hint=alb.get("title", ""))
            except ExtractError as e:
                self.log("   ⚠ 合集「%s」清单拉取失败：%s" % (alb.get("title") or alb["album_id"], e))
                continue
            except Exception as e:  # noqa: BLE001
                self.log("   ⚠ 合集「%s」清单拉取异常：%s" % (alb.get("title") or alb["album_id"], e))
                continue
            info["fetched"] = len(items)
            album_infos.append(info)
            new = 0
            for it in items:
                key = it["msgid"] + "_" + it["itemidx"] if it["msgid"] else it["url"]
                if key in seen:
                    continue
                seen.add(key)
                all_items.append(it)
                new += 1
            self.log("   ✓ 合集「%s」：%d 篇（去重后新增 %d）" % (info["title"], len(items), new))
            self._sleep(1.5, 3.0)
        all_items.sort(key=lambda x: -x["create_time"])
        return album_infos, all_items

    # ---- 第 3 步：逐篇提取
    def fetch_one(self, item):
        url = item["url"]
        last_err = None
        for attempt in range(RISK_RETRIES + 1):
            if self.should_stop():
                return None, "已停止"
            try:
                html = fetch_wechat_html(url, allow_browser=False)
                art = parse_wechat_article(html, url)
                return art, ""
            except ExtractError as e:
                last_err = e
                msg = str(e)
                if "风控" in msg or "环境异常" in msg:
                    wait = 60 * (attempt + 1)
                    self.log("   ⚠ 触发微信风控，等待 %d 秒后重试（%d/%d）" % (wait, attempt + 1, RISK_RETRIES))
                    end = time.time() + wait
                    while time.time() < end:
                        if self.should_stop():
                            return None, "已停止"
                        time.sleep(0.5)
                    continue
                return None, msg
            except Exception as e:  # noqa: BLE001
                last_err = e
                self._sleep(2, 4)
        return None, str(last_err)

    def write_article(self, art, item, folder):
        ex = art["extra"]
        h = _short_hash(art["url"])
        date = (art.get("publish") or _ts(item["create_time"]))[:10] or "未知日期"
        fname = "%s_%s_%s.md" % (date, safe_filename(art["title"], 50), h)
        body = art["body"]
        img_ok = 0
        if self.with_images and art.get("images"):
            body, img_ok = localize_images(body, art["images"], folder / "images" / h, art["url"])
        meta = ["- 公众号：%s%s" % (art["nickname"], "（微信号：%s）" % ex["alias"] if ex.get("alias") else "")]
        if art.get("author") and art["author"] != art["nickname"]:
            meta.append("- 作者：%s" % art["author"])
        if art.get("publish"):
            meta.append("- 发布时间：%s" % art["publish"])
        if ex.get("digest"):
            meta.append("- 摘要：%s" % ex["digest"])
        if ex.get("copyright_text"):
            meta.append("- 声明：%s" % ex["copyright_text"])
        if item.get("album"):
            meta.append("- 合集：%s" % item["album"])
        if ex.get("source_url"):
            meta.append("- 阅读原文：%s" % ex["source_url"])
        meta.append("- 原文链接：%s" % art["url"])
        plain = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
        words = len(re.sub(r"\s", "", plain))
        meta.append("- 字数：%d ｜ 图片：%d%s%s" % (
            words, len(art.get("images") or []),
            " ｜ 含视频" if ex.get("has_video") else "",
            " ｜ 含音频" if ex.get("has_audio") else ""))
        if art.get("note"):
            meta.append("- 说明：%s" % art["note"])
        text = "# %s\n\n%s\n\n---\n\n%s\n" % (art["title"], "\n".join(meta), body)
        path = folder / "文章" / fname
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path, words, img_ok

    def run(self, links):
        t0 = time.time()
        links = [u for u in (extract_urls("\n".join(links)) or [])]
        if not links:
            raise ExtractError("没有可用的链接")
        first = next((u for u in links if not is_album_link(u)), None)
        explicit_albums = [album_id_of(u) for u in links if is_album_link(u)]
        if first is None:
            raise ExtractError("请至少提供该公众号的【一篇文章】链接（用于识别公众号）")

        # 1) 识别
        self.log("① 识别公众号…")
        html = fetch_wechat_html(first, allow_browser=False)
        first_art = parse_wechat_article(html, first)
        ex = first_art["extra"]
        biz = ex.get("biz")
        if not biz:
            raise ExtractError("无法从该链接识别公众号（缺少 __biz）")
        account = {
            "nickname": first_art["nickname"], "alias": ex.get("alias", ""), "user_name": ex.get("user_name", ""),
            "signature": ex.get("signature", ""), "head_img": ex.get("head_img", ""), "biz": biz,
        }
        albums = list(ex.get("albums") or [])
        for a in (discover_albums(html) or []):
            if all(x["album_id"] != a["album_id"] for x in albums):
                albums.append(a)
        for aid in explicit_albums:
            if aid and all(x["album_id"] != aid for x in albums):
                albums.append({"album_id": aid, "title": "", "link": ""})
        self.log("   公众号：%s ｜ 微信号：%s ｜ 原始ID：%s" % (account["nickname"], account["alias"] or "-", account["user_name"] or "-"))
        if account["signature"]:
            self.log("   简介：%s" % account["signature"][:80])
        if not albums:
            raise ExtractError("这篇文章不属于任何合集，无法免登录拉取文章清单。\n"
                               "   需要全量历史时，要走需要微信登录态的通道（见使用说明）。")
        self.log("   发现合集：%s" % "、".join("「%s」" % (a.get("title") or a["album_id"]) for a in albums))

        # 2) 清单
        self.log("② 拉取文章清单…")
        album_infos, items = self.build_list(biz, albums)
        if not items:
            raise ExtractError("合集清单为空（接口可能变更或被限制）")
        total_all = len(items)
        if self.limit and self.limit < total_all:
            items = items[: self.limit]
            self.log("   共 %d 篇，按上限只处理前 %d 篇" % (total_all, len(items)))
        else:
            self.log("   共 %d 篇文章（已按发布时间倒序）" % total_all)

        # 3) 输出目录与续传
        root = self.out_root / safe_filename(account["nickname"] or biz, 40)
        (root / "文章").mkdir(parents=True, exist_ok=True)
        existing = {p.stem.rsplit("_", 1)[-1]: p.name for p in (root / "文章").glob("*.md")}
        rows = []
        done = skipped = failed = 0
        words_total = 0

        self.log("③ 逐篇提取全文…" if not self.list_only else "③ 仅导出清单（--list-only）")
        for i, item in enumerate(items, 1):
            h = _short_hash(item["url"])
            title = item["title"] or "未命名"
            if h in existing:
                rows.append(self._row(i, item, None, None, existing[h], "已存在(跳过)"))
                skipped += 1
                self.progress(i, len(items), title)
                continue
            if self.list_only:
                rows.append(self._row(i, item, None, None, "", "仅清单"))
                continue
            if self.should_stop():
                self.stop_reason = "用户停止"
                self.log("   已停止（完成 %d/%d，重新运行可续传）" % (i - 1, len(items)))
                break
            art, err = self.fetch_one(item)
            if art is None:
                status = "失败：" + (err or "未知错误")
                self.log("   ✗ [%d/%d] %s → %s" % (i, len(items), title[:36], status[:60]))
                rows.append(self._row(i, item, None, None, "", status))
                failed += 1
                if "风控" in status:
                    self.stop_reason = "微信风控"
                    self.log("   风控持续，已暂停。建议 10–30 分钟后重新运行（已完成的会自动跳过）。")
                    break
            else:
                path, words, img_ok = self.write_article(art, item, root)
                words_total += words
                done += 1
                extra_s = ""
                if self.with_images and art.get("images"):
                    extra_s = "，图片 %d/%d" % (img_ok, len(art["images"]))
                self.log("   ✓ [%d/%d] %s（%d 字%s）" % (i, len(items), art["title"][:36], words, extra_s))
                rows.append(self._row(i, item, art, words, path.name, "成功"))
            self.progress(i, len(items), title)
            if i < len(items) and not self.list_only:
                self._sleep()

        # 4) 索引与账号信息
        self._write_index(root, account, album_infos, rows)
        summary = {
            "account": account, "albums": album_infos, "total_listed": total_all, "processed": len(rows),
            "ok": done, "skipped": skipped, "failed": failed, "words": words_total,
            "elapsed_sec": round(time.time() - t0, 1), "stopped": self.stop_reason,
            "output": str(root), "with_images": self.with_images, "list_only": self.list_only,
        }
        (root / "_公众号信息.json").write_text(json.dumps({
            "account": account, "albums": album_infos, "articles": rows,
            "archived_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "note": "清单来自公众号合集（免登录）；阅读数/点赞等互动数据需微信登录态，未采集。",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary

    def _row(self, seq, item, art, words, local, status):
        ex = (art or {}).get("extra") or {}
        return {
            "seq": seq,
            "date": (art or {}).get("publish") or _ts(item.get("create_time")),
            "title": (art or {}).get("title") or item.get("title", ""),
            "author": (art or {}).get("author") or "",
            "digest": ex.get("digest", ""),
            "copyright": ex.get("copyright_text", ""),
            "album": item.get("album", ""),
            "words": words if words is not None else "",
            "images": len((art or {}).get("images") or []) if art else "",
            "media": "、".join(x for x, f in (("视频", ex.get("has_video")), ("音频", ex.get("has_audio")),
                                              ("小程序", ex.get("has_mini_program"))) if f),
            "source_url": ex.get("source_url", ""),
            "url": item.get("url", ""),
            "local": local or "",
            "status": status,
        }

    def _write_index(self, root, account, album_infos, rows):
        cols = [("seq", "序号"), ("date", "发布时间"), ("title", "标题"), ("author", "作者"), ("digest", "摘要"),
                ("copyright", "声明"), ("album", "合集"), ("words", "字数"), ("images", "图片数"), ("media", "媒体"),
                ("source_url", "阅读原文"), ("url", "原文链接"), ("local", "本地文件"), ("status", "状态")]
        with open(root / "_文章目录.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([c[1] for c in cols])
            for r in rows:
                w.writerow([r.get(k, "") for k, _ in cols])
        lines = ["# %s · 文章目录" % account["nickname"], "",
                 "- 微信号：%s ｜ 原始ID：%s" % (account["alias"] or "-", account["user_name"] or "-"),
                 "- 合集：%s" % "、".join("%s（%s 篇）" % (a.get("title") or a["album_id"], a.get("fetched", "?")) for a in album_infos),
                 "- 生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "",
                 "| # | 发布时间 | 标题 | 字数 | 本地文件 | 状态 |", "| --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            local = ("[打开](文章/%s)" % r["local"].replace(" ", "%20")) if r.get("local") else ""
            lines.append("| %s | %s | [%s](%s) | %s | %s | %s |" % (
                r["seq"], r["date"], r["title"].replace("|", "｜"), r["url"], r.get("words", ""), local, r["status"]))
        (root / "_文章目录.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 命令行
def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="公众号归档（合集全量）")
    ap.add_argument("links", nargs="+", help="该公众号任意一篇文章链接，和/或合集链接")
    ap.add_argument("-o", "--outdir", default=DEFAULT_OUT)
    ap.add_argument("--images", action="store_true", help="把图片下载到本地")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 篇（0=全部）")
    ap.add_argument("--sleep-min", type=float, default=3.0)
    ap.add_argument("--sleep-max", type=float, default=6.0)
    ap.add_argument("--list-only", action="store_true", help="只拉清单，不抓正文")
    a = ap.parse_args()
    arc = Archive(out_root=a.outdir, with_images=a.images, limit=a.limit, sleep_min=a.sleep_min, sleep_max=a.sleep_max,
                  log=print, list_only=a.list_only)
    try:
        s = arc.run(a.links)
    except ExtractError as e:
        print("失败：", e)
        return 1
    print("\n完成：成功 %(ok)d ｜ 跳过 %(skipped)d ｜ 失败 %(failed)d ｜ 合计清单 %(total_listed)d 篇 ｜ 用时 %(elapsed_sec).0f 秒"
          "\n输出目录：%(output)s" % s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
