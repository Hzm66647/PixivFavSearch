#!/usr/bin/env python3
"""
PixivFavSearch Desktop — 增强版桌面主入口
新增: 显示/隐藏窗口切换、托盘气泡提示、草稿设置支持
"""
import os, sys, multiprocessing, threading, json, time
import atexit
import ctypes

if __name__ == "__main__":
    multiprocessing.freeze_support()

# 确保能 import 到同级模块
_BASE = os.path.dirname(os.path.abspath(__file__))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

# Single instance check
_MUTEX_NAME = "PixivFavSearch_SingleInstance"
_SHOW_EVENT = "PixivFavSearch_ShowWindow"

_mutex = ctypes.windll.kernel32.CreateMutexW(None, 1, _MUTEX_NAME)
if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
    # 已有实例在跑 —— 双击图标应该把它的窗口叫回来。
    # 以前这里直接 exit, 用户点了图标毫无反应, 以为程序坏了。
    try:
        _k = ctypes.WinDLL("kernel32", use_last_error=True)
        _k.OpenEventW.restype = ctypes.c_void_p
        _k.SetEvent.argtypes = [ctypes.c_void_p]
        _k.CloseHandle.argtypes = [ctypes.c_void_p]
        _h = _k.OpenEventW(0x0002, False, _SHOW_EVENT)   # EVENT_MODIFY_STATE
        if _h:
            _k.SetEvent(_h)
            _k.CloseHandle(_h)
            print("PixivFavSearch 已在运行 · 已请求显示主窗口")
        else:
            print("PixivFavSearch is already running!")
    except Exception:
        print("PixivFavSearch is already running!")
    sys.exit(0)

import webview
import webbrowser
from PIL import Image, ImageDraw, ImageFont
from pystray import Icon, Menu, MenuItem

import pix_search_server as server

# 开机自启时用的静默模式: 注册表里登记的是 "<exe>" --tray。
# 有它就不自动弹窗口, 只起服务 + 托盘图标 —— 开机就跑出个窗口是最招人烦的。
# 首次运行仍然弹(要登录 Pixiv, 静默了用户根本不知道程序起来了)。
_TRAY_MODE = any(a.lower() in ("--tray", "-tray", "/tray") for a in sys.argv[1:])

# 监听地址: 默认全网卡(手机要能连)。只想本机用就设 PIX_BIND=127.0.0.1。
_BIND_HOST = os.environ.get("PIX_BIND", "0.0.0.0")
import pixiv_export as exporter
import gui_worker

# 全局状态
_webview_proc = None
_webview_visible = False
_tray_icon = None

# 配置文件路径
def _get_config_path():
    """获取配置文件路径（优先本地，否则程序目录）"""
    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    config_dir = os.path.join(app_data, "PixivFavSearch")
    os.makedirs(config_dir, exist_ok=True)
    return os.path.join(config_dir, "config.json")

# 草稿设置
_draft_settings = {}

def _load_draft():
    """加载草稿设置"""
    global _draft_settings
    config_path = _get_config_path()
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                _draft_settings = json.load(f)
        except:
            _draft_settings = {}

def _save_draft():
    """保存草稿设置"""
    config_path = _get_config_path()
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(_draft_settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"保存草稿失败: {e}")

# 首次使用检测
def _cookies_exist():
    return os.path.exists(exporter.COOKIE_FILE)

def _app_data_dir():
    """与 pix_search_server._resolve_app_data 同一规则: 便携版数据跟程序目录走。"""
    import os as _os
    _ov = (_os.environ.get("PFS_APP_DATA") or "").strip()   # v1.22.17: 测试隔离数据目录
    if _ov:
        return _ov
    try:
        base = _os.path.dirname(_os.path.abspath(sys.argv[0]))
    except Exception:
        base = ""
    if base and _os.path.isdir(base):
        if _os.path.isfile(_os.path.join(base, "portable.flag")):
            return _os.path.join(base, "PixivFavSearchData")
        if getattr(sys, "frozen", False) and _os.path.isdir(_os.path.join(base, "PixivFavSearchData")):
            return _os.path.join(base, "PixivFavSearchData")
    return _os.path.join(_os.environ.get("LOCALAPPDATA", _os.path.expanduser("~")), "PixivFavSearch")


