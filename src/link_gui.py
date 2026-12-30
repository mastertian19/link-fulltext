#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""链接全文提取 — 全平台一键提取文章全文的桌面小工具（GUI）

用法：
    双击 exe 打开窗口：复制任意文章链接 → 自动填入 → 点「一键提取」
    命令行自检：链接全文提取.exe --cli <url> [-o 输出目录] [--images] [--no-browser]
"""
import json
import os
import re
import sys
import threading
from pathlib import Path

from link_fulltext import (PLATFORM_NAMES, extract_article, extract_urls, plain_text,
                           save_article, detect_platform, DESKTOP_UA)
import gzh_archive

APP_NAME = "LinkFulltext"
OLD_APP_NAME = "WxFulltext"
CFG_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / APP_NAME
CFG_FILE = CFG_DIR / "config.json"
OLD_CFG_FILE = Path(os.getenv("APPDATA", str(Path.home()))) / OLD_APP_NAME / "config.json"
DEFAULT_CFG = {
    "outdir": str(Path.home() / "Documents" / "链接全文"),
    "images": False,
    "autocopy": True,
    "auto_clipboard": True,
    "browser": True,
}


def load_config():
    cfg = dict(DEFAULT_CFG)
    src = CFG_FILE if CFG_FILE.exists() else (OLD_CFG_FILE if OLD_CFG_FILE.exists() else None)
    if src:
        try:
            old = json.loads(src.read_text(encoding="utf-8"))
            old_out = old.get("outdir", "")
            if old_out and "公众号全文" in old_out:
                old["outdir"] = DEFAULT_CFG["outdir"]
            cfg.update(old)
        except Exception:  # noqa: BLE001
            pass
    return cfg


def save_config(cfg):
    try:
        CFG_DIR.mkdir(parents=True, exist_ok=True)
        CFG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- CLI 自检模式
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


def run_cli(argv):
    if "--archive" in argv:
        return run_cli_archive(argv)
    with_images = "--images" in argv
    allow_browser = "--no-browser" not in argv
    outdir = DEFAULT_CFG["outdir"]
    if "-o" in argv:
        i = argv.index("-o")
        if i + 1 < len(argv):
            outdir = argv[i + 1]
    urls = []
    for a in argv:
        if a.startswith("http"):
            urls += extract_urls(a) or [a]
    rc = 0
    for url in urls:
        try:
            art = extract_article(url, allow_browser=allow_browser)
            path, chars, imgs = save_article(art, outdir, with_images)
            _log(f"[ok] {art.get('platform_name')} | {path} ({chars} 字, 图片 {imgs}/{len(art['images'])})")
        except Exception as e:  # noqa: BLE001
            rc = 1
            _log(f"[fail] {url}: {e}")
    return rc


# ---------------------------------------------------------------- GUI
def open_archive_window(parent, main_outdir=""):
    """公众号归档窗口：从一个文章链接出发，拉取合集全部文章并逐篇提取（后台线程，可停止，可续传）。"""
    import queue
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter import scrolledtext  # noqa: F401

    from link_fulltext import ExtractError, extract_urls

    win = tk.Toplevel(parent)
    win.title("公众号归档")
    win.geometry("860x680")
    win.minsize(720, 560)
    win.configure(bg="#F5F6F7")
    win.transient(parent)

    sub_font = ("Microsoft YaHei UI", 9)
    btn_font = ("Microsoft YaHei UI", 10)
    GREEN, GREEN_DARK = "#07C160", "#06AD56"

    head = tk.Frame(win, bg="#FFFFFF")
    head.pack(fill="x")
    tk.Label(head, text="📦 公众号归档", font=("Microsoft YaHei UI", 14, "bold"), bg="#FFFFFF", fg="#1A1A1A").pack(anchor="w", padx=16, pady=(12, 2))
    tk.Label(head, text="粘贴该公众号的任意一篇文章链接 → 自动识别公众号与合集 → 拉取全部文章清单 → 逐篇提取全文（可中断、可续传）",
             font=sub_font, bg="#FFFFFF", fg="#888888").pack(anchor="w", padx=16, pady=(0, 2))
    tk.Label(head, text="说明：清单来自公众号「合集」（免登录）。未归入合集的文章、以及阅读数/点赞数，需要微信登录态，本工具不绕过登录。",
             font=sub_font, bg="#FFFFFF", fg="#B26A00").pack(anchor="w", padx=16, pady=(0, 10))

    # 链接
    row = tk.Frame(win, bg="#F5F6F7")
    row.pack(fill="x", padx=16, pady=(10, 0))
    tk.Label(row, text="文章链接", font=("Microsoft YaHei UI", 10, "bold"), bg="#F5F6F7").pack(side="left")
    prefill = ""
    try:
        if hasattr(parent, "_last_input_text"):
            urls = extract_urls(parent._last_input_text.get("1.0", "end"))
            prefill = next((u for u in urls if "mp.weixin.qq.com" in u), "")
    except Exception:  # noqa: BLE001
        prefill = ""
    var_link = tk.StringVar(value=prefill)
    tk.Entry(row, textvariable=var_link, font=("Microsoft YaHei UI", 10), relief="flat", bg="#FFFFFF", fg="#333333",
             highlightbackground="#DCDFE6", highlightthickness=1).pack(side="left", fill="x", expand=True, padx=(8, 0), ipady=6, pady=4)

    # 选项
    opts = tk.Frame(win, bg="#F5F6F7")
    opts.pack(fill="x", padx=16, pady=(8, 0))
    var_img = tk.BooleanVar(value=True)
    var_list_only = tk.BooleanVar(value=False)
    var_limit = tk.IntVar(value=0)
    tk.Checkbutton(opts, text="下载图片到本地", variable=var_img, font=sub_font, bg="#F5F6F7", fg="#555555",
                   activebackground="#F5F6F7", selectcolor="#FFFFFF", cursor="hand2").pack(side="left")
    tk.Label(opts, text="只处理前", font=sub_font, bg="#F5F6F7", fg="#555555").pack(side="left", padx=(14, 4))
    tk.Spinbox(opts, from_=0, to=100000, textvariable=var_limit, width=6, font=sub_font).pack(side="left")
    tk.Label(opts, text="篇（0 = 全部）", font=sub_font, bg="#F5F6F7", fg="#555555").pack(side="left", padx=(4, 0))
    tk.Checkbutton(opts, text="仅拉取清单（不抓正文）", variable=var_list_only, font=sub_font, bg="#F5F6F7", fg="#555555",
                   activebackground="#F5F6F7", selectcolor="#FFFFFF", cursor="hand2").pack(side="left", padx=(14, 0))

    # 输出目录
    drow = tk.Frame(win, bg="#F5F6F7")
    drow.pack(fill="x", padx=16, pady=(8, 0))
    tk.Label(drow, text="保存到", font=sub_font, bg="#F5F6F7", fg="#666666").pack(side="left")
    var_out = tk.StringVar(value=gzh_archive.DEFAULT_OUT)
    entry_out = tk.Entry(drow, textvariable=var_out, font=sub_font, relief="flat", bg="#FFFFFF", fg="#444444",
                         highlightbackground="#DCDFE6", highlightthickness=1)
    entry_out.pack(side="left", fill="x", expand=True, padx=(8, 8), ipady=4)

    def choose_out():
        d = filedialog.askdirectory(initialdir=var_out.get() or str(Path.home()), title="选择归档保存目录", parent=win)
        if d:
            var_out.set(d)

    tk.Button(drow, text="选择…", font=sub_font, bg="#FFFFFF", fg="#333333", relief="flat",
              highlightbackground="#DCDFE6", highlightthickness=1, padx=10, pady=2, cursor="hand2",
              command=choose_out).pack(side="left")

    # 操作行
    act = tk.Frame(win, bg="#F5F6F7")
    act.pack(fill="x", padx=16, pady=(10, 0))
    btn_go = tk.Button(act, text="▶ 开始归档", font=("Microsoft YaHei UI", 11, "bold"), bg=GREEN, fg="#FFFFFF",
                       activebackground=GREEN_DARK, activeforeground="#FFFFFF", relief="flat", bd=0, padx=22, pady=7, cursor="hand2")
    btn_go.pack(side="left")
    btn_stop = tk.Button(act, text="■ 停止", font=btn_font, bg="#FFFFFF", fg="#333333", relief="flat", bd=0, padx=14, pady=7,
                         highlightbackground="#DCDFE6", highlightthickness=1, cursor="hand2", state="disabled")
    btn_stop.pack(side="left", padx=(10, 0))

    def open_out():
        d = Path(var_out.get().strip() or gzh_archive.DEFAULT_OUT)
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(d))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass

    tk.Button(act, text="📂 打开输出目录", font=btn_font, bg="#FFFFFF", fg="#333333", relief="flat", bd=0, padx=14, pady=7,
              highlightbackground="#DCDFE6", highlightthickness=1, cursor="hand2", command=open_out).pack(side="left", padx=(10, 0))

    # 进度 + 日志
    pbar = ttk.Progressbar(win, mode="determinate", maximum=100)
    pbar.pack(fill="x", padx=16, pady=(12, 2))
    var_prog = tk.StringVar(value="就绪")
    tk.Label(win, textvariable=var_prog, font=sub_font, bg="#F5F6F7", fg="#666666", anchor="w").pack(fill="x", padx=16)
    log_box = scrolledtext.ScrolledText(win, font=("Microsoft YaHei UI", 9), relief="flat", bg="#FFFFFF", fg="#333333",
                                        wrap="word", padx=10, pady=8, height=16, state="disabled")
    log_box.pack(fill="both", expand=True, padx=16, pady=(6, 12))

    q = queue.Queue()
    state = {"running": False}
    stop_evt = threading.Event()

    def log(msg):
        q.put(("log", msg))

    def flush():
        try:
            while True:
                kind, payload = q.get_nowait()
                if kind == "log":
                    log_box.configure(state="normal")
                    log_box.insert("end", payload + "\n")
                    log_box.see("end")
                    log_box.configure(state="disabled")
                elif kind == "prog":
                    done, total, title = payload
                    pct = (done * 100.0 / total) if total else 0
                    pbar["value"] = pct
                    var_prog.set("进度 %d / %d（%.0f%%）  %s" % (done, total, pct, (title or "")[:40]))
                elif kind == "done":
                    state["running"] = False
                    btn_go.configure(state="normal")
                    btn_stop.configure(state="disabled")
                    s = payload
                    var_prog.set("完成：成功 %(ok)d ｜ 已存在跳过 %(skipped)d ｜ 失败 %(failed)d ｜ 清单共 %(total_listed)d 篇 ｜ 用时 %(elapsed_sec).0f 秒" % s)
                    messagebox.showinfo("公众号归档完成",
                                        "公众号：%s\n清单共 %d 篇\n成功 %d ｜ 已存在跳过 %d ｜ 失败 %d\n\n输出目录：\n%s" % (
                                            s["account"]["nickname"], s["total_listed"], s["ok"], s["skipped"], s["failed"], s["output"]),
                                        parent=win)
                elif kind == "error":
                    state["running"] = False
                    btn_go.configure(state="normal")
                    btn_stop.configure(state="disabled")
                    var_prog.set("失败")
                    messagebox.showerror("公众号归档失败", payload, parent=win)
        except queue.Empty:
            pass
        win.after(120, flush)

    def on_progress(done, total, title):
        q.put(("prog", (done, total, title)))

    def start():
        if state["running"]:
            return
        urls = extract_urls(var_link.get())
        if not urls:
            messagebox.showwarning("缺少链接", "请粘贴该公众号的任意一篇文章链接（https://mp.weixin.qq.com/s/...）", parent=win)
            return
        state["running"] = True
        stop_evt.clear()
        btn_go.configure(state="disabled")
        btn_stop.configure(state="normal")
        log_box.configure(state="normal")
        log_box.delete("1.0", "end")
        log_box.configure(state="disabled")
        pbar["value"] = 0
        arc = gzh_archive.Archive(
            out_root=var_out.get().strip() or gzh_archive.DEFAULT_OUT,
            with_images=bool(var_img.get()), limit=int(var_limit.get() or 0),
            log=log, should_stop=stop_evt.is_set, progress=on_progress, list_only=bool(var_list_only.get()),
        )

        def worker():
            try:
                s = arc.run(urls)
                q.put(("done", s))
            except ExtractError as e:
                q.put(("error", str(e)))
            except Exception as e:  # noqa: BLE001
                q.put(("error", "%s: %s" % (type(e).__name__, e)))

        threading.Thread(target=worker, daemon=True).start()

    def stop():
        stop_evt.set()
        log("正在停止（等当前这一篇完成）…")

    btn_go.configure(command=start)
    btn_stop.configure(command=stop)
    win.protocol("WM_DELETE_WINDOW", lambda: (stop_evt.set(), win.destroy()))
    win.after(150, flush)
    return win


def run_cli_archive(argv):
    """exe 的公众号归档命令行：链接全文提取.exe --archive <文章链接> [-o 目录] [--images] [--limit N] [--list-only]"""
    import gzh_archive

    def out_dir():
        d = DEFAULT_CFG["outdir"]
        if "-o" in argv:
            i = argv.index("-o")
            if i + 1 < len(argv):
                d = argv[i + 1]
        return d

    links = [a for a in argv if a.startswith("http")]
    limit = 0
    if "--limit" in argv:
        i = argv.index("--limit")
        if i + 1 < len(argv):
            try:
                limit = int(argv[i + 1])
            except ValueError:
                limit = 0
    arc = gzh_archive.Archive(out_root=out_dir(), with_images="--images" in argv, limit=limit,
                              log=_log, list_only="--list-only" in argv)
    try:
        s = arc.run(links)
        _log("[archive-done] 成功 %(ok)d ｜ 跳过 %(skipped)d ｜ 失败 %(failed)d ｜ 清单 %(total_listed)d 篇 → %(output)s" % s)
        return 0
    except Exception as e:  # noqa: BLE001
        _log("[archive-fail] %s" % e)
        return 1


# ---------------------------------------------------------------- GUI
def create_app(cfg):
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, ttk

    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass

    root = tk.Tk()
    root.title("链接全文提取")
    root.geometry("980x775")
    root.minsize(800, 600)
    root.configure(bg="#F5F6F7")

    try:
        scale = root.winfo_fpixels("1i") / 72.0
        root.tk.call("tk", "scaling", scale)
    except Exception:  # noqa: BLE001
        pass

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        try:
            tkfont.nametofont(name).configure(family="Microsoft YaHei UI", size=10)
        except Exception:  # noqa: BLE001
            pass
    title_font = ("Microsoft YaHei UI", 15, "bold")
    sub_font = ("Microsoft YaHei UI", 9)
    btn_font = ("Microsoft YaHei UI", 10)
    primary_font = ("Microsoft YaHei UI", 12, "bold")
    mono_font = ("Microsoft YaHei UI", 10)

    WECHAT_GREEN = "#07C160"
    WECHAT_DARK = "#06AD56"

    results = []
    last_clip = {"text": ""}
    busy = {"on": False}

    # ---------- 顶部标题
    head = tk.Frame(root, bg="#FFFFFF")
    head.pack(fill="x")
    tk.Label(head, text="🔗 链接全文提取", font=title_font, bg="#FFFFFF", fg="#1A1A1A").pack(anchor="w", padx=18, pady=(14, 2))
    tk.Label(head, text="复制文章链接 → 自动填入 → 一键提取 → 保存 Markdown 并复制全文",
             font=sub_font, bg="#FFFFFF", fg="#888888").pack(anchor="w", padx=18, pady=(0, 2))
    tk.Label(head, text="支持：微信公众号 · 知乎(专栏/回答) · 小红书 · 抖音 · 哔哩哔哩(视频/专栏) · 微博 · 今日头条 · 36氪/虎嗅 · 新闻/博客 ｜ 不做百度系（百家号/贴吧）",
             font=sub_font, bg="#FFFFFF", fg="#07A35A", wraplength=930, justify="left").pack(anchor="w", padx=18, pady=(0, 10))

    # ---------- 链接输入
    box = tk.Frame(root, bg="#F5F6F7")
    box.pack(fill="x", padx=16, pady=(10, 0))
    bar = tk.Frame(box, bg="#F5F6F7")
    bar.pack(fill="x")
    tk.Label(bar, text="文章链接（每行一个）", font=("Microsoft YaHei UI", 10, "bold"), bg="#F5F6F7").pack(side="left")
    tk.Label(bar, text="支持直接粘贴分享文案 / 一次多篇 / 自动识别平台", font=sub_font, bg="#F5F6F7", fg="#999999").pack(side="left", padx=(8, 0))

    input_frame = tk.Frame(box, bg="#FFFFFF", highlightbackground="#DCDFE6", highlightthickness=1)
    input_frame.pack(fill="x", pady=(6, 0))
    input_text = tk.Text(input_frame, height=4, font=mono_font, relief="flat", bg="#FFFFFF", fg="#333333",
                         wrap="word", padx=10, pady=8, undo=True)
    input_text.pack(fill="x")

    # ---------- 操作行
    act = tk.Frame(root, bg="#F5F6F7")
    act.pack(fill="x", padx=16, pady=(10, 0))

    btn_extract = tk.Button(act, text="⚡ 一键提取", font=primary_font, bg=WECHAT_GREEN, fg="#FFFFFF",
                            activebackground=WECHAT_DARK, activeforeground="#FFFFFF", relief="flat",
                            bd=0, padx=26, pady=8, cursor="hand2")
    btn_extract.pack(side="left")

    btn_paste = tk.Button(act, text="📋 读取剪贴板", font=btn_font, bg="#FFFFFF", fg="#333333",
                          activebackground="#EEEEEE", relief="flat", bd=0, padx=14, pady=8,
                          highlightbackground="#DCDFE6", highlightthickness=1, cursor="hand2",
                          command=lambda: read_clipboard(manual=True))
    btn_paste.pack(side="left", padx=(10, 0))

    btn_open = tk.Button(act, text="📂 打开输出目录", font=btn_font, bg="#FFFFFF", fg="#333333",
                         activebackground="#EEEEEE", relief="flat", bd=0, padx=14, pady=8,
                         highlightbackground="#DCDFE6", highlightthickness=1, cursor="hand2",
                         command=lambda: open_dir())
    btn_open.pack(side="left", padx=(10, 0))

    btn_archive = tk.Button(act, text="📦 公众号归档…", font=btn_font, bg="#FFFFFF", fg="#333333",
                            activebackground="#EEEEEE", relief="flat", bd=0, padx=14, pady=8,
                            highlightbackground="#DCDFE6", highlightthickness=1, cursor="hand2",
                            command=lambda: open_archive_window(root, var_outdir.get()))
    btn_archive.pack(side="left", padx=(10, 0))

    var_images = tk.BooleanVar(value=cfg.get("images", False))
    var_autocopy = tk.BooleanVar(value=cfg.get("autocopy", True))
    var_autoclip = tk.BooleanVar(value=cfg.get("auto_clipboard", True))
    var_browser = tk.BooleanVar(value=cfg.get("browser", True))

    chk = tk.Frame(root, bg="#F5F6F7")
    chk.pack(fill="x", padx=16, pady=(6, 0))
    for text, var, tip in (("下载图片", var_images, "把文中图片下载到本地并改 Markdown 为本地路径"),
                           ("提取后复制全文", var_autocopy, "提取完成后把全文复制到剪贴板"),
                           ("自动读剪贴板", var_autoclip, "监测剪贴板里的链接并自动填入"),
                           ("浏览器兜底", var_browser, "遇到知乎/36氪/虎嗅等需要 JS 渲染或反爬的站点，调用本机 Chrome/Edge 无头渲染")):
        cb = tk.Checkbutton(chk, text=text, variable=var, font=sub_font, bg="#F5F6F7", fg="#555555",
                            activebackground="#F5F6F7", selectcolor="#FFFFFF", cursor="hand2")
        cb.pack(side="left", padx=(8, 0))
    tk.Label(chk, text="浏览器兜底 = 知乎 / 36氪 / 虎嗅用本机 Chrome 或 Edge 渲染",
             font=sub_font, bg="#F5F6F7", fg="#999999").pack(side="right")

    # ---------- 输出目录行
    dirrow = tk.Frame(root, bg="#F5F6F7")
    dirrow.pack(fill="x", padx=16, pady=(8, 0))
    tk.Label(dirrow, text="保存到：", font=sub_font, bg="#F5F6F7", fg="#666666").pack(side="left")
    var_outdir = tk.StringVar(value=cfg["outdir"])
    entry_dir = tk.Entry(dirrow, textvariable=var_outdir, font=sub_font, relief="flat",
                         bg="#FFFFFF", fg="#444444", highlightbackground="#DCDFE6", highlightthickness=1)
    entry_dir.pack(side="left", fill="x", expand=True, padx=(4, 8), ipady=4)

    def choose_dir():
        d = filedialog.askdirectory(initialdir=var_outdir.get() or str(Path.home()), title="选择保存目录")
        if d:
            var_outdir.set(d)
            save_cfg()

    tk.Button(dirrow, text="选择…", font=sub_font, bg="#FFFFFF", fg="#333333", relief="flat",
              highlightbackground="#DCDFE6", highlightthickness=1, padx=10, pady=2, cursor="hand2",
              command=choose_dir).pack(side="left")

    # ---------- 结果列表 + 预览
    paned = tk.PanedWindow(root, orient="vertical", bg="#F5F6F7", sashwidth=6, bd=0)
    paned.pack(fill="both", expand=True, padx=16, pady=(12, 6))

    list_frame = tk.Frame(paned, bg="#F5F6F7")
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:  # noqa: BLE001
        pass
    style.configure("Treeview", font=sub_font, rowheight=26, background="#FFFFFF", fieldbackground="#FFFFFF")
    style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
    tree = ttk.Treeview(list_frame, columns=("idx", "platform", "title", "status", "chars"),
                        show="headings", height=4)
    tree.heading("idx", text="#")
    tree.heading("platform", text="平台")
    tree.heading("title", text="标题")
    tree.heading("status", text="状态")
    tree.heading("chars", text="字数")
    tree.column("idx", width=36, anchor="center", stretch=False)
    tree.column("platform", width=92, anchor="center", stretch=False)
    tree.column("title", width=480, anchor="w")
    tree.column("status", width=150, anchor="center", stretch=False)
    tree.column("chars", width=62, anchor="center", stretch=False)
    tree.pack(side="left", fill="both", expand=True)
    sb1 = ttk.Scrollbar(list_frame, orient="vertical", command=tree.yview)
    sb1.pack(side="right", fill="y")
    tree.configure(yscrollcommand=sb1.set)
    paned.add(list_frame, minsize=120, height=140)

    prev_frame = tk.Frame(paned, bg="#FFFFFF", highlightbackground="#DCDFE6", highlightthickness=1)
    prev_label = tk.Label(prev_frame, text="内容预览", font=("Microsoft YaHei UI", 9, "bold"),
                          bg="#FFFFFF", fg="#888888", anchor="w")
    prev_label.pack(fill="x", padx=10, pady=(6, 0))
    preview = tk.Text(prev_frame, font=mono_font, relief="flat", bg="#FFFFFF", fg="#333333",
                      wrap="word", padx=12, pady=6, state="disabled")
    preview.pack(side="left", fill="both", expand=True)
    sb2 = ttk.Scrollbar(prev_frame, orient="vertical", command=preview.yview)
    sb2.pack(side="right", fill="y")
    preview.configure(yscrollcommand=sb2.set)
    paned.add(prev_frame, minsize=200)

    status = tk.Label(root, text="就绪 · 复制任意文章链接后会自动出现在上面，点「一键提取」即可", font=sub_font,
                      bg="#EDEFF2", fg="#666666", anchor="w", padx=16, pady=6)
    status.pack(fill="x", side="bottom")

    # ---------- 逻辑
    def save_cfg():
        save_config({"outdir": var_outdir.get().strip() or DEFAULT_CFG["outdir"],
                     "images": bool(var_images.get()),
                     "autocopy": bool(var_autocopy.get()),
                     "auto_clipboard": bool(var_autoclip.get()),
                     "browser": bool(var_browser.get())})

    def set_status(msg, color="#666666"):
        status.configure(text=msg, fg=color)

    def open_dir():
        d = Path(var_outdir.get().strip() or DEFAULT_CFG["outdir"])
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(d))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            messagebox.showinfo("输出目录", str(d))

    def current_urls():
        return extract_urls(input_text.get("1.0", "end"))

    def fill_links(urls, append=False):
        if not urls:
            return
        existing = set(current_urls())
        new = [u for u in urls if u not in existing]
        if not new:
            return
        cur = input_text.get("1.0", "end").strip()
        text = "\n".join(new)
        if append and cur:
            text = cur + "\n" + text
        input_text.delete("1.0", "end")
        input_text.insert("1.0", text)

    def read_clipboard(manual=False):
        try:
            clip = root.clipboard_get()
        except Exception:  # noqa: BLE001
            clip = ""
        last_clip["text"] = clip
        urls = extract_urls(clip or "")
        if urls:
            fill_links(urls, append=True)
            if manual:
                set_status(f"已读取 {len(urls)} 条链接，点「一键提取」开始")
        elif manual:
            set_status("剪贴板里没找到链接", "#D9534F")

    def poll_clipboard():
        try:
            if var_autoclip.get() and not busy["on"]:
                try:
                    clip = root.clipboard_get()
                except Exception:  # noqa: BLE001
                    clip = ""
                if clip and clip != last_clip["text"]:
                    last_clip["text"] = clip
                    urls = extract_urls(clip)
                    if urls:
                        existing = set(current_urls())
                        if any(u not in existing for u in urls):
                            fill_links(urls, append=True)
                            set_status("检测到剪贴板里的链接，点「一键提取」")
        finally:
            root.after(800, poll_clipboard)

    def show_preview(item):
        preview.configure(state="normal")
        preview.delete("1.0", "end")
        if item.get("ok"):
            art = item["art"]
            head_line = art["title"] + "\n"
            line2 = f"平台：{art.get('platform_name') or '网页'}"
            if art.get("nickname"):
                line2 += f"　账号/站点：{art['nickname']}"
            if art.get("author") and art["author"] != art.get("nickname"):
                line2 += f"　作者：{art['author']}"
            if art.get("publish"):
                line2 += f"　发布：{art['publish']}"
            if art.get("note"):
                line2 += f"　（{art['note']}）"
            preview.insert("1.0", head_line + line2 + f"\n已保存：{item['path']}\n" + "─" * 40 + "\n" + art["body"])
            prev_label.configure(text=f"内容预览 · {art.get('platform_name', '')} · {art['title']}")
        else:
            msg = item.get("msg", "未知错误")
            tip = ""
            if "人机验证" in msg or "滑块" in msg:
                tip = "\n\n建议：① 稍等几分钟再试；② 换网络（如手机热点）；③ 直接在浏览器打开后手动复制正文。"
            elif "百度" in msg:
                tip = "\n\n说明：本工具不做百度系内容（百家号/贴吧以 SEO 农场与营销稿为主，非专业核心内容）。"
            elif "失效" in msg or "删除" in msg or "不存在" in msg:
                tip = "\n\n建议：确认链接是否完整复制，或内容是否已被作者删除/设为私密。"
            elif "登录" in msg:
                tip = "\n\n建议：该内容需登录后查看，本工具不做登录态抓取；请在 App 内打开。"
            elif "浏览器" in msg or "Chrome" in msg:
                tip = "\n\n建议：本机需安装 Chrome 或 Edge；或勾选「浏览器兜底」后重试。"
            preview.insert("1.0", f"提取失败：{msg}\n\n链接：{item['url']}{tip}")
            prev_label.configure(text="内容预览 · 失败原因")
        preview.configure(state="disabled")
        preview.yview_moveto(0)

    def on_tree_select(_evt=None):
        sel = tree.selection()
        if not sel:
            return
        try:
            idx = int(sel[0])
        except ValueError:
            return
        if 0 <= idx < len(results):
            show_preview(results[idx])

    tree.bind("<<TreeviewSelect>>", on_tree_select)

    def do_extract():
        if busy["on"]:
            return
        urls = current_urls()
        if not urls:
            messagebox.showwarning("没有链接", "请先粘贴文章链接（https://...）")
            return
        save_cfg()
        outdir = Path(var_outdir.get().strip() or DEFAULT_CFG["outdir"])
        with_images = bool(var_images.get())
        autocopy = bool(var_autocopy.get())
        allow_browser = bool(var_browser.get())

        busy["on"] = True
        results.clear()
        for i in tree.get_children():
            tree.delete(i)
        btn_extract.configure(state="disabled", text="提取中…", bg="#9EDDB8")
        set_status(f"正在提取 {len(urls)} 篇…", "#07C160")

        def worker():
            for i, url in enumerate(urls, 1):
                root.after(0, lambda i=i, url=url: set_status(f"正在提取第 {i}/{len(urls)} 篇…", "#07C160"))
                try:
                    art = extract_article(url, allow_browser=allow_browser)
                    path, chars, _ = save_article(art, outdir, with_images)
                    item = {"ok": True, "url": url, "art": art, "path": str(path), "chars": chars}
                except Exception as e:  # noqa: BLE001
                    item = {"ok": False, "url": url, "msg": str(e)}
                results.append(item)
                root.after(0, lambda item=item, i=i: add_row(item, i, len(urls)))
            root.after(0, finish)

        def add_row(item, i, total):
            status_txt = "✅ 成功" if item["ok"] else "❌ 失败"
            try:
                plat_txt = item["art"].get("platform_name", "") if item["ok"] else (
                    PLATFORM_NAMES.get(detect_platform(item["url"]), "网页"))
            except Exception:
                plat_txt = "-"
            title_txt = item["art"]["title"] if item["ok"] else (item.get("msg") or item["url"])
            chars_txt = str(item["chars"]) if item["ok"] else "-"
            iid = str(len(results) - 1)
            tree.insert("", "end", iid=iid, values=(i, plat_txt, title_txt, status_txt, chars_txt))
            if item["ok"] and len(results) == 1:
                tree.selection_set("0")
            show_preview(item)
            set_status(f"已完成 {i}/{total}…", "#07C160")

        def finish():
            busy["on"] = False
            btn_extract.configure(state="normal", text="⚡ 一键提取", bg=WECHAT_GREEN)
            ok = [r for r in results if r["ok"]]
            fail = [r for r in results if not r["ok"]]
            copied = ""
            if autocopy and ok:
                text = "\n\n" + ("=" * 60 + "\n\n").join(plain_text(r["art"]) for r in ok)
                try:
                    root.clipboard_clear()
                    root.clipboard_append(text)
                    last_clip["text"] = root.clipboard_get()
                    copied = "，全文已复制到剪贴板"
                except Exception:  # noqa: BLE001
                    copied = ""
            msg = f"完成：成功 {len(ok)} 篇"
            if fail:
                msg += f"，失败 {len(fail)} 篇"
            msg += f"{copied} · 已保存到 {outdir}"
            set_status(msg, "#07C160" if not fail else "#D9534F")

        threading.Thread(target=worker, daemon=True).start()

    btn_extract.configure(command=do_extract)
    input_text.bind("<Control-Return>", lambda _e: (do_extract(), "break")[1])
    root.bind("<Control-Return>", lambda _e: (do_extract(), "break")[1])

    def on_close():
        save_cfg()
        root.destroy()

    root._last_input_text = input_text
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(300, lambda: read_clipboard(manual=False))
    root.after(900, poll_clipboard)
    root.after(200, lambda: input_text.focus_set())
    return root


def main():
    argv = sys.argv[1:]
    if "--archive" in argv:
        # 公众号归档命令行模式（不打开窗口）
        sys.exit(run_cli_archive(argv))
    if "--cli" in argv:
        sys.exit(run_cli(argv[argv.index("--cli") + 1:]))
    cfg = load_config()
    root = create_app(cfg)
    root.mainloop()


if __name__ == "__main__":
    main()
