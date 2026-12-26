#!/usr/bin/env python3
"""GUI subprocess entry point — WebView2 with cookie persistence

同时负责窗口的显示/隐藏控制:
  主进程写 win_cmd.txt (seq + show/hide/close), 本进程轮询执行;
  本进程每 0.5s 写 win_state.txt (心跳时间戳 + 是否可见)。

为什么要在本进程里控制窗口, 而不是让主进程去找窗口句柄:
  - PyInstaller onefile 下窗口属于 bootloader 的孙进程, 主进程按 pid 找不到;
  - 按 exe 名兜底又会撞上别人残留的隐藏窗口;
  - 只有窗口所在进程自己知道自己有哪个窗口, 这是唯一稳的做法。
"""
import os
import ctypes
import multiprocessing

# WebView2 remote debugging port
local_appdata = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
webview2_data = os.path.join(local_appdata, "PixivFavSearch", "WebView2Data")
os.makedirs(webview2_data, exist_ok=True)

# Cookie persistence: ensure User Data Dir is properly set
# This allows WebView2 to save cookies across sessions
os.environ['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = (
    '--remote-debugging-port=9223 '
    '--remote-allow-origins=* '
    f'--user-data-dir="{webview2_data}"'
    '--disable-features=msSmartScreenProtection '  # Avoid SmartScreen blocking
)

import webview

_WIN_W, _WIN_H = 1180, 800

# First-run login URL — used when no cookies detected
PIXIV_LOGIN_URL = "https://www.pixiv.net/login.php"

_APP_DIR = os.path.join(local_appdata, "PixivFavSearch")
CMD_FILE = os.path.join(_APP_DIR, "win_cmd.txt")
STATE_FILE = os.path.join(_APP_DIR, "win_state.txt")

# 点 X 默认是"收进托盘", 不是退出 —— 窗口进程留着, 下次点显示是秒开。
# 只有主进程发 close 命令(托盘"退出")时才允许真的关闭。
_allow_close = False


# ---------------------------------------------------------------- 窗口自控
# 找窗口这一步必须是**准**的, 否则后面全白搭。
#
# 血泪根因(2026-11-28 实测): 同一个进程里 pywebview 的窗口不是唯一的可见窗口。
# .NET/WinForms 会额外创建这些:
#     .NET-BroadcastEventWindow.4.0.0.0.xxxx  ← 可 见, 但 rect 是 0x0!
#     GDI+ Hook Window Class                    ← 1x1
#     MSCTFIME UI / Default IME                 ← 有 owner, 是输入法窗口
#     WindowsForms10.Window...SystemTrayIcon    ← 托盘实现
# 以前的排序是先看"可见"再看标题长度 —— 那个 0x0 的 BroadcastEventWindow
# 既可见、名字又长(43 字符 > "PixivFavSearch" 的 13), 于是排第一。
# 结果:
#   * show 作用在 0x0 的窗口上 → 真窗口一动不动, 用户看到"点了没反应";
#   * 心跳把它的可见性当主窗口回报 → 状态文件永远写 1 →
#     主进程以为显示成功了(日志 "shown existing"), 托盘菜单也停在"隐藏窗口";
#   * 用户 Alt+Tab 能看见窗口, 桌面上就是不弹出来。
# 所以判据改成"面积 + 类名黑名单", 不看标题长度。

_JUNK_CLS = (
    ".NET-BroadcastEventWindow",
    "GDI+ Hook Window Class",
    "MSCTFIME UI",
    "IME",
    "PyInstallerOnefileHiddenWindow",
    "SystemTrayIcon",
)

_hwnd_cache = 0


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint), ("showCmd", ctypes.c_uint),
                ("ptMinPosition", ctypes.c_long * 2), ("ptMaxPosition", ctypes.c_long * 2),
                ("rcNormalPosition", _RECT)]


def _u32():
    import ctypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    u.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    u.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    u.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u.IsWindowVisible.argtypes = [ctypes.c_void_p]
    u.IsIconic.argtypes = [ctypes.c_void_p]
    u.IsWindow.argtypes = [ctypes.c_void_p]
    u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
    u.GetWindowPlacement.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WINDOWPLACEMENT)]
    u.AttachThreadInput.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_bool]
    return u