def _is_first_run():
    # 用户点过"跳过"则不再弹引导页(直到有 cookie)
    import os as _os
    _skip = _os.path.join(_app_data_dir(), ".skip_first_run")
    if _os.path.exists(_skip):
        return False
    return not _cookies_exist()

# ----------------------------------------------------------------------
# GUI 子进程
# ----------------------------------------------------------------------
_ext_win_procs = []  # 外部链接窗口(pixiv 作品页等), 关掉即回主应用

def open_external_window(url):
    """在独立 WebView2 窗口打开外部链接(备选模式)。
    供 pix_search_server 的 /api/open-work(mode=inner) 调用 ——
    应用内窗口, 关掉即回主应用。"""
    try:
        p = multiprocessing.Process(target=gui_worker.start, args=(url, url.split("/")[2][:40]), daemon=True)
        p.start()
        _ext_win_procs.append(p)
        # 清理已退出的
        for q in list(_ext_win_procs):
            if not q.is_alive():
                _ext_win_procs.remove(q)
        return True
    except Exception:
        return False

def _start_login_window():
    """拉起 WebView2 登录窗口(独立进程, 带 CDP 9223 环境)。
    供 /api/first-run/launch-login 调用 —— 纯服务器模式直接调
    gui_worker 会没有 9223 环境, cookie 抓不到。"""
    try:
        p = multiprocessing.Process(target=gui_worker.start_login, daemon=True)
        p.start()
        _ext_win_procs.append(p)
        return True
    except Exception:
        return False

def open_in_browser(url):
    """用系统默认浏览器打开链接(默认模式)。
    跳转后弹托盘气泡提示 —— 用户在浏览器里看完,
    点一下托盘图标(或气泡)即回主应用窗口。"""
    try:
        webbrowser.open(url)
        # 气泡提示: 点击托盘图标回主窗口
        try:
            if _tray_icon is not None:
                _tray_icon.notify("已在浏览器打开 · 点托盘图标返回主界面", "PixivFavSearch")
        except Exception:
            pass
        return True
    except Exception:
        return False

def _start_webview(url=None):
    """启动 WebView2 窗口"""
    global _webview_proc
    if _webview_proc is not None and _webview_proc.is_alive():
        return
    port = server.PORT
    if url is None:
        if _is_first_run():
            url = f"http://127.0.0.1:{port}/first-run"
        else:
            url = f"http://127.0.0.1:{port}/"
    _reset_win_cmd()          # 清掉上次残留的命令, 免得子进程一开机就执行
    _webview_proc = multiprocessing.Process(target=gui_worker.start, args=(url,), daemon=True)
    _webview_proc.start()

def _stop_webview():
    """强杀 WebView2 子进程 —— 只在"退出程序"时用。

    日常"隐藏窗口"绝不能走这里: terminate() 不给 WebView2 机会释放
    User Data Dir 的锁, 下次 create_window 会直接失败, 表现为
    "点了显示窗口但什么都没有"。隐藏请用 _hide_window()。
    """
    global _webview_proc
    if _webview_proc is not None and _webview_proc.is_alive():
        _webview_proc.terminate()
        _webview_proc.join(timeout=3)


def _stop_webview_graceful(wait_s=6.0):
    """重开窗口前的收尾: 先发 close 让 WebView2 自己放锁, 超时才强杀。

    terminate() 不给 WebView2 释放 User Data Dir 的机会, 下一次 create_window
    会失败 —— 这就是"重开一次比一次难"的来源。所以重开前优先走 close 命令。
    """
    alive, _v = _read_win_state()
    if alive:
        _send_win_cmd("close")
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if not _read_win_state()[0]:
                _log_state("closed", "窗口进程已优雅退出")
                break
            time.sleep(0.2)
    _stop_webview()
    time.sleep(0.3)


# 窗口命令 / 状态文件协议
#
# 窗口在子进程(gui_worker)里。跨进程去"找窗口句柄"实测不可靠:
#   - PyInstaller onefile 下窗口属于 bootloader 的孙进程, 按 pid 找不到;
#   - 按 exe 名兜底又会撞上残留实例的隐藏窗口, 拿到的 hwnd 永远不可见。
# 所以只交换两个小文件: 主进程写命令(show/hide/close), 子进程执行并回报
# 心跳时间戳 + 当前可见性。子进程知道自己有哪个窗口, 这是唯一稳的做法。
# ----------------------------------------------------------------------
_APP_DIR = _app_data_dir()
_WIN_CMD = os.path.join(_APP_DIR, "win_cmd.txt")
_WIN_STATE = os.path.join(_APP_DIR, "win_state.txt")
_STATE_LOG = os.path.join(_APP_DIR, "window_state.log")
_cmd_seq = 0


