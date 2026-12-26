# 构建与发布

一次做完三条产物：

```bash
python make_release.py            # exe + 便携 zip + 安装包
python make_release.py --deploy   # 另外覆盖桌面 exe
python make_release.py --skip-build
```

版本号只在 `pix_search_server.py` 的 `VERSION` 里改一处，脚本会读它，便携包和
安装包的文件名自动跟着变。手动改三处迟早会不一致。

## 产物

| 文件 | 用途 | 特点 |
|---|---|---|
| `dist/PixivFavSearch.exe` | 自己日常用 | 单文件，数据在 `%LOCALAPPDATA%\PixivFavSearch` |
| `dist/PixivFavSearch-Portable-<ver>.zip` | 便携版发布 | 带 `portable.flag`，数据写在程序目录，删文件夹即卸载 |
| `dist/installer/PixivFavSearch-Setup-<ver>.exe` | 安装版发布 | 注册卸载入口、桌面/开始菜单快捷方式 |

## 便携 vs 安装的判定

`pix_search_server.py` 的 `_resolve_app_data()`：

1. 程序目录有 `portable.flag` → 便携模式（数据在 `<exe目录>\PixivFavSearchData`）
2. 打包后（`sys.frozen`）且旁边已有 `PixivFavSearchData\` → 便携模式
3. 其余 → `%LOCALAPPDATA%\PixivFavSearch`

**判定里必须带 `sys.frozen`。** 源码目录本来就有 `data/`（放示例数据），不加这个
判断的话开发时一跑就把数据写进仓库，表现是「书签突然变成 0 条」。

## Inno Setup 怎么搞（不需要装）

官方安装包下下来，**不要用 7-Zip 解**——Inno 6.7 的新压缩格式 7-Zip 26.02 不认，
解出来只有 `[0]` 和 `CERTIFICATE` 两个 PE 节。直接静默装到一个临时目录：

```bash
curl -L -o is_setup.bin https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe
cp is_setup.bin setup.exe
./setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /DIR="C:\temp\Hermes\innosetup"
# 之后 ISCC.exe 就在 C:\temp\Hermes\innosetup\ISCC.exe
```

`/CURRENTUSER` 免管理员，不写注册表到 HKLM，卸载干净。

**下载后文件名别用 `.exe` 就放着不动**——火绒会按后缀把刚下好的安装器吃掉，
文件凭空消失。先存成 `.bin`，要用时再 `cp` 成 `.exe`。

## 安装包的几个关键设置

`installer.iss` 里：

- `PrivilegesRequired=lowest` + `PrivilegesRequiredOverridesAllowed=dialog`
  → 默认 per-user 安装，不弹 UAC。
- `AppMutex=PixivFavSearch_SingleInstance`
  → 与 `desktop_app.py` 的互斥锁同名。程序在跑时安装向导会提示先关掉，
  不会出现「文件被占用装不上」。**静默安装时它会直接中止**（rc=1），
  所以要先把实例全杀了再测。
- 卸载时用 `SuppressibleMsgBox(..., IDNO)` 问要不要删数据。
  **不能用 `MsgBox`**——`/VERYSILENT` 下它照样弹窗，静默卸载会永久卡住等一个人点按钮。

## 验证清单

```bash
# 静默装
PixivFavSearch-Setup-<ver>.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=C:\temp\_t
# 卸载入口
reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall /s /f PixivFavSearch
# 跑起来看是不是安装模式
curl 127.0.0.1:8897/api/version   # env.portable 应为 false
# 静默卸
C:\temp\_t\unins000.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
# 数据必须还在(默认保留)
dir "%LOCALAPPDATA%\PixivFavSearch"
```

## ffmpeg 不打包

单个 `ffmpeg.exe` 212 MB，只用来抽视频首帧，不值得塞进发布包。
`local_media.find_ffmpeg()` 的查找顺序：程序目录 → `程序目录\ffmpeg\` → PATH。
一个都没有时 `/api/version` 的 `env.ffmpeg_hint` 会给出可操作提示，前端据此提示用户，
而不是让人对着一堆空白缩略图猜。

---

## 签名与 SmartScreen（未签名）

exe / 安装包目前**没有代码签名证书**（签名要花钱、还要走证书审核）。结果是：
陌生人第一次双击会看到 Windows 的「已保护你的电脑」蓝色提示，要点「更多信息」→「仍要运行」。
- 熟人内测请提前告知对方这一步，不要让人以为程序坏了。
- 以后买了代码签名证书：`signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 PixivFavSearch.exe`
  （安装包 Setup 同样要签一次）。
- 未签名 ≠ 有病毒；校验办法：发出去的 SHA256 与本地 `certutil -hashfile <文件> SHA256` 对得上。

## 方案A（内测）构建差异

- `make_release.py` 现在默认**只出** `dist/PixivFavSearch.exe` + `dist/installer/PixivFavSearch-Setup-<ver>.exe`，
  便携 zip 要显式加 `--portable` 才打。
- 打包默认 `EDITION=lite`（只开放 Pixiv 数据源）：`pix_search_server.py` 顶部 `EDITION` 读环境变量
  `PFS_EDITION`，不设时 `lite`。`EDITION=lite` 时所有插件写/抓取接口返回 403「内测版只开放 Pixiv 数据源」。
  本地做全功能回归要 `PFS_EDITION=full` 启动。
- 回归隔离数据目录：启动服务器时设 `PFS_APP_DATA=<目录>`（server 和 exporter 都认），
  则不碰 `%LOCALAPPDATA%\PixivFavSearch`，回归脚本也读这个变量找导出目录/缩略图目录。
- 安装包语言列表还是 `en / jp` 两套（中文界面在程序内自己切）；方案A只发给熟人，
  中文安装向导属于 B 方案的事。
- 安装包现在会带上 `THIRD_PARTY_LICENSES.md`（pykakasi 是 GPL-3.0-or-later，源码地址在里面）。