def _window_info(h, u):
    """(面积, 类名, 是否可见, 是否最小化)。拿不到就当面积 0。"""
    import ctypes
    cls = ctypes.create_unicode_buffer(256)
    try:
        u.GetClassNameW(h, cls, 256)
    except Exception:
        pass
    try:
        vis = bool(u.IsWindowVisible(h))
    except Exception:
        vis = False
    mini = False
    try:
        mini = bool(u.IsIconic(h))
    except Exception:
        pass

    r = _RECT()
    area = 0
    try:
        if u.GetWindowRect(h, ctypes.byref(r)):
            area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
    except Exception:
        pass

    # 最小化时 GetWindowRect 只剩标题栏那点面积(实测 149x30), 拿它判"这是不是主窗口"
    # 会把真窗口当垃圾剔掉 —— 上一次就是这样: 窗口最小化后 show 命令报"没有主窗口",
    # 15s 后 worker 自杀, 只能整个重开。所以最小化时改用 rcNormalPosition。
    if mini or area <= 10000:
        wp = _WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
        try:
            if u.GetWindowPlacement(h, ctypes.byref(wp)):
                nr = wp.rcNormalPosition
                na = max(0, nr.right - nr.left) * max(0, nr.bottom - nr.top)
                if na > area:
                    area = na
        except Exception:
            pass
    return area, (cls.value or ""), vis, mini


def _own_hwnd(force=False):
    """本进程真正的主窗口句柄(0 = 还没有)。

    判据顺序: 类名黑名单 → 面积 > 10000 → 面积大的优先 → 可见的优先。
    找到后缓存, 每次用 IsWindow 校验; 这样心跳轮询(0.5s)不用每轮枚举 500+
    个窗口, 也避免枚举到一半窗口被重建时来回抖。
    """
    global _hwnd_cache
    import ctypes
    u = _u32()
    mine = os.getpid()

    if not force and _hwnd_cache:
        try:
            if u.IsWindow(_hwnd_cache):
                owner = u.GetWindow(_hwnd_cache, 4)
                pid = ctypes.c_ulong(0)
                u.GetWindowThreadProcessId(_hwnd_cache, ctypes.byref(pid))
                area, cls, _v, _m = _window_info(_hwnd_cache, u)
                if not owner and pid.value == mine and area > 10000 and not cls.startswith(_JUNK_CLS):
                    return _hwnd_cache
        except Exception:
            pass
        _hwnd_cache = 0

    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lp):
        pid = ctypes.c_ulong(0)
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != mine:
            return True
        if u.GetWindow(hwnd, 4):        # GW_OWNER -> 对话框 / 输入法 / 托盘附属窗口
            return True
        if u.GetWindowTextLengthW(hwnd) <= 0:
            return True
        try:
            area, cls, vis, mini = _window_info(hwnd, u)
        except Exception:
            return True                 # 单个窗口读失败不影响整轮枚举
        if area <= 10000:               # 0x0 / 1x1 的广播窗口、钩子窗口
            return True
        if cls.startswith(_JUNK_CLS):
            return True
        found.append((area, 1 if vis else 0, hwnd, cls, mini))
        return True

    try:
        u.EnumWindows(cb, None)
    except Exception:
        return 0
    if not found:
        return 0
    found.sort(key=lambda x: (-x[0], -x[1]))
    _hwnd_cache = found[0][2]
    _wlog("pick hwnd=%s cls=%s area=%s cand=%d" % (found[0][2], found[0][3][:34], found[0][0], len(found)))
    return _hwnd_cache


def _wlog(tag):
    """窗口侧的取证日志。窗口类 bug 没日志只能靠猜。"""
    try:
        with open(os.path.join(_APP_DIR, "window_state.log"), "a", encoding="utf-8") as f:
            import time as _t
            f.write("%s worker %s\n" % (_t.strftime("%Y-%m-%d %H:%M:%S"), tag))
    except Exception:
        pass