def _send_win_cmd(cmd):
    """给窗口进程下命令: show / hide / close。

    seq 必须**跨进程递增**, 不能用本进程的计数器。踩过的坑:
    双击图标启动的第二个实例也会写这个文件, 而它自己的计数器从 1 开始;
    窗口进程的 last_seq 早就被第一个实例推到十几, 于是 "1 show" 被当成旧命令
    直接丢弃 —— 表现就是"点了显示窗口, 日志里连 worker show 都没出现,
    窗口再也不弹出来"。现在改成取文件里现值 + 1, 并与毫秒时间戳取大,
    谁来写都只会更大。
    """
    global _cmd_seq
    try:
        os.makedirs(_APP_DIR, exist_ok=True)
        cur = 0
        try:
            parts = open(_WIN_CMD, encoding="utf-8").read().split()
            if parts:
                cur = int(parts[0])
        except Exception:
            cur = 0
        _cmd_seq = max(cur + 1, int(time.time() * 1000))
        with open(_WIN_CMD, "w", encoding="utf-8") as f:
            f.write("%d %s\n" % (_cmd_seq, cmd))
        return True
    except Exception:
        return False


def _reset_win_cmd():
    """新拉起窗口进程前清掉旧命令, 免得子进程一开机就执行上次残留的命令。"""
    global _cmd_seq
    _cmd_seq = 0
    try:
        os.makedirs(_APP_DIR, exist_ok=True)
        with open(_WIN_CMD, "w", encoding="utf-8") as f:
            f.write("0 start\n")
    except Exception:
        pass


def _read_win_state_raw():
    """原始 (心跳时间戳, 是否可见), 不做新鲜度判断。

    时间戳两种格式都认: 毫秒(新) 与秒(老)。新版本 gui_worker 写毫秒 ——
    写整秒会让 0.5s 的心跳在 2.5s 容差下只剩 1.5s 余量, 系统一卡就假死。
    """
    try:
        parts = open(_WIN_STATE, encoding="utf-8").read().split()
        ts = float(parts[0])
        if ts > 1e11:              # 毫秒
            ts /= 1000.0
        return ts, (len(parts) > 1 and parts[1] == "1")
    except Exception:
        return 0.0, False


def _read_win_state():
    """(alive, visible)。

    心跳停止 = 窗口进程已退出, 这时**必须把 visible 也判成 False** ——
    否则文件里最后写的 "1" 会一直骗主进程说"窗口还在", 托盘菜单就停在
    "隐藏窗口" 上, 用户点一下反而把它藏起来, 要点两次(这就是原 bug)。

    容差从 2.5s 放到 4s: 心跳 0.5s 一次, 4s = 连续 8 拍没写才算死。以前
    2.5s 太紧 —— 实测日志里反复出现 "state visible=False alive=False"
    然后下一秒又是 alive=True, 那就是假死。窗口进程到底还在不在, 看
    _proc_alive() 才准(进程句柄在自己手里)。
    """
    ts, vis = _read_win_state_raw()
    if time.time() - ts >= 4.0:
        return False, False
    return True, vis


def _proc_alive():
    """窗口子进程是否还活着(看进程, 不看心跳文件)。

    心跳只说明"轮询线程最近写过字": 命令循环被 Invoke 卡住时心跳会停,
    但进程照样活着 —— 旧逻辑凭心跳判死就走到"重开", 用户看到的就是窗口
    关了又开。进程是我们自己拉起来的, is_alive() 才是可信判据。
    """
    try:
        return _webview_proc is not None and _webview_proc.is_alive()
    except Exception:
        return False


def _log_state(tag, extra=""):
    try:
        os.makedirs(_APP_DIR, exist_ok=True)
        with open(_STATE_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), tag, extra))
    except Exception:
        pass


def _make_show_event():
    """创建"显示窗口"信号事件(自动复位), 供第二次启动的实例触发。"""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateEventW.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.WaitForSingleObject.restype = ctypes.c_uint32
        return k, k.CreateEventW(None, False, False, _SHOW_EVENT)
    except Exception:
        return None, None


