# 🔗 链接全文提取 · LinkFulltext

> 复制任意文章链接 → 一键提取全文 → 保存为干净的 **Markdown** 并复制到剪贴板。
> 还带「**公众号归档**」：给一个链接，把一个公众号合集里的全部文章整批拉下来。

[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6.svg)](#系统要求)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](requirements.txt)
[![Version](https://img.shields.io/badge/version-v2.2.0-orange.svg)](https://github.com/mastertian19/link-fulltext/releases)
[![Stars](https://img.shields.io/github/stars/mastertian19/link-fulltext?style=social)](https://github.com/mastertian19/link-fulltext)

![主界面](assets/screenshots/main-window.png)

---

## ✨ 这是什么

一个 Windows 桌面小工具（单文件 exe，免安装，不用装 Python）：

- **一键提取**：复制文章链接（分享文案也行，自动识别链接）→ 点「⚡ 一键提取」→ 得到干净的 Markdown 全文
- **多平台**：公众号、知乎、小红书、抖音、哔哩哔哩、微博、今日头条、36氪、虎嗅，以及十几家新闻/技术站点和任意静态网页
- **公众号归档**：粘贴某公众号任意一篇文章的链接，自动找出它所属的合集，把合集内全部文章逐篇提取成 Markdown + 目录 CSV / JSON（免登录）
- **批量**：一次粘贴多条链接，逐条处理
- **本地运行**：只访问你粘贴的网页及其图片；无登录、无遥测、不上传任何数据

---

## 📥 下载使用

到 [**Releases**](https://github.com/mastertian19/link-fulltext/releases) 下载最新版：

| 文件 | 说明 |
|---|---|
| `link-fulltext-v2.2.0-win64.zip` | 解压后双击 `链接全文提取.exe`（约 26 MB，无需安装） |

> exe 未签名：首次运行若 Windows SmartScreen 提示「已保护你的电脑」，点「更多信息 → 仍要运行」即可。

### 三步上手

1. 双击 `链接全文提取.exe`
2. 复制文章链接（会自动填入；也可以一次粘多条）
3. 点 **「⚡ 一键提取」**（或 `Ctrl + Enter`）
   - 文件保存到 `文档\链接全文\`，文件名带平台前缀，如 `[公众号]标题.md`
   - 全文同时复制到剪贴板
   - 想连图片一起下载：勾「下载图片」

---

## 📦 公众号归档（招牌功能）

![公众号归档窗口](assets/screenshots/archive-window.png)

主窗口点 **「📦 公众号归档…」** → 粘贴该公众号**任意一篇文章**的链接 → 点「▶ 开始归档」。

它会自动完成：

1. **识别公众号**：名称、微信号、原始 ID、简介、头像
2. **找出所属合集**：逐页拉取合集内的文章清单（免登录，拿到永久链接）
3. **逐篇提取全文**：限速 3–6 秒/篇，触发风控自动退避重试；可随时停止，重跑自动续传
4. **输出**到 `文档\公众号归档\<公众号名>\`：

```
公众号归档/<公众号名>/
├─ _公众号信息.json     账号信息 + 全部文章元数据（程序可读）
├─ _文章目录.csv        序号/发布时间/标题/作者/摘要/声明/合集/字数/图片数/原文链接/本地文件/状态
├─ _文章目录.md         可读目录，可点开本地文件
├─ 文章/2026-12-28_标题_9c6456.md   每篇一个 Markdown，头部带完整元信息
└─ images/<hash>/img_01.jpg…        图片（勾选「下载图片」时）
```

每篇能拿到的信息：标题、公众号、微信号、作者、发布时间、摘要、原创/转载、所属合集、「阅读原文」地址、永久链接、正文（Markdown）、图片、字数、外链数、是否含视频/音频/小程序、付费标记。

### 边界（如实说明，请先读）

- **清单来源是「合集」**：只包含作者归入合集的文章，没归入合集的不在清单里。
- **「全部历史文章」需要微信登录态**：2026-07 起微信关闭了公众号后台跨账号列表接口；本工具**不做登录态绕过**。
- **阅读数 / 点赞 / 在看 / 评论内容**：匿名访问时微信返回空值，本工具不采集。
- 归档内容版权归原作者，**仅供个人阅读研究**，请勿二次发布。

---

## 🌐 支持平台

| 平台 | 方式 | 提取内容 |
|---|---|---|
| 微信公众号 `mp.weixin.qq.com/s/...` | 直连 | 标题、公众号、微信号、作者、时间、摘要、原创/转载、阅读原文、合集、正文、图片、音视频标记 |
| 知乎 · 专栏 / 回答 / 问题页 | 浏览器渲染 | 标题、作者、时间、正文；回答页含赞同/评论/收藏 |
| 小红书（含 xhslink 短链） | 直连 | 标题、正文、作者、时间、图片 |
| 抖音（视频 / 分享页 / 短链） | 直连 | 文案、作者、发布日期、点赞/评论/分享、封面 |
| 哔哩哔哩 · 视频 / 专栏 | API | 标题、简介、UP 主、时间、播放/点赞/投币/收藏、CC 字幕、专栏全文 |
| 微博 / 今日头条 / 36氪 / 虎嗅 | 直连 / 渲染 | 全文与元数据 |
| 搜狐 / 网易 / 腾讯新闻 / 新浪 / 澎湃 / 凤凰网 / 少数派 / 东方财富 / 掘金 / CSDN | 通用 | 自动去平台模板尾巴的正文 |
| 豆瓣 / 简书 及任意静态文章网页 | 通用 | 正文提取；提取不到时浏览器兜底 |
| 什么值得买 | ⚠️ 可能遇滑块 | 有验证码时明确提示 |
| 视频类（抖音 / B站 / 小红书视频） | ⚠️ 仅文案/简介/字幕 | 不做语音转写 |
| 百度系（百家号 / 贴吧） | ❌ 不支持 | 会直接提示 |

> 知乎 / 36氪 / 虎嗅 需要本机有 Chrome 或 Edge（Windows 10/11 自带 Edge 即可）做无头渲染。

---

## 🚀 从源码运行

```bash
pip install -r requirements.txt
python src/link_gui.py                 # 启动桌面窗口
python src/link_fulltext.py --help     # 命令行用法
```

要求 Python 3.10+（开发环境 Python 3.10 / Windows 11）。Linux / macOS 未做正式验证。

### 命令行

```bash
# 单篇 / 多篇 → Markdown 文件
python src/link_fulltext.py "https://..." -o out

# 直接打到标准输出 / 输出 JSON
python src/link_fulltext.py "https://..." --stdout
python src/link_fulltext.py "https://..." --json

# 公众号归档（命令行）
python src/gzh_archive.py "<该公众号任意一篇文章链接>" -o 目录 --images --limit 10
python src/gzh_archive.py "<文章链接>" --list-only        # 只拉清单
```

打包后的 exe 也支持命令行：

```bash
链接全文提取.exe --cli <url> [-o 目录] [--images] [--no-browser]
链接全文提取.exe --archive <文章链接> [-o 目录] [--images] [--limit N] [--list-only]
```

### 重新打包 exe

```bash
build.bat          # 或 python build.py → dist\链接全文提取.exe（需 pip install pyinstaller）
```

---

## 🔧 技术要点

- **公众号文章页**：解析 `var msg_title / nickname / author / create_time / msg_desc / copyright_stat / msg_source_url` 与 `window.cgiDataNew`；正文容器 `#js_content`，图片在 `data-src`
- **合集接口（免登录）**：`mp/appmsgalbum?action=getalbum&__biz=…&album_id=…&count=20&begin_msgid=…&begin_itemidx=…&f=json`，单页 20 条，按 `continue_flag` 翻页，返回永久链接与发布时间
- **直连优先**：`requests` 直取；仅知乎 / 36氪 / 虎嗅走本机 Chrome/Edge 无头 CDP 渲染（不打包 Chromium）
- **通用正文**：`trafilatura` + 自研模板尾巴清理 + 导航壳守卫
- **打包**：PyInstaller 单文件（`--collect-data trafilatura`、`--collect-submodules websocket`），排除 torch 等大依赖

更细的说明见 [docs/使用说明.md](docs/使用说明.md) 与 [CHANGELOG.md](CHANGELOG.md)。

---

## ❓ 常见问题

| 提示 / 现象 | 怎么办 |
|---|---|
| 页面不存在或已被删除 | 内容已删或设私密，确认链接完整 |
| 短链已失效 | 抖音等短链过期，在 App 里重新「复制链接」 |
| 本机 IP 触发滑块验证 | 稍后重试 / 换网络 / 浏览器手动复制 |
| 需要浏览器渲染 | 勾选「浏览器兜底」，确认本机有 Chrome 或 Edge |
| 提示「文章不属于任何合集」 | 该号没有把文章归入合集，免登录拿不到清单 |
| exe 报毒 / SmartScreen 拦截 | PyInstaller 单文件常见误报，点「仍要运行」或从源码运行 |

---

## 🔒 隐私

- 全部在本机运行，只访问你粘贴的网页及其图片；不上传任何数据、无遥测。
- 配置只保存在 `%APPDATA%\LinkFulltext\config.json`。

## 📄 License

[MIT](LICENSE) © 2026 mastertian19

> 本项目仅供个人学习与阅读研究使用；请遵守目标网站的服务条款与内容版权，不要用于批量抓取或二次发布。
