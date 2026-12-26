# PixivFavSearch（内测版 · 仅 Pixiv）

> 本地运行、一键启动的 Pixiv 收藏搜索工具 🔍

下载一个 exe，双击即用——桌面窗口打开，无需浏览器、无需安装 Python。**开箱即用**。

> **关于「内测版 · 仅 Pixiv」**：这一版只开放 **Pixiv 数据源**。
> nhentai / iwara / 18comic / 本地媒体库这几个插件还在代码里，但内测版不显示、
> 接口也一并向你拒绝（返回「内测版只开放 Pixiv 数据源」），等后续版本再开放。
> 本版**只提供安装版 / 单文件 exe**，便携 zip 暂不随发布；便携模式的数据路径已修正
> （`PixivFavSearchData\` 与主程序一致）。
> 相关接口（插件开关 / 抓取 / 脚本 / 缩略图 / 本地库 / 诊断）在 lite 下统一返回 403。

---

## 功能特性 ✨

- **全字段搜索** — 标题、标签、简介全部可搜
- **自定义收藏标签** — 你用「感受」「mvp」这些自定义标签分类，这里直接搜
- **手工标签** — 自己给作品打标签（多选 → 加标签），点卡片上的 `#标签` 就能按它搜
- **日文假名→罗马音** — 搜 `sakura` 也能找到 `サクラ`，跨语言模糊匹配
- **缩略图本地缓存** — 缩略图下载到本地，下次秒开
- **撤销/重做** — Ctrl+Z 撤销上一步搜索，Ctrl+Shift+Z 重做
- **内置检查更新** — 启动时自动检查 GitHub Releases 是否有新版（需要仓库已发布 Release）
- **带示例数据** — 开箱即有演示数据，没有自己的收藏也能先体验

---

## 快速开始 🚀

> **仅限 Windows 10/11**（需 WebView2 运行时，Win11 已内置），其他系统暂不支持

1. 下载 **PixivFavSearch-Setup-<版本>.exe**（安装版）或 **PixivFavSearch.exe**（单文件）
2. 双击运行，等 10-15 秒（首次解压运行时资源）
3. 窗口自动弹出，开始使用！首次会走一遍引导：登录 → 导入收藏 → 完成

> ⚠️ 点窗口右上角的 **× 只是把窗口收进系统托盘**（右下角图标区），不会退出程序。要彻底退出，右键托盘图标选「退出」。

### 首次使用（引导会一步步带你走）

1. **登录 Pixiv**：点「用 Edge 登录」，弹出的独立窗口里登录你的 Pixiv 账号（登录态由 Edge 自己的配置保存）
2. **导入收藏**：点「导入收藏」，程序会从 Pixiv 拉你的收藏并保存
   - 如果这一步失败，页面会出现 **重试导入 / 返回上一步 / 跳过先看看界面** 三个按钮，不会卡死
   - 看不到失败原因？在「设置 → 高级 → 详细日志」里有完整输出
3. **完成**：内测版跳过「数据源」步骤（只开放 Pixiv），直接进主界面

> 🧭 首次进入主界面会有一次 **7 页新手导览**，关掉后想再看：右上角「?」按钮或 设置 → 帮助。

---

## 导入你的收藏 📥

之后想更新收藏：主界面点 **「📥 导入/更新收藏」**。

- 登录态保存在 `%LOCALAPPDATA%\PixivFavSearch\data\cookies.json`，**只存在本地**，不会上传到任何服务器。
- 想清掉它：设置 → 安全 → **「清除并重新登录」**（删掉 cookies.json，下次需要重新登录）。
- 导入只请求 Pixiv 官方接口（`www.pixiv.net`），没有别的外发请求。

---

## 数据说明 📁

数据统一存在 **用户数据目录**：

```
%LOCALAPPDATA%\PixivFavSearch\
├── config.json           ← 设置（含 proxy，默认空 = 走系统代理/直连）
├── plugins.json          ← 插件配置（内测版不启用）
├── manual_tags.json      ← 手工标签（重新导入收藏不会丢）
├── backup\               ← 清空收藏前自动留下的备份（bookmarks.json.<时间>.pre-clear）
├── data\
│   ├── bookmarks.json    ← 你的收藏（导入后生成）
│   ├── coltags.json      ← 收藏夹分组
│   ├── cookies.json      ← Pixiv 登录态（本地）
│   └── thumbs\           ← 缩略图缓存
└── pix_assets\           ← 上传的封面图等
```

- **清空所有收藏**（设置 → 高级 → 清空）：只会删 `bookmarks.json` + `coltags.json`，
  **删前自动备份到 `backup\`**；手工标签、插件数据、缩略图、隐藏名单、Cookie 都保留。
- 数据跟随 Windows 用户账号，卸载/覆盖程序不影响收藏（安装版卸载时默认**保留**数据，会问你一次）。
- 想还原出厂状态？关掉程序，删掉 `%LOCALAPPDATA%\PixivFavSearch` 文件夹即可。

---

## 网络与代理说明 🌐

- **默认不设代理**：`config.json` 里 `proxy` 为空 = 走系统代理，没系统代理就直连。
- 如果 Pixiv 打不开：打开你的代理软件（v2rayN / Clash 等）并开启**系统代理**即可，程序自动跟随；
  或在 设置 → 网络 里填一个代理地址（如 `http://127.0.0.1:10808`）。