def _watch_show_event(k, h):
    while True:
        try:
            if k.WaitForSingleObject(h, 500) == 0:      # WAIT_OBJECT_0
                _log_state("show-request", "第二个实例要求显示窗口")
                _show_window()
        except Exception:
            time.sleep(1)


def _ensure_server(wait_s=6.0):
    """确认 HTTP 服务在听, 没在听就重新拉起来。

    为什么必须有这一步: 托盘主循环可能还活着, 但服务已经停了(退出流程中途
    失败、异常、或上次 exit 没退干净)。这时点"显示窗口"会弹出一个指向死端口
    的窗口 —— 用户看到的就是"127.0.0.1 拒绝连接"。
    """
    import socket

    def _alive():
        sk = socket.socket()
        sk.settimeout(0.5)
        try:
            sk.connect(("127.0.0.1", server.PORT))
            return True
        except Exception:
            return False
        finally:
            try:
                sk.close()
            except Exception:
                pass

    if _alive():
        return True
    _log_state("server-down", "端口 %s 没人听, 重开" % server.PORT)
    try:
        server.start_server(host=_BIND_HOST)
    except Exception as e:
        _log_state("server-restart-error", repr(e)[:80])
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if _alive():
            _log_state("server-restarted", "端口 %s" % server.PORT)
            return True
        time.sleep(0.2)
    _log_state("server-restart-failed", "仍无人监听")
    return False


def _hide_window():
    """隐藏窗口, 保留进程 —— 下次点显示是秒开, 不用重新加载页面。"""
    global _webview_visible
    if not _send_win_cmd("hide"):
        return False
    for _ in range(20):
        alive, vis = _read_win_state()
        if alive and not vis:
            _webview_visible = False
            _update_menu()
            _log_state("hidden")
            return True
        time.sleep(0.15)
    _log_state("hide-skip", "窗口没响应 hide")
    return False


def _show_window(wait_s=25.0):
    """显示并前置窗口; 没有窗口进程就拉一个新的。返回是否真的显示出来了。"""
    global _webview_visible

    _ensure_server()          # 服务死了就别去开窗口, 否则页面必然"拒绝连接"

    def _ok(tag):
        _webview_visible = True
        _update_menu()
        _log_state("shown", tag)
        return True

    for _round in range(3):
        alive, vis = _read_win_state()
        # 心跳没跟上但进程还在: 按"活着但隐藏"处理。以前这里只看心跳,
        # 一次假死就直接跳到重开(用户看到窗口关了又开)。
        if not alive and _proc_alive():
            alive, vis = True, False
        if alive and vis:
            # 心跳还新鲜不等于真的活着: 用户刚点 X 时文件里还留着 2s 内的旧
            # "可见"。所以必须看到心跳**前进**才算活着, 否则按已退出处理。
            _send_win_cmd("show")            # 顺手前置
            t0, _ = _read_win_state_raw()
            time.sleep(0.7)
            t1, v1 = _read_win_state_raw()
            if t1 > t0 and v1:
                return _ok("already")
            continue                          # 心跳没动 -> 其实已经死了, 走重开

        if alive:                             # 进程在但被隐藏
            # 叫窗口出来这件事必须"温和": 失败就再来一次, 别立刻重开。
            # 重开 = 用户看到窗口关了又开(实测每次关窗再点托盘都是这个)。
            # 真正的根因在 gui_worker 那边(ShowWindow 硬来把框架状态弄乱), 已修;
            # 这里再给一次机会, 只有两次都没反应才认为进程死了。
            _send_win_cmd("show")
            for _try in range(2):
                deadline = time.time() + (5.0 if _try == 0 else 2.5)
                while time.time() < deadline:
                    a, v = _read_win_state()
                    if v:
                        return _ok("existing" if _try == 0 else "existing-retry")
                    # 只有"心跳停了并且进程真的没了"才算死。心跳假死(系统卡顿)
                    # 不该中断等待 —— 中断的后果就是白等 5s 然后去重开。
                    if not a and not _proc_alive():
                        break
                    time.sleep(0.15)
                if _try == 0:
                    _log_state("show-retry", "第一次没叫出来, 再来一次")
                    _send_win_cmd("show")
            # 叫不出来就别再干等 —— 以前这里是 continue, 三轮各等 6s 之后直接
            # 报"重试后仍未显示", 用户看到的就是"永远打不开"。现在往下走重开流程。
            _log_state("show-noeffect", "两次叫不出来, 准备重开")

        # 没有窗口进程 / 叫不出来 -> 拉一个新的
        # 必须**每次都先清**: _start_webview 见到 _webview_proc.is_alive() 会
        # 直接 return, 残留的僵进程会让 spawn 什么都不做, 白等一整轮。
        _stop_webview_graceful()
        time.sleep(0.4)
        port = server.PORT
        url = f"http://127.0.0.1:{port}/" if _cookies_exist() else f"http://127.0.0.1:{port}/first-run"
        _log_state("spawn", url + (" (retry)" if _round else ""))
        _start_webview(url)
        # 单次只等 12s: 正常 3-5s 就出来了。死等的价值不如重开一把。
        deadline = time.time() + min(wait_s, 12.0)
        while time.time() < deadline:
            a, v = _read_win_state()
            if a and v:
                return _ok("spawned" if not _round else "spawned-retry")
            time.sleep(0.3)
        _log_state("show-failed", "本轮 12s 内没起来, 准备重试")

    _webview_visible = False
    _update_menu()
    _log_state("show-failed", "重试后仍未显示")
    return False