# pywebview 的窗口对象。必须留一份引用: show/hide 要走它自己的方法，
# 直接 ShowWindow(SW_HIDE/SW_SHOW) 会让 WinForms 的 Visible 状态和实际不符 ——
# 之后 show 会被框架自己顶回去，用户看到的就是"点了显示，窗口弹不出来，
# 得等它把自己杀掉重开一次"。
_win = None


def _apply(cmd):
    """执行 show / hide / close。返回 True 表示命令真的作用到了主窗口。"""
    global _allow_close, _win
    import ctypes
    u = _u32()
    u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    u.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    u.BringWindowToTop.argtypes = [ctypes.c_void_p]
    u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    try:
        u.SwitchToThisWindow.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    except Exception:
        pass

    h = _own_hwnd()
    if not h:
        _wlog("cmd=%s 但没有主窗口" % cmd)
        return False

    if cmd == "hide":
        try:
            if _win is not None:
                _win.hide()
            else:
                u.ShowWindow(h, 0)              # SW_HIDE, 进程留着
        except Exception as _e:
            _wlog("hide 走框架失败(%s), 退回 ShowWindow" % _e)
            u.ShowWindow(h, 0)
        _wlog("hide hwnd=%s" % h)
        return True

    if cmd == "show":
        # 先让框架自己把窗口显示出来(Invoke 到 GUI 线程, WinForms 状态一致),
        # 下面的 Win32 调用只负责"抢到前台焦点"。
        try:
            if _win is not None:
                if u.IsIconic(h):
                    _win.restore()
                _win.show()
        except Exception as _e:
            _wlog("show 走框架失败(%s)" % _e)
        # 顺序很重要: 先取消最小化, 再显示, 再绕开前台锁抢焦点。
        # 只调 SW_SHOW 对已隐藏的窗口够用, 但对最小化窗口不会还原。
        if u.IsIconic(h):
            # 光调 ShowWindow(SW_RESTORE) 不够: WinForms 的 Form.WindowState 还停在
            # Minimized, 它会在自己的消息循环里把窗口又压回去(实测点了显示还是图标态)。
            # 走正常还原路径 —— 发 WM_SYSCOMMAND + SC_RESTORE, 由窗口自己处理。
            u.PostMessageW(h, 0x0112, ctypes.c_void_p(0xF120), None)   # WM_SYSCOMMAND / SC_RESTORE
            u.ShowWindow(h, 9)                  # SW_RESTORE
        u.ShowWindow(h, 5)                      # SW_SHOW
        u.ShowWindow(h, 1)                      # SW_SHOWNORMAL(收尾, 保证不是 weird state)
        HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
        u.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)   # NOMOVE|NOSIZE|NOACTIVATE
        u.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        try:
            u.SwitchToThisWindow(h, True)
        except Exception:
            pass
        u.BringWindowToTop(h)
        # SetForegroundWindow 在后台进程里大概率被前台锁挡掉(实测返回失败, 窗口
        # 虽然出来了但焦点还在原来的程序上)。AttachThreadInput 挂到当前前台线程
        # 上再设, 才抢得到焦点。
        try:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.GetCurrentThreadId.restype = ctypes.c_uint
            u.GetForegroundWindow.restype = ctypes.c_void_p
            u.GetWindowThreadProcessId.restype = ctypes.c_uint
            my_tid = k.GetCurrentThreadId()
            fg = u.GetForegroundWindow()
            fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
            if fg_tid and fg_tid != my_tid:
                if u.AttachThreadInput(my_tid, fg_tid, True):
                    u.SetForegroundWindow(h)
                    u.BringWindowToTop(h)
                    u.AttachThreadInput(my_tid, fg_tid, False)
                else:
                    u.SetForegroundWindow(h)
            else:
                u.SetForegroundWindow(h)
        except Exception:
            try:
                u.SetForegroundWindow(h)
            except Exception:
                pass
        # 抢焦点兜底: 后台进程 SetForegroundWindow 常被前台锁挡掉(实测窗口出来了
        # 但焦点还在原程序上, 用户以为"没弹出")。最小化→还原是系统认可的还原动作,
        # 能把焦点带过来。只在确实没拿到焦点时做一次, 避免无谓闪烁。
        # 抢焦点兜底: 只做 BringWindowToTop + SetForegroundWindow。
        # 以前这里用"最小化再还原"骗系统把焦点给过来 —— 那在用户眼里
        # 就是窗口闪一下(关了又开)。前台锁挡掉时宁可没焦点, 也不要闪。
        _area, _cls, _vis, mini = _window_info(h, u)
        try:
            u.GetForegroundWindow.restype = ctypes.c_void_p
            if u.GetForegroundWindow() != h:
                u.BringWindowToTop(h)
                u.SetForegroundWindow(h)
        except Exception:
            pass
        _area, _cls, _vis, mini = _window_info(h, u)
        try:
            got_fg = (u.GetForegroundWindow() == h)
        except Exception:
            got_fg = False
        _wlog("show hwnd=%s vis=%s iconic=%s fg=%s" % (h, _vis, mini, got_fg))
        return bool(_vis and not mini)

    if cmd == "close":
        _allow_close = True
        u.PostMessageW(h, 0x0010, None, None)   # WM_CLOSE, 让 WebView2 自己收尾
        _wlog("close hwnd=%s" % h)
        return True
    return False


