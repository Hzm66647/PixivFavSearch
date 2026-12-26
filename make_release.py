#!/usr/bin/env python3
"""PixivFavSearch 一键出发布包: exe → 便携 zip → 安装包。

用法:
    python make_release.py                 # 只打包, 不动桌面
    python make_release.py --deploy        # 打完顺便覆盖桌面 exe
    python make_release.py --skip-build    # 已有 dist/PixivFavSearch.exe 时跳过重编

产物(都在 dist/):
    PixivFavSearch.exe                       单文件绿色版(日常自己用)
    PixivFavSearch-Portable-<ver>.zip        便携版(带 portable.flag, 数据跟着文件夹走)
    installer/PixivFavSearch-Setup-<ver>.exe 安装版(Inno Setup, 注册卸载入口)

为什么要有这个脚本:
    双轨发布 = 同一份 exe 的两个外壳, 但两边细节不一样(便携要 flag + 数据目录,
    安装版不能带 flag, 要注册卸载项)。手工做每次都会漏, 而且版本号要在三处对齐。
    这里版本号只从 pix_search_server.py 的 VERSION 读一次, 全流程共用。

Inno Setup 的 ISCC.exe 从哪来:
    不需要装。把官方安装包下下来, 7-Zip 不一定能解(Inno 6.7 的新压缩格式 7-Zip
    26.02 不认), 直接 /VERYSILENT /CURRENTUSER /DIR=<某处> 静默装到一个临时目录,
    之后 ISCC.exe 就在那里。见 docs/BUILD.md。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "dist")
SERVER = os.path.join(HERE, "pix_search_server.py")
DESKTOP_EXE = os.environ.get("USERPROFILE", "") + r"\Desktop\PixivFavSearch.exe"

# ISCC.exe 候选位置: 环境变量 > 便携解压目录 > 常规安装目录
ISCC_CANDIDATES = [
    os.environ.get("ISCC", ""),
    r"C:\temp\Hermes\innosetup\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
]


def read_version():
    with open(SERVER, encoding="utf-8") as f:
        m = re.search(r'^VERSION\s*=\s*"([^"]+)"', f.read(), re.M)
    if not m:
        sys.exit("读不到 pix_search_server.py 里的 VERSION")
    return m.group(1)


def run(cmd, cwd=None, timeout=900):
    print("  $ " + " ".join(str(c) for c in cmd))
    r = subprocess.run(cmd, cwd=cwd or HERE, timeout=timeout)
    if r.returncode != 0:
        sys.exit(f"命令失败 rc={r.returncode}: {cmd[0]}")


def find_iscc():
    for c in ISCC_CANDIDATES:
        if c and os.path.isfile(c):
            return c
    sys.exit("找不到 ISCC.exe。设置环境变量 ISCC=<路径>，或参考 docs/BUILD.md 装一份。")


def build_exe():
    print("\n[1/3] 构建 exe")
    run([sys.executable, "-m", "PyInstaller", "PixivFavSearch.spec",
         "--noconfirm", "--distpath", DIST, "--workpath", os.path.join(HERE, "build")])
    exe = os.path.join(DIST, "PixivFavSearch.exe")
    if not os.path.isfile(exe):
        sys.exit("构建后没有 dist/PixivFavSearch.exe")
    print(f"  -> {exe}  {os.path.getsize(exe)} B")


def build_portable(ver):
    print("\n[2/3] 组装便携版")
    stage_root = os.path.join(HERE, "build", "_portable")
    stage = os.path.join(stage_root, f"PixivFavSearch-{ver}")
    shutil.rmtree(stage_root, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    shutil.copy2(os.path.join(DIST, "PixivFavSearch.exe"), stage)
    for extra in ("README.md", "LICENSE"):
        p = os.path.join(HERE, extra)
        if os.path.isfile(p):
            shutil.copy2(p, stage)
    # 便携标记: 有它就把数据写程序目录(见 _resolve_app_data)
    open(os.path.join(stage, "portable.flag"), "w", encoding="utf-8").close()
    guide = os.path.join(HERE, "packaging", "快速开始.txt")
    if os.path.isfile(guide):
        shutil.copy2(guide, stage)
    out = os.path.join(DIST, f"PixivFavSearch-Portable-{ver}.zip")
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, _dirs, files in os.walk(stage):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.relpath(full, stage_root))
    print(f"  -> {out}  {os.path.getsize(out)} B")
    return out


def build_installer(ver):
    print("\n[3/3] 构建安装包")
    iscc = find_iscc()
    outdir = os.path.join(DIST, "installer")
    os.makedirs(outdir, exist_ok=True)
    # 版本号从命令行注入: installer.iss 里的 #define 只是兜底默认值。
    # 不传的话发版会一直沿用上次手改的旧版本号, 而且只在最后一步才暴露
    # (zip 是 1.6.9、安装包还是 1.6.8, 文件名不一致 → 直接报"没产出")。
    run([iscc, f"/DAppVer={ver}", "installer.iss"])
    out = os.path.join(outdir, f"PixivFavSearch-Setup-{ver}.exe")
    if not os.path.isfile(out):
        sys.exit(f"ISCC 结束但没有产出 {out}")
    print(f"  -> {out}  {os.path.getsize(out)} B")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deploy", action="store_true", help="构建后覆盖桌面 exe")
    ap.add_argument("--skip-build", action="store_true", help="跳过 PyInstaller")
    ap.add_argument("--portable", action="store_true", help="v1.22.17: 方案A内测不随发便携zip; 显式加 --portable 才打")
    args = ap.parse_args()

    ver = read_version()
    print(f"PixivFavSearch {ver}")
    print(f"  仓库: {HERE}")
    print(f"  输出: {DIST}")

    if args.skip_build:
        print("\n[1/3] 跳过构建(用现有 dist/PixivFavSearch.exe)")
        if not os.path.isfile(os.path.join(DIST, "PixivFavSearch.exe")):
            sys.exit("dist/PixivFavSearch.exe 不存在, 不能 --skip-build")
    else:
        build_exe()

    portable = build_portable(ver) if args.portable else None
    installer = build_installer(ver)

    if args.deploy:
        if os.path.isfile(DESKTOP_EXE):
            backup = os.path.join(HERE, "..", f"backup_PixivFavSearch_prev.exe")
            shutil.copy2(DESKTOP_EXE, backup)
            print(f"\n桌面旧版已备份 -> {os.path.abspath(backup)}")
        shutil.copy2(os.path.join(DIST, "PixivFavSearch.exe"), DESKTOP_EXE)
        print(f"已覆盖桌面 exe: {DESKTOP_EXE}")

    print("\n完成:")
    print(f"  绿色单文件  dist/PixivFavSearch.exe")
    print(("  便携版      " + os.path.basename(portable)) if portable else "  便携版      (方案A内测版不随发; 要打请加 --portable)")
    print(f"  安装版      {os.path.basename(installer)}")


if __name__ == "__main__":
    main()