def _watch_window_state():
    """跟着窗口进程的心跳刷新托盘菜单。

    必须主动刷: pystray 在 Windows 下不会每次右键都重建菜单, 只在
    update_menu() 时重建。不刷的话用户点了 X, 菜单里还写着"隐藏窗口",
    点一下反而把状态翻成"显示窗口", 要点两次才回到主界面 —— 就是原来的 bug。
    """
    global _webview_visible
    while True:
        time.sleep(1.0)
        try:
            alive, vis = _read_win_state()
        except Exception:
            continue
        if vis != _webview_visible:
            _webview_visible = vis
            _update_menu()
            _log_state("state", "visible=%s alive=%s" % (vis, alive))

# ----------------------------------------------------------------------
# 托盘回调
# ----------------------------------------------------------------------
def _on_show_main(icon=None, item=None):
    """托盘左键单击: 把主窗口叫到前面来(已隐藏就还原, 已关掉就重开)。"""
    _show_window()

def _on_hide_main(icon=None, item=None):
    """菜单「隐藏窗口」。和「显示窗口」分开, 这样误触第一项也不会把窗口关掉。"""
    _hide_window()

def _on_toggle(icon=None, item=None):
    """旧的一键翻转。菜单已改成一显示一隐藏两项, 这里只留作内部/脚本调用。"""
    alive, vis = _read_win_state()
    if alive and vis:
        _hide_window()
    else:
        _show_window()

def _on_export(icon, item):
    """导出收藏。

    必须走 server.start_import() 统一入口, 不能直接调 exporter.main():
    直接调会绕过 _import_state(前端一直显示"导入中…")、
    绕过 _IMPORT_PROG 进度回调(看不到进度)、
    绕过 reload_pixiv_if_changed()(导入完新作品不刷新)。
    """
    def run():
        try:
            if not server.start_import():
                if _tray_icon:
                    _tray_icon.notify("已有导入在进行中", "PixivFavSearch")
                return
            # 等待导入线程结束(轮询状态), 再根据结果提示
            import time as _t
            for _ in range(1800):          # 最多等 30 分钟
                _t.sleep(1)
                st = server.import_status()
                if not st.get("running"):
                    break
            else:
                if _tray_icon:
                    _tray_icon.notify("导入超时, 请查看日志", "PixivFavSearch")
                return
            st = server.import_status()
            if st.get("code") == 0:
                _n = st.get("new_count", -1)
                _tail = f"新增 {_n} 条" if _n > 0 else ("没有新收藏" if _n == 0 else "已更新")
                if _tray_icon:
                    _tray_icon.notify(f"导入完成！共 {st.get('count', 0)} 幅 · {_tail}", "PixivFavSearch")
            else:
                if _tray_icon:
                    _tray_icon.notify(f"导入失败: {st.get('msg', '请检查日志')}", "PixivFavSearch")
        except Exception as e:
            if _tray_icon:
                _tray_icon.notify(f"导出失败: {e}", "PixivFavSearch")
    t = threading.Thread(target=run, daemon=True)
    t.start()