- 填了代理但连不上时，**导入会再试一次直连**，不会直接就失败。

---

## 测试隔离（回归不碰你的真实数据）

回归脚本会改插件开关、写标签。用环境变量 `PFS_APP_DATA=<目录>` 启动服务（server / exporter / desktop_app 同一个变量），数据就全写到那个目录里：

```bash
set PFS_APP_DATA=C:\temp\pfs_test
set PIX_PORT=8899
set PFS_EDITION=lite     # 或 full（全功能=公开版）
python pix_search_server.py
set PFS_BASE=http://127.0.0.1:8899
python regress_api.py
python regress_ui.py
```

`PFS_EDITION=lite` 时 `regress_api.py` 会自动把「多源/插件写接口」的断言标成 `- [SKIP lite]`（不算失败）；`full` 时全部照旧跑。

---

## 从源码编译 exe 🔨

### 准备
- Python 3.12（开发/打包用 3.12，3.11 也行）
- `pip install -r requirements.txt`（精确锁版本）

### 打包
```bat
python make_release.py --deploy      :: 构建 exe + 安装包，并覆盖桌面 exe
python make_release.py               :: 只打包
python make_release.py --skip-build  :: 已有 dist/PixivFavSearch.exe 时跳过重编
```
构建过程约 3 分钟，会占用较多 CPU/内存，**一次只跑一个**。

### 编译要点（踩过的坑）
- `.spec` 已内置配置：**pykakasi 的字典 `.db` 文件必须手动收集**，否则 exe 启动即崩——spec 里已用 `glob` 自动收集，别删
- onefile 模式，`console=False`（GUI 应用无黑窗）
- 程序图标 `icon.ico` 已在 spec 里指定
- 需要 `freeze_support`：多进程 GUI 在 onefile 下必须，`desktop_app.py` 已处理
- **版本号只改 `pix_search_server.py` 的 `VERSION` 一处**，脚本自动跟着变

---

## 许可证与第三方组件 📄

- 本项目：MIT License © 2026 HZm66647（见 `LICENSE`）
- 第三方组件与许可证见 **`THIRD_PARTY_LICENSES.md`**（打包进 exe 的 pykakasi 为 GPL-3.0-or-later，
  其源码地址与获取方式写在该文件里）
- **安装包 / exe 未做代码签名**：Windows SmartScreen 可能提示「已保护你的电脑」→ 点
  「更多信息」→「仍要运行」。详见 `docs/BUILD.md` 的签名说明。

**免责声明**：本工具仅用于个人收藏管理，请遵守 [Pixiv 服务条款](https://www.pixiv.net/terms/)。使用本工具产生的任何问题由使用者自行承担。

---

## Features ✨

- Full-text search across title, tags, and description
- Custom bookmark tag categories (coltags) + manual tags (`#tag` search)
- Japanese kana → romaji cross-language search
- Local thumbnail cache
- Undo / Redo (Ctrl+Z / Ctrl+Shift+Z)
- Built-in update check
- Demo data — works out of the box
- **Closed beta edition**: Pixiv source only; other plugins are hidden and their endpoints refuse requests.

## Quick Start 🚀

> **Windows 10/11 only** (WebView2 required, preinstalled on Win11)

1. Download **PixivFavSearch-Setup-<ver>.exe** or **PixivFavSearch.exe**
2. Double-click, wait 10-15s on first launch
3. The onboarding guide walks you through login → import → done

> ⚠️ Clicking **× only hides the window to the system tray**. Right-click the tray icon → "Exit" to fully quit.

## Import Your Bookmarks 📥

Click **"📥 Import / Update"** → log in through the Edge login window → bookmarks are fetched automatically.
The login cookies are stored **locally** at `%LOCALAPPDATA%\PixivFavSearch\data\cookies.json`, never uploaded;
remove them in Settings → Security → "Clear & re-login". Only requests to `www.pixiv.net`.

## Data 📁

All data lives in `%LOCALAPPDATA%\PixivFavSearch\`. "Clear all bookmarks" removes only
`bookmarks.json` + `coltags.json`, **backs them up to `backup\` first**, and keeps manual tags,
plugin data, thumbnails, hidden list and cookies.

## Network 🌐

`proxy` in `config.json` defaults to empty (follow system proxy / direct). With a proxy configured,
the importer falls back to a direct connection once if the proxy request fails.

## Build from Source 🔨

```bat
pip install -r requirements.txt
python make_release.py --deploy
```
Output: `dist\PixivFavSearch.exe` and `dist\installer\PixivFavSearch-Setup-<ver>.exe`.
The `.spec` already handles pykakasi `.db` data files (required or the exe crashes on startup).

## License 📄

MIT © 2026 HZm66647. Third-party components: see `THIRD_PARTY_LICENSES.md`.
Executables are **not code-signed** — SmartScreen may warn; see `docs/BUILD.md`.