def _cmd_seq_now():
    """win_cmd.txt 里当前命令号, 读不到当 0。"""
    try:
        parts = open(CMD_FILE, encoding="utf-8").read().split()
        return int(parts[0]) if parts else 0
    except Exception:
        return 0


def _write_state(vis):
    """把心跳写进 win_state.txt。

    时间戳用毫秒: 以前写的是 int(time.time()) —— 截到整秒, 加上 0.5s 轮询,
    读侧 2.5s 的容差实际只剩 1.5s 余量, 机器一卡就被判成"进程死了"。
    写文件走 tmp + os.replace, 避免读到写了一半的空文件。
    """
    import time
    try:
        ts = int(time.time() * 1000)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("%d %d\n" % (ts, vis))
        try:
            os.replace(tmp, STATE_FILE)
        except Exception:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                f.write("%d %d\n" % (ts, vis))
    except Exception:
        pass


def _beat():
    """独立的心跳线程(0.5s 一次)。

    以前心跳和命令轮询在同一个循环里。_apply("show") 里的 _win.show() 是
    Invoke 同步调用 —— GUI 线程一忙, 这一个循环就被卡住, 心跳写不出来,
    主进程判"死了" -> 去重开, 用户看到窗口关了又开。心跳拆出去之后,
    阻塞只会让窗口晚几秒出来, 不会再触发重开。
    """
    import time
    u = _u32()
    while True:
        try:
            h = _own_hwnd()
            if h:
                _a, _c, visraw, mini = _window_info(h, u)
                vis = 1 if (visraw and not mini) else 0
            else:
                vis = 0
            _write_state(vis)
        except Exception:
            pass
        time.sleep(0.5)


def _pump():
    """轮询命令(只做命令, 心跳交给 _beat)。daemon 线程, 随进程退出。"""
    import time
    last_seq = 0
    no_win_since = None
    seen_window = False
    while True:
        try:
            seq, cmd = 0, ""
            if os.path.exists(CMD_FILE):
                parts = open(CMD_FILE, encoding="utf-8").read().split()
                if parts:
                    seq = int(parts[0])
                    cmd = parts[1] if len(parts) > 1 else ""
            if seq > last_seq:
                last_seq = seq
                _apply(cmd)

            h = _own_hwnd()
            if h:
                no_win_since = None
                seen_window = True
            else:
                # 找不到窗口有两种情况, 必须分开:
                #   1) 刚启动, WebView2 还没把窗口建出来 —— 千万不能杀, 首轮初始化
                #      可能要十几秒(上一次 15s 自杀就是这么把自己搞成打不开的);
                #   2) 曾经有过窗口, 后来真的被销毁了 —— 这时才值得退出重开。
                if seen_window:
                    if no_win_since is None:
                        no_win_since = time.time()
                    elif time.time() - no_win_since > 30:
                        _wlog("主窗口被销毁超过 30s, 主动退出等主进程重开")
                        os._exit(0)
        except Exception:
            pass
        time.sleep(0.5)