def _on_settings(icon, item):
    """打开设置: 先把窗口叫出来, 再让它跳到 #settings。"""
    _show_window()
    try:
        import websocket as _ws
        import urllib.request as _ur
        tabs = json.loads(_ur.urlopen("http://127.0.0.1:9223/json", timeout=2).read())
        page = next((t for t in tabs if t.get("type") == "page"), None)
        if page:
            c = _ws.create_connection(page["webSocketDebuggerUrl"], timeout=3,
                                      suppress_origin=True, http_no_proxy=["*"])
            c.send(json.dumps({"id": 1, "method": "Page.navigate",
                               "params": {"url": f"http://127.0.0.1:{server.PORT}/#settings"}}))
            c.close()
    except Exception:
        pass

def _on_exit(icon, item):
    """退出程序。

    先发 WM_CLOSE 让 WebView2 自己收尾, 再兜底 terminate —— 上来就强杀
    会留下 User Data Dir 的锁, 下次开机创建窗口直接失败。
    """
    global _webview_proc
    _send_win_cmd("close")            # 让 WebView2 自己收尾, 别直接 terminate
    deadline = time.time() + 6
    while time.time() < deadline:
        alive, _ = _read_win_state()
        if not alive:
            break
        time.sleep(0.2)
    _stop_webview()
    _log_state("exit")
    try:
        server.stop_server()
    except Exception:
        pass
    try:
        icon.stop()
    except Exception:
        pass
    # icon.stop() 在部分情况下只是"请求"停止, 不保证主循环真的退出。不强制
    # 结束的话会留下一个"托盘还在、服务已死"的僵尸进程 —— 点显示就是一个
    # 连不上端口的窗口(127.0.0.1 拒绝连接)。所以这里必须 os._exit。
    os._exit(0)

def _update_menu():
    """更新托盘菜单（动态切换显示/隐藏）

    pystray 在 Windows 下不会每次右键重建菜单, 所以状态一变就要主动调
    这里 —— 由 _watch_window_state 线程负责。
    """
    global _tray_icon, _webview_visible
    if _tray_icon is None:
        return
    try:
        # 第一项只负责"显示", 不做翻转。翻转让菜单在左键单击后被误触:
        # 单击图标 -> default_action 显示窗口 -> 菜单弹在光标下 -> 松手落到
        # 第一项 -> 此刻窗口已可见 -> 翻转成 hide, 用户看到窗口闪一下就没了。
        # 拆成两个各管一件事的项, 误触第一项最多是"再显示一次", 无副作用。
        _tray_icon.menu = Menu(
            MenuItem("显示窗口", _on_show_main),
            MenuItem("隐藏窗口", _on_hide_main),
            MenuItem("导入/更新收藏", _on_export),
            MenuItem("设置", _on_settings),
            Menu.SEPARATOR,
            MenuItem("退出", _on_exit),
        )
    except Exception:
        pass

# ----------------------------------------------------------------------
# 托盘图标
# ----------------------------------------------------------------------
def _make_tray_image():
    """生成圆角正方形紫色渐变 P 图标"""
    try:
        s = 64
        r = int(s * 0.22)
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for y in range(s):
            t = y / (s - 1)
            red = int(199 + (105 - 199) * t)
            grn = int(125 + (45 - 125) * t)
            blu = int(255 + (150 - 255) * t)
            for x in range(s):
                in_corner = False
                for cx, cy in [(r, r), (s-1-r, r), (r, s-1-r), (s-1-r, s-1-r)]:
                    if abs(x-cx) < r and abs(y-cy) < r:
                        if (x-cx)**2 + (y-cy)**2 > r**2:
                            in_corner = True
                            break
                if not in_corner:
                    d.point((x, y), fill=(red, grn, blu, 255))
        try:
            font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 38)
        except Exception:
            font = ImageFont.load_default()
        bbox = d.textbbox((0, 0), "P", font=font)
        tw, th = bbox[2]-bbox[0], bbox[3]-bbox[1]
        px = (s - tw) / 2 - bbox[0]
        py = (s - th) / 2 - bbox[1] + 2
        d.text((px, py), "P", fill=(255, 255, 255, 255), font=font)
        return img
    except Exception:
        return Image.new("RGBA", (64, 64), (199, 125, 255, 255))

