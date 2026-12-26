# -*- mode: python ; coding: utf-8 -*-
"""PixivFavSearch 桌面版打包配置 (重建版)

入口: desktop_app.py (pywebview 窗口 + pystray 托盘 + 单实例锁)
要点 (README「编译要点」):
  - console=False  GUI 应用无黑窗
  - pykakasi 的 .db 字典数据必须显式收集, 否则 exe 启动即崩 (MEI 临时目录找不到)
  - freeze_support 已在 desktop_app.py 处理 (onefile 多进程 GUI 必需)
  - icon.ico 作为程序图标
"""
import glob, os
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# --- pykakasi 字典数据 (必需, 别删) ---
datas = []
try:
    import pykakasi
    _pk = os.path.dirname(pykakasi.__file__)
    for _f in glob.glob(os.path.join(_pk, "data", "*.db")):
        datas.append((_f, "pykakasi/data"))
except Exception:
    pass

# --- 首次运行回退用示例数据 (全新机器无收藏时展示, 别删) ---
_spdir = globals().get("SPECPATH") or os.path.dirname(os.path.abspath(globals().get("SPEC", ".")))
_demo = os.path.join(_spdir, "data", "demo_data.json")
if os.path.exists(_demo):
    datas.append((_demo, "."))
else:
    print(f"[SPEC-WARN] 未找到示例数据: {_demo}")

# --- 前端资源 (必需, 别删) ---
# index.html / app.css / app.js / first-run.html 原先作为字符串内嵌在
# pix_search_server.py 里, 现在搬到 web/ 当静态文件。运行期由 _res_path() 定位:
#   * 源码运行 → 与本文件同级
#   * onefile/onedir 运行 → sys._MEIPASS/web
# 漏了这里 = 打包后首页白屏(会打印「前端资源缺失」提示, 不会静默)。
_webdir = os.path.join(_spdir, "web")
if os.path.isdir(_webdir):
    for _f in ("index.html", "app.css", "app.js", "first-run.html", "tutorial.html"):
        _p = os.path.join(_webdir, _f)
        if os.path.exists(_p):
            datas.append((_p, "web"))
        else:
            print(f"[SPEC-WARN] 前端资源缺失: {_p}")
else:
    print(f"[SPEC-WARN] 未找到 web 目录: {_webdir}")

# --- jieba / opencc / pypinyin 数据 ---
for _mod in ("jieba", "opencc", "pypinyin"):
    try:
        datas += collect_data_files(_mod)
    except Exception:
        pass

# --- pywebview / pystray 平台后端子模块 ---
hiddenimports = []
for _m in ("webview", "pystray"):
    try:
        hiddenimports += collect_submodules(_m)
    except Exception:
        pass
hiddenimports += [
    "webview.platforms.edgechromium", "webview.platforms.winforms",
    "clr", "pythonnet",
    "pystray._win32",
    "pykakasi", "jieba", "opencc", "pypinyin", "socks",
    # 本地媒体库插件模块: 在函数内延迟 import(local_media), PyInstaller 静态分析可能漏,
    # 必须显式声明, 否则打出的 exe 一启用插件就报 "local_media 模块不可用"
    "local_media",
    # v1.22.16 插件半自动抓取器(独立 Edge + CDP 翻页): server 里 try/except 动态 import
    "plugin_fetcher",
    # 零依赖小骨架: 路由表/参数校验/统一错误出口。desktop_app 与 server 都直接 import,
    # 静态分析能看见; 显式写上只是为了任何动态导入场景下不漏。
    "http_kit",
    # 手机连接二维码: segno 在函数内延迟 import(_qr_svg), 静态分析看不见
    "segno",
]

a = Analysis(
    ['desktop_app.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # numpy/scipy/matplotlib: 项目运行时不使用(仅本地分析脚本用), 排除以免体积无谓膨胀
    excludes=['numpy', 'scipy', 'matplotlib', 'pandas'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PixivFavSearch',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
