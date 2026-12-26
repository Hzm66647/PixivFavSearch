# PixivFavSearch 常见问题 FAQ

> 内测版回答的是「安装版 / 单文件 exe」的用法。源码直跑（`启动.bat`）的说法在最后一条。

## 1. 双击 exe 后 Windows 提示「已保护你的电脑」（蓝色 SmartScreen 弹窗）？
- 这是**没做代码签名**的正常现象，不是报错。点「更多信息」→「仍要运行」即可。
- exe 不会往注册表 / 系统服务里装东西，数据只在 `%LOCALAPPDATA%\PixivFavSearch`。

## 2. 启动后没看到窗口 / 8897 端口打不开？
- 先看右下角托盘图标：窗口可能被藏起来了（点窗口右上角 × 只是收进托盘）。右键托盘图标 → 显示窗口 / 退出。
- 再确认端口：命令行 `netstat -ano | findstr :8897`，有结果就是服务已经在跑。
- 还是不行：看 `%LOCALAPPDATA%\PixivFavSearch\log\app.log` 的最后几行。

## 3. 搜索没结果 / 搜不到东西？
- 还没导入自己的收藏时用示例数据（24 条占位作品），搜「示例」能看到。
- 已导入但搜不到：确认设置里 Pixiv 的条数是不是你的收藏数，不是 0。
- 日文作品名用罗马音也能搜（`sakura` 可搜到 `サクラ`）；简繁 / 异体字会归一后比较。

## 4. 缩略图加载不出来？
- 缩略图要从 Pixiv 服务器下载，国内访问可能需要代理。
- 默认**不设代理**（跟随系统代理 / 直连）。在设置 → 网络里填代理（如 `http://127.0.0.1:10808`）后重新打开即可。
- 缩略图下载失败不影响搜索，只是没图。

## 5. 导入收藏失败，怎么判断原因？
- 引导页失败时会给出「重试导入 / 返回上一步 / 跳过，先看看界面」三个按钮。
- 文案按原因区分：没登录 → 回上一步用 Edge 登录；cookie 过期 → 重新登录；403 → 检查登录 / 代理；429 → 等几分钟再试；网络连不上 → 检查网络 / 代理。
- 看不到原因时：设置 → 高级 → 详细日志，会写出完整报错。

## 6. 如何更新到新版本？
- 装新版安装包（或覆盖 exe）即可，**数据不会丢**（数据在固定目录，不在程序目录）。
- 程序启动时会检查 GitHub Releases 有没有新版本。

## 7. 安全吗？我的 Cookie 会泄露吗？
- 登录态存在本机 `%LOCALAPPDATA%\PixivFavSearch\data\cookies.json`（**本地文件**），只用来拉取你自己的收藏和缩略图。
- **不会上传到任何服务器**；对外请求只有：检查更新（GitHub）、导入收藏（pixiv.net API）、下载缩略图。
- 想清掉它：设置 → 高级 → Pixiv 登录 → 「清除并重新登录」，会删掉 cookies.json 并提示重新登录。
- 源码可查：`pix_search_server.py` / `pixiv_export.py`。

## 8. 我可以在其他设备上使用吗？
- 目前仅支持 Windows。
- 同一局域网可用手机访问：设置 → 网络里有「手机访问」二维码 / 地址 + 访问密钥（每台机器自己生成，默认必须带密钥）。
- 不要把端口暴露到公网。

## 9. 收藏数据存在哪里？格式是什么？
- `%LOCALAPPDATA%\PixivFavSearch\data\`：`bookmarks.json`（收藏）、`coltags.json`（收藏夹分组）、`cookies.json`、`thumbs\`（缩略图）
- 设置：`config.json`；手工标签 `manual_tags.json`；隐藏名单 `safe_hidden.json`；清空前的备份在 `backup\`
- JSON 结构跟 Pixiv API 返回字段一致（作品 ID、标题、标签、作者、简介…），懂技术可以直接改。

## 10. 清空收藏会不会把我的东西全删了？
- 只会删 `bookmarks.json` + `coltags.json`，而且**删前先备份**到 `backup\bookmarks.json.<时间>.pre-clear` / `coltags.json.<时间>.pre-clear`。
- 手工标签、插件数据、缩略图、隐藏名单、Cookie 都会保留。

## 11. 怎么完全卸载？
- 用安装包装的话：设置 → 应用 → PixivFavSearch → 卸载（卸载时会问一次要不要删数据，默认保留）。
- 数据目录是 `%LOCALAPPDATA%\PixivFavSearch`；想彻底清掉就手动删掉它。
- 单文件 exe 直接删 exe 即可。

## 12. 源码直接跑（不是 exe）
- `启动.bat`：找系统 Python（没有会下载 embed 版）；需要 `pip install -r requirements.txt`。
- 源码运行时数据目录跟 exe 一样（`%LOCALAPPDATA%\PixivFavSearch`），可用环境变量 `PFS_APP_DATA` 指定隔离目录（测试用）。
- 源码默认 `EDITION=lite`（只开放 Pixiv），`PFS_EDITION=full` 可开全功能（开发用）。