def _start_pump():
    import threading
    try:
        os.makedirs(_APP_DIR, exist_ok=True)
    except Exception:
        pass
    _write_state(0)
    threading.Thread(target=_beat, daemon=True).start()
    threading.Thread(target=_pump, daemon=True).start()


def start(url, title="PixivFavSearch"):
    """启动 WebView2 窗口

    Args:
        url: 要加载的 URL
        title: 窗口标题
    """
    _start_pump()
    global _win
    win = webview.create_window(
        title,
        url,
        width=_WIN_W, height=_WIN_H,
        min_size=(820, 560),
        background_color="#15151a",
    )
    # X = 隐藏到托盘。pywebview 的约定: 处理器返回 False 表示"有理由取消关闭",
    # 返回 True/None 则放行。所以这里 hide 之后返回 False。
    _win = win
    win.events.closing += _on_closing
    # private_mode=False + storage_path: 关键。
    # pywebview 默认 private_mode=True —— 每次启动用一个临时 User Data Dir，
    # 退出即删。后果是 HTTP 磁盘缓存和 localStorage 全部不落盘：
    # %LOCALAPPDATA%\PixivFavSearch\WebView2Data 一直是 0 字节，
    # 每次开应用缩略图都得重新下载一遍。
    # 指到固定目录后，缩略图/静态资源跨重启都走磁盘缓存。
    webview.start(private_mode=False, storage_path=webview2_data)


def _on_closing():
    """窗口关闭按钮: 默认改成隐藏, 保住进程(下次显示是秒开)。"""
    if _allow_close:
        return True          # 放行 —— 托盘"退出"走这条路
    # 不在关闭事件里直接 ShowWindow: 那是在窗口自己的消息处理里改窗口状态,
    # 容易把 WinForms 的关闭流程搞乱。丢给后台线程稍后再隐藏。
    import threading
    import time as _t

    _seq_at_close = _cmd_seq_now()

    def _later():
        _t.sleep(0.05)
        # 关窗后 50ms 才真隐藏。这段时间里主进程可能已经发来 show(点了托盘
        # "显示窗口"), 旧代码无条件 hide 会把刚叫出来的窗口又顶回去。
        # 只看命令号有没有前进: 前进过就说明用户已经改主意, 这次隐藏作废。
        if _cmd_seq_now() > _seq_at_close:
            _wlog("closing-hide 跳过: 期间收到新命令")
            return
        _apply("hide")
    threading.Thread(target=_later, daemon=True).start()
    return False             # 取消关闭

def start_login():
    """启动 WebView2 登录窗口（用于首次引导）"""
    _start_pump()
    webview.create_window(
        "PixivFavSearch — 登录 Pixiv",
        PIXIV_LOGIN_URL,
        width=500, height=700,
        min_size=(400, 600),
        background_color="#15151a",
    )
    webview.start()

def check_webview2_cookies():
    """检查 WebView2 是否有 Pixiv cookie（通过 CDP 9223）
    
    Returns:
        tuple: (has_cookies: bool, cookie_count: int)
    """
    try:
        import json
        import http.client
        
        conn = http.client.HTTPConnection("127.0.0.1", 9223, timeout=2)
        conn.request("GET", "/json")
        resp = conn.getresponse()
        targets = json.loads(resp.read())
        conn.close()
        
        page = next((t for t in targets if t.get("type") == "page"), None)
        if not page:
            return False, 0
        
        ws_url = page.get("webSocketDebuggerUrl")
        if not ws_url:
            return False, 0
        
        import websocket
        ws = websocket.create_connection(ws_url, timeout=5,
            http_proxy_host=None, http_proxy_port=None, http_no_proxy=["*"])
        
        import random
        mid = random.randint(1, 999999)
        ws.send(json.dumps({"id": mid, "method": "Network.getAllCookies"}))
        
        result = None
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == mid:
                result = r
                break
        
        ws.close()
        
        if not result or "result" not in result:
            return False, 0
        
        all_c = result["result"].get("cookies", [])
        pixiv_c = [c for c in all_c if "pixiv" in c.get("domain", "")]
        return len(pixiv_c) > 0, len(pixiv_c)
        
    except Exception:
        return False, 0

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--login":
        start_login()
    else:
        start("http://127.0.0.1:8897/")