# ----------------------------------------------------------------------
# 主函数
# ----------------------------------------------------------------------
def main():
    global _tray_icon
    
    # ---- 全新机器环境自检(首跑无数据时) ----
    # WebView2 Runtime 缺失 → 弹窗引导安装; 其余环境问题记日志不拦启动
    try:
        import check_deps
        if _is_first_run():
            ok_wv, ver = check_deps.check_webview2()
            if not ok_wv:
                check_deps.install_webview2()   # 弹窗引导, 用户装完重启 exe
                return                          # 没 WebView2 开窗必失败, 直接退出
            if not check_deps.check_windows():
                print("[WARN] Windows 版本过低(需 Win10 1809+), 部分功能可能异常", flush=True)
            if not check_deps.check_proxy():
                print("[WARN] 未检测到系统代理, pixiv 访问可能失败(建议开启 v2rayN/Clash)", flush=True)
            print(f"[OK] 环境自检通过: WebView2 {ver}", flush=True)
    except Exception as e:
        print(f"[WARN] 环境自检异常(不拦截启动): {e}", flush=True)
    
    # 加载配置
    _load_draft()
    
    # 注册链接打开回调(openWork 跳 pixiv 用, 避免 exe 里循环 import)
    try:
        server.register_open_window_callback(open_external_window)   # inner 模式
        server.register_browser_callback(open_in_browser)             # browser 模式(默认)
        server.register_login_callback(_start_login_window)           # 首跑登录窗口
        # 标记桌面模式: 前端据此避开 WebView2 里 window.open 空窗口
        # 触发的"获取打开此'about'链接的应用"系统对话框。
        server.set_desktop_mode(True)
    except Exception:
        pass

    # 启动 HTTP 服务
    # 必须绑 0.0.0.0, 不能只绑 127.0.0.1 —— 只绑回环的话, 手机/平板/另一台电脑
    # 连这个端口会直接被系统拒绝(TCP RST), 设置页里的"手机连接"二维码永远连不上。
    # 安全性由下面的几道闸把关(见 pix_search_server.H):
    #   * 只放行本机回环 + 私有网段来源; 公网 IP 一律拒
    #   * 非本机请求必须带访问密钥(secret.json 里随机生成那个), 或用带密钥访问后种下的 Cookie
    #   * Cookie 绑定首次种下时的来源 IP, 换 IP 重放直接拒
    #   * Host 头只认回环名与私有 IP 字面量(挡 DNS rebinding)
    #   * /api/ 与 /thumb/ 分别限速
    server.start_server(host=_BIND_HOST)
    port = server.PORT
    print(f"[OK] 服务已启动: http://127.0.0.1:{port}/", flush=True)
    print(f"[INFO] 首次使用: {_is_first_run()}", flush=True)
    
    # 开机自启登记的自纠正: 用户把 exe 挪了位置的话, 这里把注册表改回当前路径,
    # 否则下次开机静默失效而界面还显示"已开启"(无从发现)。
    try:
        _as = server._autostart_selfcheck()
        if _as:
            print("[autostart] 状态: 登记=%s 生效=%s 路径过时=%s"
                  % (_as.get("registered"), _as.get("enabled"), _as.get("stale")), flush=True)
    except Exception as e:
        print("[autostart] 自检跳过: %r" % (e,), flush=True)

    # 自动打开主界面。--tray 时不弹(首次运行例外, 否则用户不知道该登录)
    if (not _TRAY_MODE) or _is_first_run():
        _start_webview()
    else:
        print("[OK] 静默启动(--tray): 只起服务与托盘, 不弹窗口", flush=True)

    # 托盘图标
    _tray_icon = Icon("pixivfavsearch", _make_tray_image(), "PixivFavSearch", Menu(
        MenuItem("显示窗口", _on_show_main),
        MenuItem("隐藏窗口", _on_hide_main),
        MenuItem("导入/更新收藏", _on_export),
        MenuItem("设置", _on_settings),
        Menu.SEPARATOR,
        MenuItem("退出", _on_exit),
    ), default_action=_on_show_main)

    # 让托盘菜单跟着真实窗口状态走(用户点 X 关掉后要变回"显示窗口")
    threading.Thread(target=_watch_window_state, daemon=True).start()

    # 第二次启动 exe 时把窗口叫回来(以前是静默退出, 看着像没反应)
    _k32, _evt = _make_show_event()
    if _evt:
        threading.Thread(target=_watch_show_event, args=(_k32, _evt), daemon=True).start()

    _log_state("start", "port=%s visible=%s" % (port, _webview_visible))

    # 托盘主循环
    _tray_icon.run()

if __name__ == "__main__":
    main()
