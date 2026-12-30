#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""link_fulltext.py — 全平台链接全文提取核心

覆盖：微信公众号、知乎（专栏/回答）、小红书、抖音、哔哩哔哩、微博、今日头条、
搜狐、网易、腾讯新闻、新浪、澎湃、36氪、虎嗅、凤凰网、少数派、什么值得买、
东方财富、掘金、CSDN、豆瓣、简书等，以及任意静态文章网页（通用提取）。

注意：不支持百度系（百家号、贴吧等）——这类内容以 SEO 农场/营销稿为主，
且需通过滑块验证，不属于本工具「专业核心内容」的定位。

用法（命令行）：
    python link_fulltext.py <url> [<url> ...] [-o 输出目录] [--stdout] [--images] [--no-browser]
"""
import argparse
import datetime
import hashlib
import html as html_mod
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify as to_markdown

try:
    import trafilatura
except Exception:  # noqa: BLE001
    trafilatura = None

DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

BASE_HEADERS = {
    "User-Agent": DESKTOP_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
}

PLATFORM_NAMES = {
    "wechat": "微信公众号",
    "zhihu": "知乎",
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "bilibili": "哔哩哔哩",
    "weibo": "微博",
    "toutiao": "今日头条",
    "sohu": "搜狐",
    "163": "网易",
    "qq": "腾讯",
    "sina": "新浪",
    "thepaper": "澎湃新闻",
    "36kr": "36氪",
    "huxiu": "虎嗅",
    "sspai": "少数派",
    "smzdm": "什么值得买",
    "eastmoney": "东方财富",
    "juejin": "掘金",
    "csdn": "CSDN",
    "douban": "豆瓣",
    "jianshu": "简书",
    "ifeng": "凤凰网",
    "web": "网页",
}

# 顺序敏感：mp.weixin.qq.com 要在 qq.com 之前；zhihu 要在通用 web 之前
PLATFORM_RULES = [
    ("wechat", ("mp.weixin.qq.com",)),
    ("zhihu", ("zhihu.com",)),
    ("xiaohongshu", ("xiaohongshu.com", "xhslink.com")),
    ("douyin", ("douyin.com", "iesdouyin.com")),
    ("bilibili", ("bilibili.com", "b23.tv", "bili2233.cn", "bili22.cn")),
    ("weibo", ("weibo.com", "weibo.cn", "t.cn")),
    ("toutiao", ("toutiao.com", "toutiaoimg.com")),
    ("36kr", ("36kr.com",)),
    ("huxiu", ("huxiu.com",)),
    ("sohu", ("sohu.com",)),
    ("163", ("163.com", "126.net")),
    ("qq", ("qq.com",)),
    ("sina", ("sina.com.cn", "sina.cn")),
    ("thepaper", ("thepaper.cn",)),
    ("ifeng", ("ifeng.com",)),
    ("sspai", ("sspai.com",)),
    ("smzdm", ("smzdm.com",)),
    ("eastmoney", ("eastmoney.com",)),
    ("juejin", ("juejin.cn",)),
    ("csdn", ("csdn.net",)),
    ("douban", ("douban.com",)),
    ("jianshu", ("jianshu.com",)),
]

SHORT_HOSTS = ("xhslink.com", "v.douyin.com", "b23.tv", "bili2233.cn", "t.cn",
               "url.cn", "dwz.cn", "w.url.cn", "suo.im")

URL_RE = re.compile(
    r"https?://[^\s\u200b\u3000\"'<>（）()\[\]【】{}，。；、！？]+", re.I)


class ExtractError(Exception):
    """提取失败（附用户可读原因）。"""


class BrowserUnavailable(ExtractError):
    pass


# ---------------------------------------------------------------- URL / 编码 / HTTP
def clean_url(u):
    u = html_mod.unescape(u.strip())
    return u.rstrip(".,;:!?)]}\"'，。；、！？）】》")


def extract_urls(text):
    """从任意文本（分享文案/多行输入）里提取 http(s) 链接，去重保序。"""
    if not text:
        return []
    urls = [clean_url(u) for u in URL_RE.findall(text)]
    urls = [u for u in urls if len(u) > 12]
    return list(dict.fromkeys(urls))


def host_of(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def detect_platform(url):
    host = host_of(url)
    for name, suffixes in PLATFORM_RULES:
        for suf in suffixes:
            if host == suf or host.endswith("." + suf):
                return name
    return "web"


def resolve_short(url):
    """短链（xhslink / v.douyin / b23.tv / t.cn 等）先跟一次重定向拿真实地址。

    抖音短链失效时会 302 到 www.douyin.com 首页——这不是作品地址，不能当作解析成功，
    否则会把首页 SEO 文案当成"正文"。此时原样返回，由平台处理器给出明确报错。
    """
    host = host_of(url)
    for h in SHORT_HOSTS:
        if host == h or host.endswith("." + h):
            ua = MOBILE_UA if "douyin" in host else DESKTOP_UA
            try:
                r = http_get(url, ua=ua, timeout=15)
                target = (r.url or "").strip()
                if target and target != url and not re.match(r"https?://(www\.)?douyin\.com/?$", target.rstrip("/")):
                    return target
            except Exception:  # noqa: BLE001
                pass
            break
    return url


def http_get(url, ua=DESKTOP_UA, timeout=25, headers=None, allow_redirects=True):
    h = dict(BASE_HEADERS)
    h["User-Agent"] = ua
    try:
        p = urllib.parse.urlsplit(url)
        h.setdefault("Referer", f"{p.scheme}://{p.netloc}/")
    except Exception:  # noqa: BLE001
        pass
    if headers:
        h.update(headers)
    return requests.get(url, headers=h, timeout=timeout, allow_redirects=allow_redirects)


def decode_html(resp):
    raw = resp.content
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "ignore")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "ignore")
    enc = None
    m = re.search(rb'charset=["\']?\s*([\w-]+)', raw[:8192], re.I)
    if m:
        enc = m.group(1).decode("ascii", "ignore")
    if not enc:
        ct = resp.headers.get("Content-Type", "")
        m2 = re.search(r"charset=([\w-]+)", ct, re.I)
        if m2:
            enc = m2.group(1)
    if enc and enc.lower() in ("gb2312", "gbk", "gb_2312-80"):
        enc = "gb18030"
    for e in (enc, "utf-8", "gb18030"):
        if not e:
            continue
        try:
            return raw.decode(e)
        except Exception:  # noqa: BLE001
            continue
    return raw.decode("utf-8", "ignore")


UNSUPPORTED_HOSTS = (
    # 百度系：百家号 / 贴吧 / 百家号移动端 —— 内容定位不符（SEO 农场/营销稿）且需滑块验证
    "baijiahao.baidu.com", "mbd.baidu.com", "tieba.baidu.com", "jingyan.baidu.com",
    "baijiahao.baidu.com",
)


def unsupported_reason(url):
    host = host_of(url)
    for h in UNSUPPORTED_HOSTS:
        if host == h or host.endswith("." + h):
            if "tieba" in h:
                return "暂不支持百度贴吧（非专业核心内容，且需登录/验证）"
            return "暂不支持百度百家号（非专业核心内容，且需滑块验证）"
    return ""


BLOCK_MARKERS = (
    "百度安全验证", "环境异常，完成验证后即可继续访问", "Sina Visitor System",
    "您的访问过于频繁", "访问过于频繁", "请输入验证码", "请完成安全验证",
    "正在进行安全检测", "请开启JavaScript", "该内容已被发布者删除",
    "ssl.captcha.qq.com/TCaptcha.js", "__captcha",
)


def looks_blocked(html):
    if not html:
        return True
    head = html[:6000]
    if any(k in head for k in BLOCK_MARKERS):
        return True
    if len(html) < 4000 and re.search(r"captcha|验证", html, re.I):
        return True
    if "<body" in html and len(html) < 2500 and ("验证" in html or "captcha" in html.lower()):
        return True
    return False


# ---------------------------------------------------------------- 浏览器渲染（本机 Chrome/Edge，CDP）
_BROWSER_CACHE = {"path": None}


def find_browser():
    if _BROWSER_CACHE["path"]:
        return _BROWSER_CACHE["path"]
    env = os.environ.get("LINK_FULLTEXT_BROWSER")
    cands = []
    if env:
        cands.append(env)
    if os.name == "nt":
        # Windows 环境变量名不区分大小写；PyInstaller 子进程 / 不同宿主下 os.environ 的键名可能是 ProgramFiles 或 PROGRAMFILES
        def env_get(*names):
            for n in names:
                v = os.environ.get(n)
                if v:
                    return v
            return ""
        pf = env_get("ProgramFiles", "PROGRAMFILES") or r"C:\Program Files"
        pf86 = env_get("ProgramFiles(x86)", "PROGRAMFILES(X86)") or r"C:\Program Files (x86)"
        local = env_get("LOCALAPPDATA", "LocalAppData")
        cands += [
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
        ]
        # 兜底：硬编码的默认安装位置（环境变量缺失时也能找到）
        for fixed in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
            if fixed not in cands:
                cands.append(fixed)
    for name in ("google-chrome", "chrome", "chromium", "msedge", "microsoft-edge"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    for c in cands:
        if c and os.path.isfile(c):
            _BROWSER_CACHE["path"] = c
            return c
    return None


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _cdp_eval(ws, msg_id, expr, timeout=15):
    ws.send(json.dumps({"id": msg_id, "method": "Runtime.evaluate",
                        "params": {"expression": expr, "returnByValue": True}}))
    end = time.time() + timeout
    while time.time() < end:
        try:
            msg = json.loads(ws.recv())
        except Exception:  # noqa: BLE001
            return None
        if msg.get("id") == msg_id:
            res = msg.get("result", {}).get("result", {})
            if res.get("subtype") == "error":
                return None
            return res.get("value")
    return None


def browser_fetch_html(url, timeout=40):
    """用本机 Chrome/Edge 无头模式渲染页面，返回渲染后的 HTML（用于 JS 渲染/反爬站点）。"""
    exe = find_browser()
    if not exe:
        raise BrowserUnavailable("未找到本机 Chrome/Edge 浏览器（该网站需要浏览器渲染）")
    try:
        import websocket  # websocket-client
    except Exception as e:  # noqa: BLE001
        raise BrowserUnavailable("缺少 websocket-client，无法调用浏览器渲染：%s" % e)
    port = _free_port()
    prof = tempfile.mkdtemp(prefix="lft_cdp_")
    args = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled", "--disable-extensions",
            f"--user-agent={DESKTOP_UA}", "--lang=zh-CN", "--window-size=1400,1000",
            "--remote-allow-origins=*", f"--remote-debugging-port={port}",
            f"--user-data-dir={prof}", "about:blank"]
    creationflags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=creationflags)
    ws = None
    try:
        api = f"http://127.0.0.1:{port}"
        for _ in range(80):
            try:
                requests.get(api + "/json/version", timeout=1).json()
                break
            except Exception:  # noqa: BLE001
                if proc.poll() is not None:
                    raise BrowserUnavailable("浏览器启动失败")
                time.sleep(0.25)
        else:
            raise BrowserUnavailable("浏览器启动超时")
        tab_url = f"{api}/json/new?{urllib.parse.quote(url, safe='')}"
        r = requests.put(tab_url, timeout=10)
        if r.status_code != 200:
            r = requests.get(tab_url, timeout=10)
        tab = r.json()
        ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
        mid = 1
        # 等页面 ready 且正文有内容（最多 10s）
        end = time.time() + 10
        ready = False
        while time.time() < end:
            state = _cdp_eval(ws, mid, "document.readyState + '|' + (document.body ? document.body.innerText.length : 0)", timeout=8)
            mid += 1
            if state and "|" in str(state):
                st, ln = str(state).split("|", 1)
                try:
                    ln = int(ln)
                except Exception:  # noqa: BLE001
                    ln = 0
                if st == "complete" and ln > 60:
                    ready = True
                    break
            time.sleep(0.35)
        time.sleep(1.4 if ready else 2.0)
        html = _cdp_eval(ws, mid, "document.documentElement.outerHTML", timeout=15)
        return html or ""
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        for _ in range(3):
            try:
                shutil.rmtree(prof, ignore_errors=True)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.3)


# ---------------------------------------------------------------- 通用 markdown / 元数据
def _norm_title(s):
    return re.sub(r"\s+", "", (s or "")).strip("#* ").lower()


def strip_dup_title(md, title):
    if not md:
        return ""
    lines = md.lstrip("\n").split("\n")
    if lines and lines[0].startswith("#") and title:
        if _norm_title(lines[0].lstrip("# ")) == _norm_title(title) or \
                _norm_title(title) in _norm_title(lines[0]) and len(lines[0]) < len(title) + 20:
            lines = lines[1:]
            while lines and not lines[0].strip():
                lines.pop(0)
    return "\n".join(lines)


# 平台模板尾巴（出现在正文末尾，不是文章内容）：命中则截断
TAIL_BOILERPLATE = [
    r"特别声明[：:]?\s*以上",
    r"^\s*[「“'\"]?Notice[：:]?\s*The content above",
    r"本文作者可以追加内容",
    r"当前文章无评论",
    r"^\s*原标题[：:]",
    r"-\s*END\s*\|",
    r"没看过瘾[？?]",
    r"扫码下载[\s\S]{0,10}(客户端|APP)",
    r"打开(百度|网易|新浪|凤凰|腾讯|头条)[\s\S]{0,6}APP",
    r"^(责任编辑|执行编辑|微信编辑|图文编辑|校对)[：:]",
    r"^\s*返回(搜狐|网易|新浪|腾讯)首页",
    r"(本文|此文)来源[：:]",
    r"^\s*声明[：:]\s*(本文|文章|以上)",
    r"^\s*(投稿|合作|转载)[：:]",
    r"点击(查看|阅读)更多",
]
_TAIL_RE = re.compile("|".join(TAIL_BOILERPLATE), re.I | re.M)


def strip_tail_boilerplate(md):
    """从正文 60% 之后找第一处模板尾巴并截断，避免误伤正文里的同词。

    尾巴很短（<40 字）时也允许截——这类"模板尾巴"本来就可能只有一行；
    但为防止误伤，要求命中位置之后不再有超过 60 字的"正文样"段落
    （正文样 = 中文为主、无"声明/Notice/END"字样的段落）。
    """
    if not md:
        return ""
    m = _TAIL_RE.search(md, int(len(md) * 0.6))
    if not m:
        return md
    tail = md[m.start():]
    # 尾巴里若还有疑似正文的长段落，就不截
    suspicious = False
    for para in re.split(r"\n\s*\n", tail):
        para = para.strip()
        if len(para) > 80 and not re.search(r"声明|Notice|END|编辑|来源|转载|评论|原标题|扫码|APP|客户端", para):
            suspicious = True
            break
    if suspicious:
        return md
    out = md[:m.start()].rstrip()
    # 清理截断处残留的未闭合标记：单个引号/星号/破折号
    out = re.sub(r"(?:\*\*|“|「|『|—|-|\*)+$", "", out).rstrip()
    return out


def clean_md(md, title=""):
    if not md:
        return ""
    md = md.replace("\xa0", " ").replace("\u200b", "")
    md = re.sub(r"!\[\]\([^)]*(?:empty\.png|spacer\.gif|blank\.gif)[^)]*\)", "", md)
    md = re.sub(r"!\[[^\]]*\]\([^)]*(?:avatar|/logo|/icon|q100)[^)]*\)", "", md, flags=re.I)
    md = strip_dup_title(md, title)
    md = strip_tail_boilerplate(md)
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def images_from_md(md):
    out = []
    for m in re.finditer(r"!\[[^\]]*\]\((https?://[^)\s]+)[^)]*\)", md or ""):
        u = html_mod.unescape(m.group(1)).strip()
        if u and u not in out:
            out.append(u)
    return out


def md_from_html(html, url=None):
    """trafilatura 通用提取 + 元数据。返回 (markdown, meta对象或None)。"""
    if not trafilatura:
        raise ExtractError("缺少 trafilatura 依赖")
    meta = None
    try:
        meta = trafilatura.extract_metadata(html, default_url=url)
    except Exception:  # noqa: BLE001
        meta = None
    md = None
    try:
        md = trafilatura.extract(html, url=url, output_format="markdown", include_images=True,
                                 include_tables=True, include_links=False, favor_recall=True)
    except Exception:  # noqa: BLE001
        md = None
    return md or "", meta


def clean_person(author, nickname=""):
    a = re.sub(r"\s+", " ", (author or "")).strip()
    if not a:
        return ""
    for sep in ("｜", "|", "：", ":"):
        if sep in a:
            a = a.split(sep)[0].strip()
    # 去掉连续重复词（如「服饰前沿 服饰前沿」）
    toks = a.split()
    dedup = []
    for tk in toks:
        if not dedup or dedup[-1] != tk:
            dedup.append(tk)
    a = " ".join(dedup)
    if nickname and a.startswith(nickname) and len(a) > len(nickname) + 2:
        a = nickname
    if " " in a and len(a) > 18:
        a = a.split(" ")[0]
    return a[:40]


def clean_sitename(site):
    s = (site or "").strip()
    if not s or len(s) > 24 or "Copyright" in s or "©" in s or "版权" in s or "All Rights" in s:
        return ""
    return s


def make_art(platform, url, title, body, *, nickname="", author="", publish="",
             images=None, extra=None, note=""):
    return {
        "url": url,
        "platform": platform,
        "platform_name": PLATFORM_NAMES.get(platform, "网页"),
        "title": re.sub(r"\s+", " ", (title or "未命名文章")).strip(),
        "nickname": (nickname or "").strip(),
        "author": (author or "").strip(),
        "publish": (publish or "").strip(),
        "body": (body or "").strip(),
        "images": list(images or []),
        "extra": extra or {},
        "note": note,
    }


def _meta_get(meta, key):
    try:
        return getattr(meta, key, None) or ""
    except Exception:  # noqa: BLE001
        return ""


def _extract_generic(url, allow_browser=True, platform_override=None, ua=DESKTOP_UA, note=""):
    platform = platform_override or detect_platform(url)
    html = None
    blocked = False
    try:
        r = http_get(url, ua=ua)
        html = decode_html(r)
        if r.status_code >= 400:
            html = None
        elif looks_blocked(html):
            blocked = True
            html = None
    except Exception:  # noqa: BLE001
        html = None
    tried_browser = False
    if html is None and allow_browser:
        tried_browser = True
        try:
            html = browser_fetch_html(url)
            if looks_blocked(html):
                html = None
        except BrowserUnavailable:
            html = None
    if html is None:
        if blocked:
            name = PLATFORM_NAMES.get(platform, "")
            raise ExtractError(f"{(name + '要求人机验证') if name else '该页面被网站反爬/安全验证拦截'}（本机 IP 触发了滑块验证）。"
                               f"可稍后重试、换网络，或在浏览器打开后手动复制正文")
        raise ExtractError("网页加载失败（可能被反爬拦截或链接已失效）")
    md, meta = md_from_html(html, url)
    title = _meta_get(meta, "title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        if m:
            title = html_mod.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    md = clean_md(md, title)
    # 导航/壳页面特征：全是短行、大量站点栏目词，没有正文段落 → 直接判失败
    if md and not re.search(r"[一-鿿]{25,}|[A-Za-z]{30,}", md) and             re.search(r"首页|登录|下载客户端|立即登录|注册", md):
        raise ExtractError("该链接只返回了站点导航页，未找到文章正文（可能是专栏链接格式问题，或页面需要 JS 渲染后未加载完）")
    if len(md) < 50:
        if allow_browser and not tried_browser:
            try:
                html2 = browser_fetch_html(url)
                md2, meta2 = md_from_html(html2, url)
                if len(clean_md(md2, title)) > len(md):
                    html, md, meta = html2, clean_md(md2, title), meta2 or meta
                    title = _meta_get(meta, "title") or title
            except BrowserUnavailable:
                pass
        if len(md) < 50:
            raise ExtractError("未能从该页面提取到正文（可能需要登录，或是视频/图片页面）")
    author = clean_person(_meta_get(meta, "author"), _meta_get(meta, "sitename"))
    site = clean_sitename(_meta_get(meta, "sitename")) or PLATFORM_NAMES.get(platform, "网页")
    return make_art(platform, url, title, md,
                    nickname=site, author=author, publish=_meta_get(meta, "date"),
                    images=images_from_md(md), note=note)


# ---------------------------------------------------------------- 微信公众号
def _js_var(text, name):
    m = re.search(r"var\s+%s\s*=\s*(?:htmlDecode\()?(['\"])(.*?)\1" % name, text)
    return html_mod.unescape(m.group(2)) if m else None


WECHAT_COPYRIGHT = {"1": "原创", "2": "转载"}


def _wx_var(html, name):
    """读取文章页里的 var name = '...' / "..."（只认 var 声明；解码 \\xNN 转义）。"""
    m = re.search(r"var\s+%s\s*=\s*(?:htmlDecode\()?(['\"])(.*?)\1" % re.escape(name), html)
    if not m:
        return ""
    v = re.sub(r"\\x([0-9a-fA-F]{2})", lambda x: chr(int(x.group(1), 16)), m.group(2))
    return html_mod.unescape(v).strip()


def _wx_cgi_field(html, name):
    """读取 window.cgiDataNew 里的顶层字段：name: 'value' 或 name: '123' * 1。"""
    i = html.find("window.cgiDataNew")
    if i < 0:
        return ""
    seg = html[i:i + 400000]
    m = re.search(r"\n\s*%s:\s*'((?:[^'\\]|\\.)*)'" % re.escape(name), seg)
    if not m:
        return ""
    v = m.group(1)
    v = re.sub(r"\\x([0-9a-fA-F]{2})", lambda x: chr(int(x.group(1), 16)), v)
    return html_mod.unescape(v.replace("\\'", "'")).strip()


def discover_albums(html):
    """从文章页 HTML 里找出该文所属的全部合集（去重，保持顺序）。"""
    out = []
    seen = set()

    def add(album_id, title, link=""):
        album_id = str(album_id or "")
        if not album_id.isdigit() or album_id in seen:
            return
        seen.add(album_id)
        out.append({"album_id": album_id, "title": html_mod.unescape(title or "").strip(), "link": link})

    for m in re.finditer(r"album_id:\s*'(\d+)'\s*,\s*title:\s*'((?:[^'\\]|\\.)*)'", html):
        add(m.group(1), m.group(2))
    for m in re.finditer(r"title:\s*'((?:[^'\\]|\\.)*)'\s*,\s*subject_name:\s*'(?:[^'\\]|\\.)*'\s*,\s*item_show_type:[^,]*,\s*url:\s*'"
                         r"(https?://mp\.weixin\.qq\.com/mp/appmsgalbum[^']+)'", html):
        u = m.group(2).replace("\\x26amp;", "&").replace("\\x26", "&")
        mm = re.search(r"album_id=(\d+)", u)
        if mm:
            add(mm.group(1), m.group(1), u.split("#")[0])
    for m in re.finditer(r"tag_name:\s*'((?:[^'\\]|\\.)*)'\s*,\s*tag_link:\s*'"
                         r"(https?://mp\.weixin\.qq\.com/mp/appmsgalbum[^']+)'", html):
        u = m.group(2).replace("\\x26amp;", "&").replace("\\x26", "&")
        mm = re.search(r"album_id=(\d+)", u)
        if mm:
            add(mm.group(1), m.group(1), u.split("#")[0])
    return out


def parse_wechat_article(html, url):
    """把一篇公众号文章页 HTML 解析成结构化数据（正文 + 尽可能全的元数据）。"""
    if "js_content" not in html:
        if "环境异常" in html or "wappoc_appmsgcaptcha" in html:
            raise ExtractError("被微信风控拦截（环境异常验证页）。换网络/稍后重试；或直接用浏览器打开复制。")
        for kw in ("该内容已被发布者删除", "该公众号已迁移", "内容已被删除", "链接已过期", "参数错误"):
            if kw in html:
                raise ExtractError(f"文章不可用：{kw}")
        raise ExtractError("未找到正文容器 #js_content（可能是特殊类型页面）")
    soup = BeautifulSoup(html, "html.parser")
    title = _wx_var(html, "msg_title")
    nickname = _wx_var(html, "nickname") or _wx_cgi_field(html, "nick_name")
    author = _wx_var(html, "author")
    ts = _wx_var(html, "create_time") or _wx_var(html, "ct") or _wx_cgi_field(html, "ori_send_time")
    publish = ""
    if ts.isdigit() and len(ts) >= 9:
        publish = datetime.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")
    if not title:
        el = soup.select_one("#activity-name")
        title = el.get_text(strip=True) if el else "未命名文章"
    if not nickname:
        el = soup.select_one("#js_name")
        nickname = el.get_text(strip=True) if el else ""
    content = soup.select_one("#js_content")
    if content is None:
        raise ExtractError("未找到正文容器 #js_content")
    for t in content.select("script, style, noscript"):
        t.decompose()
    for t in content.select("[style]"):
        if "display:none" in t["style"].replace(" ", "").lower():
            t.decompose()
    imgs = []
    for img in content.find_all("img"):
        src = img.get("data-src") or img.get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src:
            imgs.append(src)
        img["src"] = src
        for k in list(img.attrs):
            if k not in ("src", "alt"):
                del img[k]
    body = to_markdown(str(content), heading_style="ATX", strip=["span"])
    body = body.replace("\xa0", " ")
    body = re.sub(r"\*\*\s*\*\*", " ", body)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    body = re.sub(r"\n*(?:\*\*)?(?:点收藏|点点赞|点在看|分享|收藏|赞|在看)(?:\*\*)?\s*$", "", body).strip()

    # ---- 元数据（"所有信息"里除互动数之外，匿名访问能拿到的全部字段）----
    biz = ""
    for m in re.finditer(r"\bbiz\s*=\s*[\"']([A-Za-z0-9+/=]{6,})[\"']", html):
        biz = m.group(1)
        break
    if not biz:
        m = re.search(r"__biz=([A-Za-z0-9+/=]{6,})", html)
        biz = m.group(1) if m else ""
    mid = _wx_var(html, "mid")
    idx = _wx_var(html, "idx")
    sn = _wx_var(html, "sn")
    copyright_stat = _wx_var(html, "copyright_stat") or _wx_cgi_field(html, "copyright_stat")
    plain_text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
    word_count = len(re.sub(r"\s", "", plain_text))
    extra = {
        "biz": biz, "mid": mid, "idx": idx, "sn": sn,
        "digest": re.sub(r"\s+", " ", _wx_var(html, "msg_desc") or _wx_cgi_field(html, "desc")).strip(),
        "cover": _wx_var(html, "msg_cdn_url") or _wx_var(html, "cdn_url_1_1"),
        "copyright_stat": copyright_stat,
        "copyright_text": WECHAT_COPYRIGHT.get(copyright_stat, ""),
        "source_url": _wx_var(html, "msg_source_url"),          # 「阅读原文」
        "alias": _wx_cgi_field(html, "alias"),                  # 公众号微信号
        "user_name": _wx_var(html, "user_name"),                # 公众号原始 ID（gh_…）
        "signature": _wx_cgi_field(html, "signature"),          # 公众号简介
        "head_img": _wx_var(html, "round_head_img") or _wx_var(html, "hd_head_img"),
        "is_pay_subscribe": _wx_var(html, "is_pay_subscribe") == "1",
        "comment_id": _wx_var(html, "comment_id"),
        "albums": discover_albums(html),
        "word_count": word_count,
        "link_count": len(re.findall(r"\[[^\]]+\]\(https?://", body)),
        "has_video": bool(content.select("mpvideo, iframe.video_iframe, mp-common-videosnap, .js_video_channel_card")),
        "has_audio": bool(content.select("mpvoice, qqmusic, mp-audio, .js_audio_frame")),
        "has_mini_program": bool(content.select("mp-miniprogram")),
    }
    return make_art("wechat", url, title, body, nickname=nickname, author=author,
                    publish=publish, images=imgs, extra=extra,
                    note="付费文章：仅含试读部分" if extra["is_pay_subscribe"] else "")


def fetch_wechat_html(url, allow_browser=True):
    """取公众号文章页 HTML；被风控/已删除时抛 ExtractError。"""
    try:
        r = http_get(url, ua=DESKTOP_UA)
        html = decode_html(r)
    except Exception as e:  # noqa: BLE001
        raise ExtractError(f"公众号请求失败: {e}")
    if "js_content" not in html and allow_browser:
        try:
            html = browser_fetch_html(url) or html
        except BrowserUnavailable:
            pass
    return html


def extract_wechat(url, allow_browser=True):
    html = fetch_wechat_html(url, allow_browser)
    return parse_wechat_article(html, url)


# ---------------------------------------------------------------- 知乎 / 36氪 / 虎嗅（浏览器渲染 + trafilatura）
def _extract_rendered(url, platform, allow_browser=True):
    if not allow_browser:
        raise ExtractError(f"{PLATFORM_NAMES.get(platform, platform)} 需要浏览器渲染（已禁用浏览器兜底）")
    try:
        html = browser_fetch_html(url)
    except BrowserUnavailable as e:
        raise ExtractError(str(e))
    if "百度安全验证" in (html or "")[:5000]:
        raise ExtractError("被百度安全验证拦截，暂时无法自动抓取")
    md, meta = md_from_html(html, url)
    title = _meta_get(meta, "title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        title = html_mod.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else "未命名文章"
    title = re.sub(r"\s*[-_]\s*(知乎|36氪|虎嗅网?)$", "", title).strip()
    md = clean_md(md, title)
    if len(md) < 50:
        raise ExtractError("浏览器渲染后仍未提取到正文（可能需要登录）")
    author = clean_person(_meta_get(meta, "author"), _meta_get(meta, "sitename"))
    return make_art(platform, url, title, md, nickname=PLATFORM_NAMES.get(platform, ""),
                    author=author, publish=_meta_get(meta, "date"), images=images_from_md(md))


def _zhihu_initial(html):
    m = re.search(r'id="js-initialData"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:  # noqa: BLE001
        return None


def _zhihu_answer_from_data(data, answer_id):
    ents = ((data or {}).get("initialState") or {}).get("entities") or {}
    ans = (ents.get("answers") or {}).get(str(answer_id))
    if not ans:
        return None
    qid = ans.get("question")
    if isinstance(qid, dict):
        qid = qid.get("id")
    q = (ents.get("questions") or {}).get(str(qid)) if qid else {}
    author = (ans.get("author") or {}).get("name") or ""
    content = ans.get("content") or ""
    body = to_markdown(content, heading_style="ATX", strip=["span"]) if content else ""
    body = clean_md(body, "")
    title = (q or {}).get("title") or "知乎回答"
    publish = ""
    ts = ans.get("createdTime") or ans.get("updatedTime")
    if isinstance(ts, (int, float)) and ts > 0:
        publish = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    stats = []
    if ans.get("voteupCount"):
        stats.append(f"赞同 {ans['voteupCount']}")
    if ans.get("commentCount"):
        stats.append(f"评论 {ans['commentCount']}")
    if ans.get("favlistsCount"):
        stats.append(f"收藏 {ans['favlistsCount']}")
    if stats:
        body = body + "\n\n> " + "　".join(stats)
    qd = clean_md(to_markdown((q or {}).get("detail") or "", heading_style="ATX", strip=["span"]), "")
    if qd:
        body = f"> **问题**：{qd}\n\n---\n\n{body}"
    note = "该回答已被折叠/屏蔽，内容可能不完整" if ans.get("isCollapsed") else ""
    return make_art("zhihu", "", title, body, nickname="知乎", author=author,
                    publish=publish, images=images_from_md(body), note=note)


def _zhihu_answer_from_dom(html, answer_id=None):
    soup = BeautifulSoup(html, "html.parser")
    items = soup.select(".AnswerItem")
    target = None
    if answer_id:
        for it in items:
            try:
                zop = json.loads(it.get("data-zop") or "{}")
            except Exception:  # noqa: BLE001
                zop = {}
            if str(zop.get("itemId")) == str(answer_id) or str(it.get("name")) == str(answer_id):
                target = it
                break
    if target is None and items:
        target = items[0]
    if target is None:
        return None
    rich = target.select_one(".RichContent-inner") or target.select_one(".RichText")
    if rich is None:
        return None
    author_el = target.select_one(".AuthorInfo-name") or target.select_one("[itemprop=name]")
    author = author_el.get_text(strip=True) if author_el else ""
    title_el = soup.select_one(".QuestionHeader-title") or soup.title
    title = title_el.get_text(strip=True) if title_el else "知乎回答"
    title = re.sub(r"\s*[-_]\s*知乎\s*$", "", title).strip()
    body = clean_md(to_markdown(str(rich), heading_style="ATX", strip=["span"]), "")
    qd = soup.select_one(".QuestionHeader-detail")
    if qd:
        qmd = clean_md(to_markdown(str(qd), heading_style="ATX", strip=["span"]), "")
        if qmd:
            body = f"> **问题**：{qmd}\n\n---\n\n{body}"
    if not body:
        return None
    return make_art("zhihu", "", title, body, nickname="知乎", author=author, images=images_from_md(body))


def extract_zhihu(url, allow_browser=True):
    # 先试静态（个别网络/页面可能放行），拿到有效正文就不开浏览器
    try:
        r = http_get(url)
        html = decode_html(r)
        if r.status_code == 200 and not looks_blocked(html) and "您当前请求存在异常" not in html:
            md, meta = md_from_html(html, url)
            if len(clean_md(md, _meta_get(meta, "title"))) > 200:
                title = _meta_get(meta, "title") or "未命名文章"
                return make_art("zhihu", url, title, clean_md(md, title),
                                nickname="知乎", author=clean_person(_meta_get(meta, "author")),
                                publish=_meta_get(meta, "date"), images=images_from_md(md))
    except Exception:  # noqa: BLE001
        pass
    if not allow_browser:
        raise ExtractError("知乎需要浏览器渲染（已禁用浏览器兜底）")
    try:
        html = browser_fetch_html(url)
    except BrowserUnavailable as e:
        raise ExtractError(str(e))
    if not html or "百度安全验证" in html[:5000]:
        raise ExtractError("被安全验证拦截，暂时无法自动抓取")
    if "没有知识存在的荒原" in html:
        raise ExtractError("该知乎页面不存在或已被删除")
    # 回答页：/question/{qid}/answer/{aid}
    m = re.search(r"/question/(\d+)/answer/(\d+)", url)
    if m:
        art = _zhihu_answer_from_data(_zhihu_initial(html), m.group(2)) or _zhihu_answer_from_dom(html, m.group(2))
        if art:
            art["url"] = url
            return art
    # 专栏文章：/p/{id}
    m = re.search(r"/p/(\d+)", url)
    if m:
        md, meta = md_from_html(html, url)
        title = _meta_get(meta, "title") or ""
        md = clean_md(md, title)
        if len(md) >= 80:
            title = re.sub(r"\s*[-_]\s*知乎$", "", title).strip() or "知乎专栏"
            return make_art("zhihu", url, title, md, nickname="知乎",
                            author=clean_person(_meta_get(meta, "author")),
                            publish=_meta_get(meta, "date"), images=images_from_md(md))
    # 问题页（无 answer id）：取第一个回答 + 问题简介
    m = re.search(r"/question/(\d+)(?:/|$|\?)", url)
    if m:
        data = _zhihu_initial(html)
        ents = ((data or {}).get("initialState") or {}).get("entities") or {}
        answers = ents.get("answers") or {}
        first = None
        for aid in answers:
            first = _zhihu_answer_from_data(data, aid)
            if first:
                break
        if first is None:
            first = _zhihu_answer_from_dom(html, None)
        if first:
            first["url"] = url
            first["note"] = "问题页：已提取第一个回答（指定回答请用 /answer/{id} 链接）"
            return first
    md, meta = md_from_html(html, url)
    md = clean_md(md, _meta_get(meta, "title"))
    if len(md) >= 80:
        title = re.sub(r"\s*[-_]\s*知乎$", "", _meta_get(meta, "title")).strip() or "知乎"
        return make_art("zhihu", url, title, md, nickname="知乎",
                        author=clean_person(_meta_get(meta, "author")),
                        publish=_meta_get(meta, "date"), images=images_from_md(md))
    raise ExtractError("知乎页面未提取到正文（可能需要登录，或内容已删除）")


def extract_36kr(url, allow_browser=True):
    return _extract_rendered(url, "36kr", allow_browser)


def extract_huxiu(url, allow_browser=True):
    return _extract_rendered(url, "huxiu", allow_browser)


# ---------------------------------------------------------------- 小红书
def _xhs_state(html):
    i = html.find("window.__INITIAL_STATE__=")
    if i < 0:
        return None
    seg = html[i + len("window.__INITIAL_STATE__="):]
    j = seg.find("</script>")
    if j > 0:
        seg = seg[:j]
    seg = re.sub(r"(?<=[:,\[])undefined(?=[,}\]])", "null", seg)
    seg = re.sub(r"new Set\(\[.*?\]\)", "[]", seg, flags=re.S)
    seg = re.sub(r"new Map\(\[.*?\]\)", "{}", seg, flags=re.S)
    seg = re.sub(r"new Date\([^)]*\)", "null", seg)
    try:
        return json.loads(seg)
    except Exception:  # noqa: BLE001
        # 末尾偶尔有尾随分号/空白
        try:
            return json.loads(seg.rstrip("; \n\r\t"))
        except Exception:  # noqa: BLE001
            return None


def parse_xhs_html(html, url):
    state = _xhs_state(html)
    if not state:
        return None
    nd = (state.get("note") or {}).get("noteDetailMap") or {}
    notes = [v.get("note") for v in nd.values() if isinstance(v, dict) and v.get("note")]
    if not notes:
        return None
    note = notes[0]
    desc = note.get("desc") or ""
    desc = re.sub(r"#([^#\[\]]+)\[话题\]#", r"#\1", desc)
    desc = re.sub(r"\[话题\]#", "", desc)
    title = (note.get("title") or "").strip()
    if not title:
        first = next((x.strip() for x in desc.splitlines() if x.strip()), "")
        title = first[:50] or "小红书笔记"
    user = note.get("user") or {}
    nickname = user.get("nickname") or user.get("nickName") or ""
    ts = note.get("time") or note.get("lastUpdateTime")
    publish = ""
    if isinstance(ts, (int, float)) and ts > 0:
        publish = datetime.datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d %H:%M")
    images = []
    for it in note.get("imageList") or []:
        u = it.get("urlDefault") or it.get("urlPre") or it.get("url")
        if not u and it.get("infoList"):
            u = it["infoList"][0].get("url")
        if u:
            u = u.replace("&amp;", "&")
            if u not in images:
                images.append(u)
    is_video = bool(note.get("video")) or note.get("type") == "video"
    if not images and is_video:
        cov = (note.get("video") or {}).get("cover") or ""
        if isinstance(cov, dict):
            cov = cov.get("urlDefault") or cov.get("url") or ""
        if cov:
            images.append(cov)
    parts = []
    if desc.strip():
        parts.append(desc.strip())
    if images:
        parts.append("\n".join(f"![]({u})" for u in images))
    body = "\n\n".join(parts).strip()
    if not body:
        return None
    note_txt = ""
    if is_video:
        note_txt = "视频笔记：已提取文案与封面图，不含视频语音内容"
    return make_art("xiaohongshu", url, title, body, nickname=nickname, author=nickname,
                    publish=publish, images=images, note=note_txt,
                    extra={"note_type": note.get("type", "video" if is_video else "normal")})


def extract_xiaohongshu(url, allow_browser=True):
    html = ""
    final_url = url
    try:
        r = http_get(url, ua=DESKTOP_UA)
        final_url = r.url
        html = decode_html(r)
    except Exception:  # noqa: BLE001
        pass
    art = parse_xhs_html(html, final_url) if html else None
    if art:
        return art
    if allow_browser:
        try:
            html2 = browser_fetch_html(final_url)
            art = parse_xhs_html(html2, final_url)
            if art:
                return art
        except BrowserUnavailable:
            pass
    if "登录" in html and "验证" in html:
        raise ExtractError("小红书页面要求登录/验证，无法自动抓取")
    raise ExtractError("小红书笔记内容未找到（可能需要登录、链接失效或为特殊类型笔记）")


# ---------------------------------------------------------------- 抖音
def _meta_tag(html, *names):
    soup = BeautifulSoup(html, "html.parser")
    for name in names:
        for attr in ("property", "name", "itemprop"):
            el = soup.find("meta", attrs={attr: name})
            if el and el.get("content"):
                return el["content"].strip()
    return ""


def _json_balanced_obj(seg):
    """从 seg 开头截取一个完整 JSON 对象（处理字符串内的花括号）。"""
    depth = 0
    in_str = False
    esc = False
    for idx, ch in enumerate(seg):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return seg[:idx + 1]
    return None


def _script_json(html, marker):
    """读取 <script>window.XXX = {...}</script> 形式的 JSON。"""
    i = html.find(marker)
    if i < 0:
        return None
    seg = html[i + len(marker):].lstrip()
    if not seg.startswith("{"):
        return None
    s = _json_balanced_obj(seg)
    if not s:
        return None
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        return None


def parse_douyin_html(html, url):
    item = None
    # 1) 分享页 iesdouyin：window._ROUTER_DATA
    d = _script_json(html, "window._ROUTER_DATA")
    if d:
        loader = (d.get("loaderData") or {})
        for k, v in loader.items():
            if isinstance(v, dict) and isinstance(v.get("page"), dict):
                vir = (v["page"].get("videoInfoRes") or {})
                items = vir.get("item_list") or []
                if items:
                    item = items[0]
                    break
    # 2) 精选页 jingxuan：window._SSR_DATA
    if item is None:
        d2 = _script_json(html, "window._SSR_DATA")
        if d2:
            try:
                item = d2["data"]["storeState"]["detail"]["videoData"]["result"]
            except Exception:  # noqa: BLE001
                item = None

    author = publish = caption = cover = ""
    stats = {}
    if item:
        caption = item.get("desc") or item.get("title") or item.get("abstract") or ""
        au = item.get("author") or item.get("media_user") or {}
        author = au.get("nickname") or au.get("screen_name") or ""
        ts = item.get("create_time") or item.get("publish_time")
        if isinstance(ts, (int, float)) and ts > 0:
            publish = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        st = item.get("statistics") or {}
        if st:
            stats = {"点赞": st.get("digg_count"), "评论": st.get("comment_count"),
                     "分享": st.get("share_count"), "收藏": st.get("collect_count")}
        for k in ("play_count", "digg_count"):
            if item.get(k) is not None and k not in stats:
                stats["播放" if k == "play_count" else "点赞"] = item[k]
        cov = item.get("video") or {}
        if isinstance(cov, dict):
            cover = (cov.get("cover") or {}).get("url_list", [""])[0] if isinstance(cov.get("cover"), dict) else ""
        cover = cover or item.get("cover_image_url") or ""
    # 3) 兜底：meta 标签
    if not caption:
        caption = _meta_tag(html, "og:title")
        desc = _meta_tag(html, "description", "og:description")
        if not caption and desc:
            caption = re.split(r"\s+-\s+[^\-]{1,40}?于\s*\d{8}\s*发布在抖音", desc)[0].strip()
        if not author:
            m = re.search(r"-\s*([^\-]{1,40}?)于\s*(\d{4})(\d{2})(\d{2})\s*发布在抖音", desc or "")
            if m:
                author = m.group(1).strip()
                publish = f"{m.group(2)}-{m.group(3)}-{m.group(4)}"
        cover = cover or _meta_tag(html, "og:image")
    if not caption and html:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        if m:
            caption = re.sub(r"\s*[-_]\s*抖音.*$", "", html_mod.unescape(m.group(1))).strip()
    caption = (caption or "").strip()
    if not caption or caption in ("抖音精选电脑版", "抖音"):
        return None
    title = caption.splitlines()[0][:60] or "抖音作品"
    body = caption
    meta_line = []
    if author:
        meta_line.append(f"作者：{author}")
    if publish:
        meta_line.append(f"发布：{publish}")
    if stats:
        meta_line.append("　".join(f"{k} {v}" for k, v in stats.items() if v is not None))
    if meta_line:
        body += "\n\n> " + "　".join(meta_line)
    body += "\n\n> 抖音视频/图文：提取的是发布文案、作者、互动数据与封面（不含视频语音内容）"
    images = [html_mod.unescape(cover)] if cover else []
    return make_art("douyin", url, title, body, nickname=author, author=author,
                    publish=publish, images=images)


def extract_douyin(url, allow_browser=True):
    u = url
    # 短链展开（v.douyin.com）：跟随重定向到真实地址；302 到首页 = 短链失效
    if host_of(u) == "v.douyin.com":
        try:
            r = http_get(u, ua=MOBILE_UA, timeout=15)
            target = (r.url or "").strip()
            if re.match(r"https?://(www\.)?douyin\.com/?$", target):
                raise ExtractError("抖音短链已失效（跳转到了抖音首页），请在抖音 App 里重新复制分享链接")
            if target and target != u:
                u = target
        except ExtractError:
            raise
        except Exception:  # noqa: BLE001
            pass
    m = re.search(r"/(?:video|note|share/video|share/note|modal)/(\d+)", u) or \
        re.search(r"(?:modal_id|aweme_id|item_id|vid)=(\d+)", u) or re.search(r"/(\d{15,25})", u)
    vid = m.group(1) if m else None
    if vid is None:
        raise ExtractError("这不是有效的抖音作品链接（链接里没有作品 ID）")
    cands = []
    if vid:
        cands += [f"https://www.iesdouyin.com/share/video/{vid}/",
                  f"https://www.iesdouyin.com/share/note/{vid}/"]
    if "jingxuan.douyin.com" in host_of(u):
        cands.append(u)
    if u not in cands:
        cands.append(u)
    for cand in dict.fromkeys(cands):
        try:
            r = http_get(cand, ua=MOBILE_UA, timeout=20)
            # 短链失效会 302 到抖音首页（www.douyin.com），此时不是作品页
            if re.match(r"https?://(www\.)?douyin\.com/?$", r.url.strip()):
                continue
            html = decode_html(r)
            art = parse_douyin_html(html, r.url)
            if art:
                art["url"] = u
                return art
        except Exception:  # noqa: BLE001
            continue
    if allow_browser:
        try:
            html = browser_fetch_html(u)
            art = parse_douyin_html(html, u)
            if art:
                return art
        except BrowserUnavailable:
            pass
    if vid is None and not cands:
        raise ExtractError("这不是有效的抖音作品链接（短链可能已失效，或链接里没有作品 ID）")
    raise ExtractError("抖音作品文案未找到（短链可能已失效、需要登录，或作品已删除）")


# ---------------------------------------------------------------- 哔哩哔哩
def _bili_get(url, params=None):
    h = dict(BASE_HEADERS)
    h["Referer"] = "https://www.bilibili.com/"
    r = requests.get(url, params=params, headers=h, timeout=20)
    return r.json()


def _quill_to_md(ops):
    """B站专栏 content 是 Quill delta JSON（{"ops":[...]}）→ Markdown。

    实测 B站编辑器导出规则：
    - 文本 op 之后跟一个只含换行的 op，属性挂在该换行 op 上：
        {"attributes": {"sublock": {"header": "2"}}, "insert": "\\n"}  → 上一行是 H2
        {"attributes": {"list": "bullet"}, "insert": "\\n"}          → 上一行是列表项
        {"attributes": {"sublock": {}}, "insert": "\\n"}             → 上一行是普通段落（软换行）
        {"attributes": {"sublock": {}}, "insert": "\\n\\n"}          → 段落结束
    - 图片 op：{"insert": {"native-image": {"url": ...}}}，独立成块
    """
    blocks = []       # 每项 (kind, text) ；kind ∈ h1..h6 / li / p / img
    buf = []          # 当前行片段 [(text, bold)]

    def emit(kind, text):
        blocks.append((kind, text))

    def flush(kind):
        nonlocal buf
        text = "".join(x[0] for x in buf)
        buf = []
        if not text.strip():
            return
        # 粗体：仅当行内所有非空片段都是粗体
        nonempty = [x for x in _cur_segs if x[0].strip()]
        bold = bool(nonempty) and all(x[1] for x in nonempty)
        text = text.strip()
        if kind == "li":
            emit("li", f"**{text}**" if bold else text)
        elif kind.startswith("h"):
            emit(kind, text)
        else:
            emit("p", f"**{text}**" if bold else text)

    _cur_segs = []

    def set_segs():
        nonlocal _cur_segs
        _cur_segs = list(buf)

    for op in ops:
        attrs = op.get("attributes") or {}
        ins = op.get("insert")
        if isinstance(ins, dict):
            set_segs(); flush("p")
            img = ins.get("native-image") or {}
            src = img.get("url") or img.get("src") or ""
            if src:
                emit("img", src)
            continue
        if not isinstance(ins, str):
            continue
        if ins == "" :
            continue
        # 纯换行 op：结束上一行
        if ins.strip() == "" and buf:
            sub = attrs.get("sublock") or {}
            if isinstance(sub, dict) and sub.get("header"):
                set_segs(); flush("h" + str(min(int(sub["header"]), 6)))
            elif attrs.get("header"):
                set_segs(); flush("h" + str(min(int(attrs["header"]), 6)))
            elif attrs.get("list"):
                set_segs(); flush("li")
            else:
                set_segs(); flush("p")
            if ins.count("\n") >= 2:
                emit("blank", "")
            continue
        # 含文本的 op：拆分内部换行
        parts = ins.split("\n")
        for i, part in enumerate(parts):
            if part:
                buf.append((part, bool(attrs.get("bold"))))
            if i < len(parts) - 1 and buf:
                # 文本内嵌换行：按属性决定行类型
                sub = attrs.get("sublock") or {}
                if isinstance(sub, dict) and sub.get("header"):
                    set_segs(); flush("h" + str(min(int(sub["header"]), 6)))
                elif attrs.get("header"):
                    set_segs(); flush("h" + str(min(int(attrs["header"]), 6)))
                elif attrs.get("list"):
                    set_segs(); flush("li")
                else:
                    set_segs(); flush("p")
                if i + 1 < len(parts) and parts[i + 1] == "":
                    emit("blank", "")
    set_segs(); flush("p")

    # 组装 Markdown：列表项连续时不空行；段落之间空行；标题前空行
    out = []
    prev = None
    for kind, text in blocks:
        if kind == "blank":
            if out and out[-1] != "":
                out.append("")
            prev = "blank"
            continue
        if kind == "img":
            out.append(f"![]({text})")
            out.append("")
            prev = "img"
            continue
        if kind == "li":
            out.append(f"- {text}")
            prev = "li"
            continue
        if kind.startswith("h"):
            if out and out[-1] != "":
                out.append("")
            out.append("#" * int(kind[1]) + " " + text)
            out.append("")
            prev = "h"
            continue
        # 段落：与任何前一个非空块之间都空一行（Markdown 段落语义）
        if out and out[-1] != "":
            out.append("")
        out.append(text)
        prev = "p"
    md = "\n".join(out)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return md


def _extract_bili_article(cv_id, url):
    try:
        j = _bili_get("https://api.bilibili.com/x/article/view", {"id": cv_id})
    except Exception as e:  # noqa: BLE001
        raise ExtractError(f"B站专栏接口请求失败: {e}")
    if j.get("code") != 0:
        raise ExtractError(f"B站专栏接口返回错误: {j.get('message') or j.get('code')}")
    d = j.get("data") or {}
    title = (d.get("title") or "").strip() or "B站专栏"
    au = d.get("author") or {}
    author = au.get("name") or ""
    ts = d.get("publish_time") or d.get("ctime")
    publish = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""
    content = d.get("content") or ""
    body = ""
    if content.startswith("{"):
        try:
            body = _quill_to_md(json.loads(content).get("ops") or [])
        except Exception:  # noqa: BLE001
            body = ""
    if not body and content.startswith("<"):
        body = to_markdown(content, heading_style="ATX", strip=["span"])
    body = clean_md(body, title)
    stats = d.get("stats") or {}
    meta_line = []
    if author:
        meta_line.append(f"作者：{author}")
    if publish:
        meta_line.append(f"发布：{publish}")
    if d.get("words"):
        meta_line.append(f"字数：{d['words']}")
    for k, lab in (("view", "阅读"), ("like", "点赞"), ("reply", "评论"), ("favorite", "收藏")):
        if stats.get(k) is not None:
            meta_line.append(f"{lab} {stats[k]}")
    banner = d.get("banner_url") or ""
    images = [banner] if banner else []
    if banner:
        body = f"![]({banner})\n\n" + body
    body += "\n\n> " + "　".join(meta_line) if meta_line else body
    return make_art("bilibili", url, title, body, nickname="哔哩哔哩专栏", author=author,
                    publish=publish, images=images + images_from_md(body))


def extract_bilibili(url, allow_browser=True):
    u = url
    if "b23.tv" in host_of(u) or "bili2233" in host_of(u):
        try:
            u = http_get(u, timeout=15).url
        except Exception:  # noqa: BLE001
            pass
    m = re.search(r"/read/(?:cv)?(\d+)", u)
    if m:
        # 专栏接口偶发限流（-509）：短暂重试后再退到通用提取
        art = None
        last_err = None
        for attempt in range(3):
            try:
                art = _extract_bili_article(m.group(1), u)
                break
            except ExtractError as e:
                last_err = e
                if "频繁" not in str(e) or not allow_browser and attempt == 0:
                    break
                time.sleep(1.2 * (attempt + 1))
        if art:
            return art
        if "/read/" in u and allow_browser:
            try:
                return _extract_generic(u, allow_browser=True, platform_override="bilibili")
            except ExtractError:
                pass
        raise last_err or ExtractError("B站专栏提取失败")
    if "/read/" in u:
        return _extract_generic(u, allow_browser=allow_browser, platform_override="bilibili")
    m = re.search(r"(BV[0-9A-Za-z]{10})", u) or re.search(r"/av(\d+)", u, re.I)
    if m:
        key = m.group(1)
        params = {"bvid": key} if key.startswith("BV") else {"aid": key[2:] if key.lower().startswith("av") else key}
        if not key.startswith("BV"):
            params = {"aid": re.sub(r"\D", "", key)}
        j = None
        last = ""
        for attempt in range(3):
            try:
                j = _bili_get("https://api.bilibili.com/x/web-interface/view", params)
                if j.get("code") == 0:
                    break
                last = f"{j.get('message') or j.get('code')}"
            except Exception as e:  # noqa: BLE001
                last = str(e)
            time.sleep(0.8 * (attempt + 1))
        if not j or j.get("code") != 0:
            # 偶发限流/网络抖动：退到通用网页提取，拿到简介总比报错强
            try:
                return _extract_generic(url, allow_browser=allow_browser, platform_override="bilibili")
            except ExtractError:
                pass
            raise ExtractError(f"B站接口返回错误: {last or j.get('code')}")
        d = j.get("data") or {}
        title = d.get("title") or "B站视频"
        desc = (d.get("desc") or "").strip()
        owner = (d.get("owner") or {}).get("name") or ""
        pub = d.get("pubdate")
        publish = datetime.datetime.fromtimestamp(pub).strftime("%Y-%m-%d") if pub else ""
        stat = d.get("stat") or {}
        body_parts = []
        if desc:
            body_parts.append(desc)
        body_parts.append(
            f"**UP主**：{owner}　**发布时间**：{publish}\n\n"
            f"**播放**：{stat.get('view', '-')}　**点赞**：{stat.get('like', '-')}　"
            f"**投币**：{stat.get('coin', '-')}　**收藏**：{stat.get('favorite', '-')}　"
            f"**评论**：{stat.get('reply', '-')}\n\n"
            f"**视频地址**：https://www.bilibili.com/video/{d.get('bvid') or ''}")
        # 尝试获取 CC 字幕
        aid, cid = d.get("aid"), d.get("cid")
        has_subtitle = False
        if aid and cid:
            try:
                pj = _bili_get("https://api.bilibili.com/x/player/v2", {"aid": aid, "cid": cid})
                subs = ((pj.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
                if subs:
                    su = subs[0].get("subtitle_url") or ""
                    if su.startswith("//"):
                        su = "https:" + su
                    if su:
                        sj = requests.get(su, headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/"}, timeout=20).json()
                        lines = [x.get("content", "") for x in (sj.get("body") or []) if x.get("content")]
                        if lines:
                            body_parts.append("## 视频字幕\n\n" + "\n".join(lines))
                            has_subtitle = True
            except Exception:  # noqa: BLE001
                pass
        body = "\n\n".join(body_parts)
        images = []
        if d.get("pic"):
            images.append(d["pic"])
            body = f"![]({d['pic']})\n\n" + body
        return make_art("bilibili", url, title, body, nickname="哔哩哔哩", author=owner,
                        publish=publish, images=images,
                        note="" if has_subtitle else "视频：已提取简介与数据；无 CC 字幕，不含语音逐字稿")
    # 动态 / 图文 opus
    m = re.search(r"/(?:opus|dynamic)/(\d+)", u)
    if m:
        try:
            j = requests.get("https://api.bilibili.com/x/polymer/web-dynamic/v1/detail",
                             params={"id": m.group(1)},
                             headers={"User-Agent": DESKTOP_UA, "Referer": "https://t.bilibili.com/"}, timeout=20).json()
            item = ((j.get("data") or {}).get("item")) or {}
            mod = item.get("modules") or {}
            dyn = mod.get("module_dynamic") or {}
            desc = ((dyn.get("desc") or {}).get("text") or "").strip()
            major = dyn.get("major") or {}
            if not desc:
                desc = ((major.get("opus") or {}).get("summary") or {}).get("text") or ""
            author = (mod.get("module_author") or {}).get("name") or ""
            if desc:
                return make_art("bilibili", url, desc.splitlines()[0][:60], desc,
                                nickname="哔哩哔哩", author=author)
        except Exception:  # noqa: BLE001
            pass
    return _extract_generic(u, allow_browser=allow_browser, platform_override="bilibili")


# ---------------------------------------------------------------- 微博
def parse_weibo_html(html, url):
    soup = BeautifulSoup(html, "html.parser")
    title = _meta_tag(html, "og:title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        title = html_mod.unescape(m.group(1)).strip() if m else ""
    title = re.sub(r"\s*[-_]\s*微博.*$", "", title).strip()
    author = _meta_tag(html, "author")
    divs = soup.select('div[class*="htmlText"]')
    texts = []
    for d in divs:
        t = d.get_text("\n", strip=True)
        if t and len(t) > 5:
            texts.append(t)
    content = max(texts, key=len) if texts else ""
    if not content:
        d = soup.select_one('div[class*="detail_wbtext"], div.weibo-text, div#article_content')
        if d:
            content = d.get_text("\n", strip=True)
    if not content:
        return None
    images = []
    for img in soup.select('div[class*="pictureGrid"] img, div[class*="media-pic"] img'):
        src = img.get("src") or img.get("data-src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src and "sinaimg" in src and src not in images:
            images.append(src)
    if not images:
        og = _meta_tag(html, "og:image")
        if og:
            images.append(og)
    publish = ""
    m = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", html)
    if m:
        publish = m.group(1)
    else:
        m = re.search(r"(\d{2}-\d{2}\s+\d{2}:\d{2})", html)
        if m:
            publish = m.group(1)
    body = content
    if images:
        body += "\n\n" + "\n".join(f"![]({u})" for u in images)
    return make_art("weibo", url, title or content.splitlines()[0][:50], body,
                    nickname=author, author=author, publish=publish, images=images)


def extract_weibo(url, allow_browser=True):
    u = url
    m = re.search(r"(?:m\.weibo\.cn/detail/|weibo\.com/(?:2/)?detail/)([A-Za-z0-9]+)", u)
    cands = []
    if m:
        cands.append(f"https://weibo.com/2/detail/{m.group(1)}")
    cands.append(u)
    for cand in dict.fromkeys(cands):
        try:
            r = http_get(cand, ua=DESKTOP_UA)
            html = decode_html(r)
            if "Sina Visitor System" in html:
                continue
            art = parse_weibo_html(html, r.url)
            if art:
                return art
        except Exception:  # noqa: BLE001
            continue
    if allow_browser:
        try:
            html = browser_fetch_html(u)
            art = parse_weibo_html(html, u)
            if art:
                return art
            if html and ("出错啦" in html or "抱歉，出错" in html):
                raise ExtractError("该微博不存在或已被删除")
            md, meta = md_from_html(html, u)
            if len(clean_md(md, _meta_get(meta, "title"))) > 60:
                title = _meta_get(meta, "title") or "微博"
                return make_art("weibo", u, title, clean_md(md, title),
                                nickname="微博", author=clean_person(_meta_get(meta, "author")),
                                publish=_meta_get(meta, "date"), images=images_from_md(md))
        except BrowserUnavailable:
            pass
    if "ttarticle" in u:
        try:
            return _extract_generic(url, allow_browser=allow_browser, platform_override="weibo")
        except ExtractError:
            raise ExtractError("微博头条文章未提取到正文（可能需要登录，或文章已删除）")
    if html and ("出错啦" in html or "抱歉，出错" in html):
        raise ExtractError("该微博不存在或已被删除")
    raise ExtractError("微博正文未找到（可能需要登录，或链接为视频/特殊类型）")


# ---------------------------------------------------------------- 今日头条
def parse_toutiao_render(html, url):
    soup = BeautifulSoup(html, "html.parser")
    el = soup.find("script", id="RENDER_DATA")
    if not el:
        return None
    raw = urllib.parse.unquote(el.string or el.get_text() or "")
    try:
        d = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    tb = (((d.get("articleInfo") or {}).get("thread") or {}).get("threadBase")) or {}
    content = (tb.get("content") or tb.get("richContent") or "").strip()
    title = (tb.get("title") or content.splitlines()[0][:60] if content else "").strip()
    if not content and not title:
        return None
    if "<" in content and ">" in content:
        content = BeautifulSoup(content, "html.parser").get_text("\n", strip=True)
    author = (((tb.get("user") or {}).get("info") or {}).get("name")) or ""
    publish = ""
    ts = tb.get("createTime") or tb.get("modifyTime")
    if isinstance(ts, (int, float)) and ts > 0:
        if ts > 10 ** 12:
            ts = ts / 1000
        publish = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    images = []
    for key in ("largeImageList", "originImageList", "thumbImageList"):
        for it in tb.get(key) or []:
            if isinstance(it, dict):
                u = it.get("url") or it.get("urlList", {}).get("url") if isinstance(it.get("urlList"), dict) else it.get("url")
                if u and u not in images:
                    images.append(u)
            elif isinstance(it, str) and it.startswith("http") and it not in images:
                images.append(it)
    body = content
    if images:
        body += "\n\n" + "\n".join(f"![]({u})" for u in images)
    return make_art("toutiao", url, title or "今日头条", body, nickname=author, author=author,
                    publish=publish, images=images)


def extract_toutiao(url, allow_browser=True):
    u = url
    m = re.search(r"/w/(\d+)", u)
    if m:
        cand = f"https://m.toutiao.com/w/{m.group(1)}/"
        try:
            r = http_get(cand, ua=MOBILE_UA, timeout=20)
            html = decode_html(r)
            art = parse_toutiao_render(html, r.url)
            if art:
                return art
        except Exception:  # noqa: BLE001
            pass
    m = re.search(r"/(?:article|group)/(\d+)", u) or re.search(r"/i(\d{10,})", u)
    if m:
        for cand in (f"https://m.toutiao.com/article/{m.group(1)}/", u):
            try:
                r = http_get(cand, ua=MOBILE_UA if "m.toutiao" in cand else DESKTOP_UA, timeout=20)
                html = decode_html(r)
                art = parse_toutiao_render(html, r.url)
                if art:
                    return art
                md, meta = md_from_html(html, cand)
                md = clean_md(md, _meta_get(meta, "title"))
                if len(md) > 100:
                    title = _meta_get(meta, "title") or "今日头条"
                    return make_art("toutiao", r.url, title, md,
                                    nickname=clean_sitename(_meta_get(meta, "sitename")) or "今日头条",
                                    author=clean_person(_meta_get(meta, "author")),
                                    publish=_meta_get(meta, "date"), images=images_from_md(md))
            except Exception:  # noqa: BLE001
                continue
    return _extract_generic(url, allow_browser=allow_browser, platform_override="toutiao")


# ---------------------------------------------------------------- 分发
HANDLERS = {
    "wechat": extract_wechat,
    "zhihu": extract_zhihu,
    "xiaohongshu": extract_xiaohongshu,
    "douyin": extract_douyin,
    "bilibili": extract_bilibili,
    "weibo": extract_weibo,
    "toutiao": extract_toutiao,
    "36kr": extract_36kr,
    "huxiu": extract_huxiu,
}


def extract_article(url, allow_browser=True):
    """主入口：给一个链接，返回 {title, platform_name, nickname, author, publish, body, images, ...}。"""
    url = clean_url(url)
    if not url.startswith(("http://", "https://")):
        raise ExtractError("不是有效的 http(s) 链接")
    reason = unsupported_reason(url)
    if reason:
        raise ExtractError(reason)
    final_url = resolve_short(url)
    reason = unsupported_reason(final_url)
    if reason:
        raise ExtractError(reason)
    platform = detect_platform(final_url)
    handler = HANDLERS.get(platform)
    if handler:
        art = handler(final_url, allow_browser=allow_browser)
    else:
        art = _extract_generic(final_url, allow_browser=allow_browser)
    if art.get("url") and art["url"] != final_url and platform in ("xiaohongshu", "douyin", "weibo"):
        # 保持真实地址便于回溯
        art["source_url"] = art["url"]
    return art


# ---------------------------------------------------------------- 保存 / 纯文本
def safe_filename(s, maxlen=60):
    s = re.sub(r'[\\/:*?"<>|\r\n\t#]+', "_", s or "").strip(" ._")
    return (s[:maxlen] or "article")


def save_article(art, outdir, with_images=False):
    """保存一篇已解析的文章，返回 (md路径, 正文字数, 图片成功数/总数)。"""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    h = hashlib.md5(art["url"].encode()).hexdigest()[:6]
    body = art["body"]
    ok_img = 0
    if with_images and art.get("images"):
        dest = outdir / "images" / h
        dest.mkdir(parents=True, exist_ok=True)
        s = requests.Session()
        ref = art.get("url") or ""
        if ref:
            p = urllib.parse.urlsplit(ref)
            ref = f"{p.scheme}://{p.netloc}/"
        s.headers.update({"User-Agent": DESKTOP_UA, "Referer": ref})
        for i, src in enumerate(art["images"], 1):
            try:
                r = s.get(src, timeout=30)
                if r.status_code != 200 or not r.content:
                    continue
                ctype = r.headers.get("Content-Type", "")
                ext = ".gif" if "gif" in ctype else ".jpg" if "jpeg" in ctype else ".webp" if "webp" in ctype else ".png"
                name = f"img_{i:02d}{ext}"
                (dest / name).write_bytes(r.content)
                rel = f"images/{h}/{name}"
                body = body.replace(src, rel).replace(src.replace("&", "&amp;"), rel)
                ok_img += 1
            except Exception:  # noqa: BLE001
                continue
    lines = [f"# {art['title']}\n"]
    meta = [f"- 平台：{art.get('platform_name') or PLATFORM_NAMES.get(art.get('platform'), '网页')}"]
    if art.get("nickname"):
        meta.append(f"- 账号/站点：{art['nickname']}")
    if art.get("author") and art["author"] != art.get("nickname"):
        meta.append(f"- 作者：{art['author']}")
    if art.get("publish"):
        meta.append(f"- 发布时间：{art['publish']}")
    meta.append(f"- 原文链接：{art['url']}")
    if art.get("note"):
        meta.append(f"- 说明：{art['note']}")
    lines.append("\n".join(meta) + "\n\n---\n\n")
    lines.append(body + "\n")
    md = "".join(lines)
    plat = {"微信公众号": "公众号", "哔哩哔哩": "B站", "今日头条": "头条"}.get(art.get("platform_name"), art.get("platform_name", ""))
    prefix = f"[{plat}]" if plat else ""
    path = outdir / f"{prefix}{safe_filename(art['title'])}_{h}.md"
    path.write_text(md, encoding="utf-8")
    return path, len(art["body"]), ok_img


def plain_text(art):
    """复制到剪贴板用的纯文本：标题 + 来源行 + 正文（去图片）。"""
    head = art["title"]
    sub = art.get("platform_name") or ""
    if sub:
        head += f"（{sub}）"
    src = []
    who = art.get("author") or art.get("nickname")
    if who:
        src.append(who)
    if art.get("publish"):
        src.append(art["publish"])
    if src:
        head += "\n" + " · ".join(src)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", art["body"]).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    return head + "\n\n" + body


# ---------------------------------------------------------------- 命令行
def _log(msg):
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        print(msg)
    else:
        try:
            with open(Path(os.getenv("TEMP", ".")) / "link_fulltext_cli.log", "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:  # noqa: BLE001
            pass


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="全平台链接全文提取")
    ap.add_argument("urls", nargs="+")
    ap.add_argument("-o", "--outdir", default=".")
    ap.add_argument("--stdout", action="store_true")
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--no-browser", action="store_true", help="禁用本机浏览器兜底")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    failed = 0
    for raw in args.urls:
        urls = extract_urls(raw) or [raw]
        for url in urls:
            try:
                art = extract_article(url, allow_browser=not args.no_browser)
                if args.json:
                    print(json.dumps({k: (v if k != "body" else art[k][:500]) for k, v in art.items()},
                                     ensure_ascii=False))
                    continue
                if args.stdout:
                    print("# " + art["title"])
                    print(art["body"])
                    continue
                out = ""
                path, chars, imgs = save_article(art, args.outdir, args.images)
                _log(f"[ok] {art.get('platform_name')} | {path} ({chars} 字, 图 {imgs}/{len(art['images'])})")
            except Exception as e:  # noqa: BLE001
                failed += 1
                _log(f"[fail] {url}: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
