"""PixivFavSearch - 本地书签搜索工具
启动后浏览器打开 http://127.0.0.1:8897/
输入标题关键词 -> 列出匹配作品(标题/作者/链接/缩略图)
缩略图按需下载并缓存到 data/thumbs/
"""
VERSION = "1.0.0"
import re as _re_mod
import time as _time_mod
_START_TS = _time_mod.time()  # 启动时间戳(健康检查 uptime 用)
UPDATE_CHECK_URL = "https://api.github.com/repos/Hzm66647/PixivFavSearch/releases/latest"
UPDATE_DOWNLOAD_URL = "https://github.com/Hzm66647/PixivFavSearch/releases/latest/download/PixivFavSearch.exe"
GH_RELEASES_LATEST_URL = "https://github.com/Hzm66647/PixivFavSearch/releases/latest"

# --- 更新检查 ---
def _gh_get(url, timeout=15, extra_headers=None):
    """带代理 + 降级直连的 GET，返回 bytes。

    先走配置里的代理(v2rayN socks5), 失败再直连 —— 海外用户的 proxy 字段是空的,
    墙内用户代理没开时也要能报出"连不上"而不是卡 15 秒。
    """
    hdrs = {"User-Agent": "PixivFavSearch/" + VERSION}
    if extra_headers:
        hdrs.update(extra_headers)
    req = urllib.request.Request(url, headers=hdrs)
    last = None
    try:
        for opener in (_proxy_opener(), urllib.request.build_opener()):
            try:
                with opener.open(req, timeout=timeout) as resp:
                    return resp.read()
            except Exception as e:
                last = e
    finally:
        _restore_socket()          # socks 是全局改动, 一定要还原
    raise last if last else RuntimeError("无法访问 GitHub")


def _proxy_opener():
    """按配置里的代理地址建 opener；没配或建不起来就返回直连 opener。

    socks 必须靠 pysocks 的 monkeypatch 才能被 urllib 认出来 —— 这是全局改动,
    所以调用方用完**必须**调 _restore_socket() 恢复(见 _gh_get)。
    http 代理则用标准 ProxyHandler, 无副作用。
    """
    try:
        p = (load_config().get("proxy") or "").strip()
    except Exception:
        p = ""
    if not p:
        return urllib.request.build_opener()
    try:
        if p.lower().startswith("socks"):
            import socks as _ps
            import socket as _sock
            hp = p.split("//", 1)[-1].rstrip("/")
            h, _, po = hp.partition(":")
            _ps.set_default_proxy(_ps.SOCKS5, h, int(po or 1080), rdns=True)
            if _ORIG_SOCKET[0] is None:      # 只在第一次顶掉之前存原始值
                _ORIG_SOCKET[0] = _sock.socket
            _sock.socket = _ps.socksocket
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}))
    except Exception:
        return urllib.request.build_opener()


_ORIG_SOCKET = [None]


def _restore_socket():
    """还原被 socks 顶掉的全局 socket, 否则整个进程的出站连接都留在代理上。"""
    if _sock_mod and _ORIG_SOCKET[0] is not None:
        try:
            _sock_mod.socket = _ORIG_SOCKET[0]
        except Exception:
            pass
        _ORIG_SOCKET[0] = None


def _ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except Exception:
        return (0,)


def _gh_head_location(url, timeout=15):
    """只读响应头的 GET，返回 (状态码, Location, 是否跳过重定向)。

    为什么要手写 socket 而不是 urllib: 要"截住" 302 必须把重定向处理器摘掉,
    而 build_opener 默认链里那个是全局的, 再 add 一个同名处理器靠 handler_order
    抢先后 —— 顺序一变行为就变, 这种依赖太脆。手写 20 行, 结论确定。

    代理按配置走 socks5 (v2rayN 只有这个端口开), 失败再试 http 代理, 最后直连。
    """
    import ssl as _ssl
    u = urllib.parse.urlparse(url)
    host = u.hostname or ""
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    if not host:
        raise RuntimeError("坏 URL")
    https = (u.scheme or "https").lower() == "https"
    port = u.port or (443 if https else 80)

    try:
        proxy = (load_config().get("proxy") or "").strip()
    except Exception:
        proxy = ""

    attempts = []
    if proxy:
        pl = proxy.lower()
        hp = proxy.split("//", 1)[-1].rstrip("/")
        ph, _, pp = hp.partition(":")
        try:
            pport = int(pp or (1080 if pl.startswith("socks") else 8080))
        except Exception:
            pport = 1080
        if pl.startswith("socks"):
            attempts.append(("socks", ph, pport))
        else:
            attempts.append(("http", ph, pport))
    attempts.append(("direct", "", 0))

    last = None
    for kind, ph, pport in attempts:
        try:
            if kind == "socks":
                import socks as _ps
                raw = _ps.socksocket()
                raw.set_proxy(_ps.SOCKS5, ph, pport, rdns=True)
                raw.settimeout(timeout)
                raw.connect((host, port))
            elif kind == "http":
                import socket as _s
                raw = _s.create_connection((ph, pport), timeout=timeout)
                raw.sendall(("CONNECT %s:%d HTTP/1.1\r\nHost: %s:%d\r\n\r\n"
                             % (host, port, host, port)).encode("latin-1"))
                head0 = b""
                while b"\r\n\r\n" not in head0:
                    c = raw.recv(1024)
                    if not c:
                        break
                    head0 += c
                if b" 200 " not in head0.split(b"\r\n")[0]:
                    raise RuntimeError("http 代理 CONNECT 失败: " + head0[:60].decode("latin-1", "ignore"))
            else:
                import socket as _s
                raw = _s.create_connection((host, port), timeout=timeout)

            sock = _ssl.create_default_context().wrap_socket(raw, server_hostname=host) if https else raw
            try:
                reqline = ("GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: PixivFavSearch/%s"
                           "\r\nAccept: */*\r\nConnection: close\r\n\r\n" % (path, host, VERSION))
                sock.sendall(reqline.encode("latin-1"))
                buf = b""
                while b"\r\n\r\n" not in buf and len(buf) < 65536:
                    c = sock.recv(4096)
                    if not c:
                        break
                    buf += c
            finally:
                try:
                    sock.close()
                except Exception:
                    pass
            headtxt = buf.split(b"\r\n\r\n")[0].decode("latin-1", "ignore")
            lines = headtxt.split("\r\n")
            if not lines or " " not in lines[0]:
                raise RuntimeError("响应头异常: " + headtxt[:60])
            code = int(lines[0].split(" ")[1])
            loc = ""
            for ln in lines[1:]:
                if ln.lower().startswith("location:"):
                    loc = ln.split(":", 1)[1].strip()
                    break
            return code, loc, (kind != "direct")
        except Exception as e:
            last = e
            continue
    raise last if last else RuntimeError("无法连接 GitHub")


def _latest_tag_via_redirect():
    """用 releases/latest 的 302 Location 读最新 tag。

    为什么不走 api.github.com: 未认证只有 60 次/小时/IP, 国内多半是共享出口,
    实测直接 403 rate limit exceeded —— 用户点一次"检查更新"就失败, 这功能没法用。
    302 是网页路由, 没有配额, 只要仓库存在就一定给答复。

    代价: 拿不到 release 正文(changelog)。所以只有**确认有新版本**时才去
    碰一次 API 取说明, 失败了也不影响判断。
    """
    code, loc, ok = _gh_head_location(GH_RELEASES_LATEST_URL, timeout=12)
    if not loc:
        raise RuntimeError("没拿到重定向地址(HTTP %s)" % code)
    m = _re_mod.search(r"/releases/tag/([^/?#]+)", loc)
    if not m:
        raise RuntimeError("重定向地址里没有 tag: " + loc[:120])
    return urllib.parse.unquote(m.group(1))


def check_update():
    """检查是否有新版本。

    判定顺序(按可靠性): 302 Location 取 tag → 版本号比较。
    API 只在"确实有新版本"时补一次, 拿 changelog, 失败就当没有。
    """
    try:
        tag = _latest_tag_via_redirect()
        latest_ver = tag.lstrip("vV")
        has_update = _ver_tuple(latest_ver) > _ver_tuple(VERSION)
        changelog = ""
        published = ""
        download_url = UPDATE_DOWNLOAD_URL
        if has_update:
            try:
                data = json.loads(_gh_get(UPDATE_CHECK_URL, timeout=8).decode("utf-8", "replace"))
                changelog = (data.get("body") or "")
                published = data.get("published_at") or ""
                for a in (data.get("assets") or []):
                    nm = (a.get("name") or "").lower()
                    if nm.endswith(".exe") and "setup" not in nm:
                        download_url = a.get("browser_download_url") or download_url
                        break
            except Exception:
                pass        # 说明拿不到不影响"有没有新版"这个结论
        res = {
            "ok": True,
            "hasUpdate": has_update,
            "currentVer": VERSION,
            "latestVer": latest_ver,
            "downloadUrl": download_url,
            "changelog": (changelog or "（这个版本没有写更新说明）")[:500],
            "publishedAt": published,
            "checkTime": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        LATEST_VER.update(checking=False, ok=True, version=latest_ver,
                          url=download_url, changelog=res["changelog"][:3000],
                          time=res["checkTime"])
        return res
    except Exception as e:
        return {"ok": False, "error": str(e)}

def download_update(download_url):
    """下载更新到临时目录。

    走和检查更新同一套代理逻辑(GitHub 的 release 资产在墙内直连会断)。
    落盘后立刻校验 MZ 头与体积: 被劫持时"下载成功"可能是一段 HTML,
    拿去覆盖自己就把程序变砖了。
    """
    try:
        os.makedirs(_update_tmp_dir(), exist_ok=True)
        download_path = _update_new_exe_path()
        # 先删旧的: 上次的残包如果留着, 下载失败时会被误认为"已下载"
        try:
            if os.path.exists(download_path):
                os.remove(download_path)
        except Exception:
            pass

        req = urllib.request.Request(download_url, headers={"User-Agent": "PixivFavSearch"})
        last = None
        try:
            ok_dl = False
            for opener in (_proxy_opener(), urllib.request.build_opener()):
                try:
                    with opener.open(req, timeout=180) as resp:
                        with open(download_path, "wb") as f:
                            while True:
                                chunk = resp.read(65536)
                                if not chunk:
                                    break
                                f.write(chunk)
                    ok_dl = True
                    break
                except Exception as e:
                    last = e
            if not ok_dl:
                raise last if last else RuntimeError("下载失败")
        finally:
            _restore_socket()

        good, why = _looks_like_exe(download_path)
        if not good:
            try:
                os.remove(download_path)
            except Exception:
                pass
            return {"ok": False, "error": "下载内容不可用: " + why}
        return {"ok": True, "path": os.path.basename(download_path),
                "bytes": os.path.getsize(download_path)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============================================================ 【开机自启动】(v1.21.0)
# 免安装 exe 没有安装器替我们登记, 只能自己写注册表。
# 用 HKCU\...\Run 而不是 HKLM / 计划任务:
#   * HKCU 不需要管理员权限 —— 用户机器上 UAC 一弹, 这功能就废了;
#   * 计划任务要写 XML + 事件触发器, 出问题难排查, 收益一样。
# 只在"已打包的 exe"下有效: 开发时 sys.executable 是 python.exe, 写进去开机
# 会启动一个空 python —— 那是最坏的坑, 所以开发模式直接报"不支持"。
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE = "PixivFavSearch"
# 任务管理器"禁用"启动项不改 Run 键, 而是把记录挪到这里并打标记。
# 不读这个的话, 用户在任务管理器关掉了, 我们界面还显示"已开启" —— 骗人。
AUTOSTART_APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def _autostart_supported():
    """能不能登记开机启动。只有打包后的 exe 才有意义。"""
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


def _autostart_exe():
    if not getattr(sys, "frozen", False):
        return ""
    try:
        return os.path.abspath(sys.executable)
    except Exception:
        return ""


def _autostart_command(exe):
    # --tray: 开机时只起服务 + 托盘, 不弹窗口。路径带空格必须加引号,
    # 否则 Run 键会把 "C:\Program Files\x.exe" 截成 C:\Program。
    return '"%s" --tray' % exe


def _autostart_read():
    """读注册表。返回 (有值?, 命令行字符串, 任务管理器是否禁用)。"""
    if os.name != "nt":
        return False, "", False
    try:
        import winreg
        val = ""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_READ) as k:
                val, _t = winreg.QueryValueEx(k, AUTOSTART_VALUE)
                val = str(val or "")
        except FileNotFoundError:
            val = ""
        approved = True
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_APPROVED_KEY, 0,
                                winreg.KEY_READ) as k2:
                raw, _t2 = winreg.QueryValueEx(k2, AUTOSTART_VALUE)
                # 首字节: 2/6 = 启用, 3/7 = 用户禁用。只有拿到字节才判断。
                if isinstance(raw, (bytes, bytearray)) and raw:
                    approved = raw[0] not in (3, 7)
        except Exception:
            approved = True      # 没有这个键 = 从没被禁用过
        return bool(val), val, approved
    except Exception:
        return False, "", False


def _autostart_status():
    exe = _autostart_exe()
    has, val, approved = _autostart_read()
    # 路径对不上 = 用户把 exe 挪走了。仍然算"登记着", 但标记 stale,
    # 启动时会自动纠正(见 _autostart_selfcheck)。
    stale = bool(has and exe and val and exe.lower() not in val.lower())
    return {
        "ok": True,
        "supported": _autostart_supported(),
        "exe": exe,
        "registered": has,
        "approved": approved,
        "enabled": bool(has and approved),
        "stale": stale,
        "current": val,
        "expected": _autostart_command(exe) if exe else "",
    }


def _autostart_set(enabled):
    """写 / 删注册表。返回同 _autostart_status()。"""
    if not _autostart_supported():
        st = _autostart_status()
        st["ok"] = False
        st["error"] = "开发模式不写注册表（会登记成 python.exe）"
        return st
    exe = _autostart_exe()
    if not exe:
        return {"ok": False, "error": "拿不到 exe 路径"}
    try:
        import winreg
        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, AUTOSTART_VALUE, 0, winreg.REG_SZ, _autostart_command(exe))
            # 上次在任务管理器里被禁用过的话, 这里把标记清掉, 否则"开了也不启动"
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_APPROVED_KEY, 0,
                                        winreg.KEY_SET_VALUE) as k2:
                    winreg.DeleteValue(k2, AUTOSTART_VALUE)
            except Exception:
                pass
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, AUTOSTART_VALUE)
            except FileNotFoundError:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_APPROVED_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k2:
                    winreg.DeleteValue(k2, AUTOSTART_VALUE)
            except Exception:
                pass
        return _autostart_status()
    except Exception as e:
        return {"ok": False, "error": "写注册表失败: %r" % (e,)}


def _autostart_selfcheck():
    """启动时自纠正: 登记着但路径已失效(用户挪了 exe) → 改写成当前路径。

    不做这一步的后果: 用户把 exe 从桌面挪进文件夹, 之后每次开机都静默失败,
    而界面还显示"已开启", 根本无从发现。
    """
    try:
        st = _autostart_status()
        if not st.get("supported") or not st.get("registered"):
            return st
        if st.get("stale"):
            print("[autostart] 路径已变(%s -> %s), 自动纠正" % (st.get("current"), st.get("expected")))
            return _autostart_set(True)
        return st
    except Exception as e:
        print("[autostart] 自检异常: %r" % (e,))
        return {}


# ============================================================ 【就地更新】(v1.21.0)
def _update_tmp_dir():
    # 惰性求值: 本模块的 import 语句在这一段之后, 模块级调用 os 会 NameError
    return os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "PixivFavSearch_Update")


def _update_new_exe_path():
    return os.path.join(_update_tmp_dir(), "PixivFavSearch_new.exe")


def _looks_like_exe(path):
    """下载下来的东西到底是不是 PE 文件。

    GitHub 被墙/被劫持时, "下载成功"可能拿到一段 HTML 错误页 —— 直接拿去
    覆盖自己就把程序变砖了。检查 MZ 头 + 体积下限, 两个都过才算数。
    """
    try:
        if not os.path.isfile(path):
            return False, "文件不存在"
        sz = os.path.getsize(path)
        if sz < 1024 * 1024:
            return False, "文件太小(%d 字节), 不像安装包" % sz
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                return False, "不是可执行文件(缺少 MZ 头)"
        return True, ""
    except Exception as e:
        return False, repr(e)


def apply_update():
    """把已下载的新 exe 换上去并重启。

    Windows 对运行中的 exe 加写锁, 所以必须由外部进程做替换。三种写法都试过,
    结论写在下面(都是本机实测, 不是猜的):

      .vbs  → 写进 %TEMP% 后杀毒(火绒)几毫秒内就把它隔离了, wscript/cscript
              立刻报"加载脚本失败(系统资源不足)", 再查文件已经没了。放弃。
      start(无 --tray) → 新进程起来了, 但 WebView2 窗口建不出来, 服务永远不开。
              根因是 CREATE_NO_WINDOW 起的 cmd 里 start 的 GUI 程序拿不到窗口站。
      start --tray     → 能起来, 但如果旧实例的 bootloader 父进程还没退干净,
              mutex 冲突会让新实例走"已有实例, 叫窗口"分支然后自杀。

    最后用的是: 同步执行 `"%DST%" --tray >>log 2>&1`。
    cmd 会一直挂着等它(无窗口, 用户看不见), 换来的是能拿到新实例自己的日志 ——
    出问题时 update.log 里就有它启动到哪儿卡住了。

    为什么 --tray: 更新完静默进托盘, 用户点托盘图标照样有窗口。
    比"更新完什么都没有"好得多。
    """
    src = _update_new_exe_path()
    good, why = _looks_like_exe(src)
    if not good:
        return {"ok": False, "error": "下载的文件不可用: " + why}
    exe = _autostart_exe()
    if not exe:
        return {"ok": False, "error": "开发模式不支持就地更新（请用 make_release.py）"}
    tmpd = _update_tmp_dir()
    try:
        os.makedirs(tmpd, exist_ok=True)
    except Exception:
        pass
    bat = os.path.join(tmpd, "apply_update.bat")
    log = os.path.join(tmpd, "update.log")
    bak = os.path.join(os.path.dirname(exe), "PixivFavSearch.old.exe")
    dst_dir = os.path.dirname(exe)

    L = [
        "@echo off",
        "setlocal enableextensions",
        'set LOG="%s"' % log,
        "set PID=%d" % os.getpid(),
        'set SRC=%s' % src,
        'set DST=%s' % exe,
        'set BAK=%s' % bak,
        'set DSTDIR=%s' % dst_dir,
        'echo [%DATE% %TIME%] begin >>%LOG%',
        # 等本进程退出。用进程名判定, 不用裸 PID —— tasklist 的内存列里也有数字
        "for /l %%i in (1,1,120) do (",
        '  tasklist /FI "PID eq %PID%" /NH 2>nul | findstr /I "PixivFavSearch" >nul || goto ready',
        "  ping -n 1 -w 250 127.0.0.1 >nul",
        ")",
        'echo wait-timeout >>%LOG%',
        ":ready",
        'echo ready >>%LOG%',
        # onefile 的 bootloader 父进程比 python 子进程晚退, 清理 _MEI 要一两秒
        "ping -n 8 127.0.0.1 >nul",
        # 保险: 把所有同名的都收掉, 否则新实例会因 mutex 冲突直接自杀
        'taskkill /F /IM PixivFavSearch.exe >>%LOG% 2>&1',
        "ping -n 3 127.0.0.1 >nul",
        'if exist "%BAK%" del /f /q "%BAK%" >>%LOG% 2>&1',
        'move /y "%DST%" "%BAK%" >>%LOG% 2>&1',
        'copy /y "%SRC%" "%DST%" >>%LOG% 2>&1',
        "if errorlevel 1 (",
        '  echo copy-failed-rollback >>%LOG%',
        '  if exist "%BAK%" move /y "%BAK%" "%DST%" >>%LOG% 2>&1',
        '  echo rolled-back >>%LOG%',
        "  exit /b 1",
        ")",
        'if not exist "%DST%" echo missing-after-copy >>%LOG%',
        'echo copied >>%LOG%',
        'del /f /q "%SRC%" >>%LOG% 2>&1',
        # 刚覆盖的 exe 别立刻跑: 让文件系统/实时防护把这口气喘完
        "ping -n 5 127.0.0.1 >nul",
        'echo launching >>%LOG%',
        # 用计划任务启动, 而不是直接执行/start。
        # 本进程是 PixivFavSearch 的后代, 而 PyInstaller onefile 的 bootloader 会建
        # 一个 job object 罩住全部后代 —— 在这个 job 里起的 exe 能创建出来, 却卡在
        # 解压阶段(端口不开, 也不产生任何输出)。任务计划器由系统服务调度, 建出来的
        # 进程不属于这个 job, 是 Windows 上最干净的"脱离"方式。
        'schtasks /create /f /tn "PixivFavSearchUpdateRun" /tr "%DST% --tray" /sc once /st 23:59 >>%LOG% 2>&1',
        'schtasks /run /tn "PixivFavSearchUpdateRun" >>%LOG% 2>&1',
        "ping -n 8 127.0.0.1 >nul",
        'schtasks /delete /f /tn "PixivFavSearchUpdateRun" >>%LOG% 2>&1',
        'echo [%DATE% %TIME%] end >>%LOG%',
        "(goto) 2>nul & del /f /q \"%~f0\"",
    ]
    try:
        body = "\r\n".join(L) + "\r\n"
        with open(bat, "w", encoding="ascii", errors="replace") as f:
            f.write(body)
    except Exception as e:
        return {"ok": False, "error": "写更新脚本失败: %r" % (e,)}
    # CREATE_BREAKAWAY_FROM_JOB: PyInstaller onefile 的 bootloader 会建一个
    # job object 管住自己和所有后代。不脱离的话, 脚本里启动的新 exe 也在这个
    # job 里 —— 实测它启动了却卡在解压阶段(端口永远不开, 也不产生任何输出)。
    # job 不允许 breakaway 时 CreateProcess 会失败, 那就退回普通启动。
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    started = False
    for extra in (getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000), 0):
        try:
            subprocess.Popen(['cmd', '/c', bat],
                             creationflags=flags | extra,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
            started = True
            break
        except Exception as e:
            last = e
    if not started:
        return {"ok": False, "error": "启动更新脚本失败: %r" % (last,)}
    return {"ok": True, "from": src, "to": exe, "backup": bak, "log": log,
            "note": "本进程即将退出，脚本会在它退出后替换并重启到托盘（约 25 秒）"}

import os, sys, re, json, time, threading, random, urllib.request, urllib.parse, urllib.error, subprocess, socks as pysocks, socket as pysocket
import socket as _sock_mod   # 给 socks 代理保存/还原全局 socket 用
import secrets              # 访问密钥生成(不硬编码)
# 发行版标记: "lite" = 方案A熟人内测(只开放 Pixiv, 插件隐藏); "full" = 全功能公开发布
# 可用环境变量 PFS_EDITION=full 仅在本机开发测试时切换, 打包产物默认 lite。
EDITION = (os.environ.get("PFS_EDITION") or "lite").strip().lower()
def is_lite():
    return EDITION == "lite"
import ipaddress            # 判断私有网段(放行手机, 拒绝公网)
import traceback          # 顶层导入: do_GET 的异常分流与 http_kit 之外的地方都要用
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 零依赖小骨架: 路由表 / 声明式参数校验 / 统一错误出口(rid) / 日志轮转
try:
    import http_kit as hk
except Exception as _hk_err:      # 同目录正常不会失败; 兜底保证服务仍能起来
    hk = None
    print('[WARN] http_kit 不可用: %r' % (_hk_err,))

# ⚠️ 无窗口启动: venv 的 pythonw.exe 实际会转调 uv python.exe(控制台程序),
# 会闪现 conhost 黑窗口。启动时立刻隐藏自己的控制台窗口。
try:
    import ctypes
    _hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    if _hwnd:
        ctypes.windll.user32.ShowWindow(_hwnd, 0)  # SW_HIDE
except Exception:
    pass

# ⚠️ 真 pythonw (GUI 无控制台) 下 stdout/stderr 是 None, print() 会崩。
# 重定向到日志文件, 保证 print 不炸。
try:
    if sys.stdout is None:
        sys.stdout = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pix_server_stdout.log"), "a", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout
except Exception:
    pass

# 数据目录: 默认 %LOCALAPPDATA%\PixivFavSearch (桌面应用标准位置, 随用户走)
#
# 便携模式(v1.6.8): 如果程序所在目录里放了 portable.flag 文件, 或存在 data/ 子目录,
# 就把数据放到程序目录下 —— 这样整个文件夹拷到 U 盘/另一台机器, 收藏和设置跟着走,
# 不碰系统盘, 卸载就是删文件夹。这是"便携版"和"安装版"唯一的实质区别。
# 判断依据必须是"程序目录里的标记文件", 不能靠 exe 是否 frozen ——
# 安装版也是 frozen 的, 两者要能区分开。
def _resolve_app_data():
    _ov = (os.environ.get("PFS_APP_DATA") or "").strip()   # v1.22.17: 测试/隔离用数据目录覆盖
    if _ov:
        return _ov, False
    try:
        base = os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:
        base = ""
    if base and os.path.isdir(base):
        # 标记文件: 便携版发行包里预置这一个空文件, 最明确, 源码运行也能用
        if os.path.isfile(os.path.join(base, "portable.flag")):
            return os.path.join(base, "PixivFavSearchData"), True
        # 打包后如果旁边已经有数据目录也跟着走(用户自己迁过一次就不用再放 flag)。
        # 必须加 frozen 判断: 源码目录里本来就有 data/(放示例数据), 不加的话
        # 开发时一跑就会把数据写进仓库, 表现是"书签突然变成 0 条"。
        if getattr(sys, "frozen", False) and os.path.isdir(os.path.join(base, "PixivFavSearchData")):
            return os.path.join(base, "PixivFavSearchData"), True
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PixivFavSearch"), False


APP_DATA, PORTABLE_MODE = _resolve_app_data()
OUT = os.path.join(APP_DATA, "data")
DATA = os.path.join(OUT, "bookmarks.json")
DEMO_DATA = os.path.join(OUT, "demo_data.json")
THUMB = os.path.join(OUT, "thumbs")
COLTAGS = os.path.join(OUT, "coltags.json")
CONFIG_FILE = os.path.join(APP_DATA, "config.json")
# 访问密钥文件(首次启动随机生成): 不放源码里, 也不放 data/ 里(那目录会被"清空数据"删掉)
SECRET_FILE = os.path.join(APP_DATA, "secret.json")
os.makedirs(THUMB, exist_ok=True)


# ---------------------------------------------------------------------- 
# 自动备份: 数据文件变化时留快照(保留最近 N 份), 防导入失败/误删砸库
# ----------------------------------------------------------------------
BACKUP_DIR = os.path.join(APP_DATA, "backup")
BACKUP_KEEP = 5          # 每个文件保留份数
BACKUP_MIN_INTERVAL = 300  # 同一文件两次备份最小间隔(秒), 防频繁导入刷爆
_backup_last = {}

def backup_data_file(path, label=""):
    """path 变化时复制一份到 backup/ 目录(带时间戳), 超额删旧。"""
    try:
        if not os.path.exists(path) or os.path.getsize(path) < 10:
            return False
        now = time.time()
        last = _backup_last.get(path, 0)
        if now - last < BACKUP_MIN_INTERVAL:
            return False
        os.makedirs(BACKUP_DIR, exist_ok=True)
        base = os.path.basename(path)
        ts = time.strftime("%Y%m%d_%H%M%S")
        dst = os.path.join(BACKUP_DIR, f"{base}.{ts}{label}")
        import shutil
        shutil.copy2(path, dst)
        _backup_last[path] = now
        # 清理超额旧备份(按修改时间排序删最旧)
        prefix = base + "."
        olds = sorted(
            [f for f in os.listdir(BACKUP_DIR) if f.startswith(prefix)],
            key=lambda f: os.path.getmtime(os.path.join(BACKUP_DIR, f)))
        while len(olds) > BACKUP_KEEP:
            try:
                os.remove(os.path.join(BACKUP_DIR, olds.pop(0)))
            except OSError:
                break
        return True
    except Exception:
        return False


# 草稿设置
_draft_file = os.path.join(APP_DATA, "draft.json")
def _get_draft_settings():
    """获取草稿设置"""
    if os.path.exists(_draft_file):
        try:
            with open(_draft_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {}
def _save_draft_settings(data):
    """保存草稿设置"""
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        with open(_draft_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"草稿保存失败: {e}")
def _clear_draft_settings():
    """清除草稿设置"""
    try:
        if os.path.exists(_draft_file):
            os.remove(_draft_file)
    except:
        pass

# --- 配置持久化(config.json) ---
def load_config():
    """加载配置文件,不存在则返回默认值"""
    if os.path.exists(CONFIG_FILE):
        try:
            return json.load(open(CONFIG_FILE, "r", encoding="utf-8"))
        except Exception:
            pass
    return {"proxy": ""}

def save_config(config):
    """保存配置文件"""
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False

def get_proxy():
    """从 config.json 读取代理地址; 未配置时为空字符串(跟随系统代理/直连)。"""
    return (load_config().get("proxy") or "").strip()
# onefile 打包: exe 内自带一份示例数据作为首次运行回退(在 _MEIPASS 临时解压目录)
_MEIPASS = getattr(sys, "_MEIPASS", None)
if _MEIPASS and not os.path.exists(DEMO_DATA):
    _bundle_demo = os.path.join(_MEIPASS, "demo_data.json")
    if os.path.exists(_bundle_demo):
        try:
            with open(_bundle_demo, encoding="utf-8") as _f:
                _demo_src_text = _f.read()
            with open(DEMO_DATA, "w", encoding="utf-8", newline="\n") as _f:
                _f.write(_demo_src_text)
        except Exception:
            pass
# ===== 打包资源(前端) =====
# 前端原先以字面量字符串内嵌在本文件里(INDEX 136005 字符 / FIRST_RUN_HTML 15276),
# 改一行 CSS 就得重新打包 exe。现在搬到 web/ 目录当静态文件:
#   * 源码跑: 相对本文件所在目录
#   * onefile 跑: sys._MEIPASS(临时解压目录)
# 读取按 mtime 缓存, 所以改完文件刷新浏览器就生效, 不需要重启服务。
def _res_path(*parts):
    base = _MEIPASS or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "web", *parts)

_WEB_CACHE = {}          # {文件名: (mtime_ns, 文本)}

def _read_web(name, cache=True):
    """读 web/ 下的前端资源。失败返回 None(调用方给 500 + 明确提示)。"""
    p = _res_path(name)
    try:
        mt = os.stat(p).st_mtime_ns
    except Exception:
        return None
    if cache:
        hit = _WEB_CACHE.get(name)
        if hit and hit[0] == mt:
            return hit[1]
    try:
        with open(p, encoding="utf-8", newline="") as f:
            txt = f.read()
    except Exception:
        return None
    if cache:
        _WEB_CACHE[name] = (mt, txt)
    return txt

# 静态资源白名单: 文件名 → Content-Type。不在表里的一律 404(不做目录遍历)。
_WEB_ASSETS = {
    "app.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}

ASSETS = os.path.join(APP_DATA, "pix_assets")
os.makedirs(ASSETS, exist_ok=True)
POS_FILE = os.path.join(ASSETS, "pos.json")
PORT = int(os.environ.get("PIX_PORT", "8897"))

# 结构化日志 + 轮转 + 崩溃钩子(app.log / crash.log, 10MB × 5)。
# 原来的 log_debug 仍然保留(界面里的调试面板在用), 两条并行互不干扰。
if hk is not None:
    try:
        _APP_LOG = hk.install_logging(APP_DATA, also_stderr=bool(os.environ.get("PFS_LOG_STDERR")))
    except Exception:
        _APP_LOG = None
else:
    _APP_LOG = None

# --- 日志系统: %LOCALAPPDATA%\PixivFavSearch\log\YYYY-MM.txt (DEBUG 精度, 中英双语) ---
import datetime as _dt
LOG_DIR = os.path.join(APP_DATA, "log")
os.makedirs(LOG_DIR, exist_ok=True)
_LOG_LOCK = threading.Lock()

def _log_path():
    """返回当前年月对应的日志文件路径。按年-月建文件, 如 2026-08.txt"""
    _now = _dt.datetime.now()
    return os.path.join(LOG_DIR, f"{_now.year}-{_now.month:02d}.txt")

def _write_log(level, zh, en=""):
    """写入日志文件。年月轮转: 跨月自动建新文件。"""
    try:
        _now = _dt.datetime.now()
        _ts = _now.strftime("%Y-%m-%d %H:%M:%S")
        _en_part = f" | {en}" if en else ""
        _line = f"[{_ts}] [{level}] {zh}{_en_part}\n"
        with _LOG_LOCK:
            with open(_log_path(), "a", encoding="utf-8") as _f:
                _f.write(_line)
    except Exception:
        pass  # 日志本身不能崩

def log_debug(zh, en=""): _write_log("DEBUG", zh, en)

# ----------------------------------------------------------------------
# DEBUG 模式: 极详细实时日志(独立文件, 逐行 flush, 轮转 10MB×3)
# 开启: /api/debug/toggle 或设置页开关; 文件 %LOCALAPPDATA%\PixivFavSearch\log\debug.log
# ----------------------------------------------------------------------
_DEBUG = {"on": False}          # dict 便于 exe 内全局可变
_DEBUG_FILE = os.path.join(LOG_DIR, "debug.log")
_DEBUG_LOCK = threading.Lock()
_DEBUG_MAX = 10 * 1024 * 1024   # 10MB 轮转

def debug_on():
    return _DEBUG["on"]

def _dbg(cat, msg, **kw):
    """DEBUG 实时日志: [时间] [类别] 消息 + 关键字参数。
    逐行 flush(用户看日志时 tail -f 实时滚动), 异常永不外泄。"""
    if not _DEBUG["on"]:
        return
    try:
        _now = _dt.datetime.now()
        _ts = _now.strftime("%H:%M:%S.") + f"{_now.microsecond//1000:03d}"
        extra = ""
        if kw:
            try:
                extra = " " + json.dumps(kw, ensure_ascii=False, default=str)[:500]
            except Exception:
                extra = " " + str(kw)[:300]
        line = f"[{_ts}] [{cat}] {msg}{extra}" + chr(10)
        with _DEBUG_LOCK:
            try:
                if os.path.exists(_DEBUG_FILE) and os.path.getsize(_DEBUG_FILE) > _DEBUG_MAX:
                    # 轮转: debug.log → .1 → .2(.3 丢弃)
                    for i in (2, 1):
                        src_f = _DEBUG_FILE + (f".{i}" if i > 1 else ".1")
                        dst_f = _DEBUG_FILE + f".{i+1}"
                        if os.path.exists(src_f):
                            try: os.replace(src_f, dst_f)
                            except OSError: pass
                    try: os.replace(_DEBUG_FILE, _DEBUG_FILE + ".1")
                    except OSError: pass
            except Exception:
                pass
            with open(_DEBUG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()   # 实时: 不等缓冲区
    except Exception:
        pass

def toggle_debug(on=None):
    """开关 debug 模式。返回 (当前状态, 日志路径)。"""
    _DEBUG["on"] = (not _DEBUG["on"]) if on is None else bool(on)
    if _DEBUG["on"]:
        _dbg("SYS", f"DEBUG 模式开启 version={VERSION} pid={os.getpid()}")
    return _DEBUG["on"], _DEBUG_FILE
def log_info(zh, en=""):  _write_log("INFO",  zh, en)
def log_warn(zh, en=""):  _write_log("WARN",  zh, en)
def log_error(zh, en=""): _write_log("ERROR", zh, en)

# 日志函数别名(供 desktop_app 等外部模块导入用)
__all__ = [x for x in dir() if x.startswith("log_")]

# --- 内置更新检查(启动时后台查一次 GitHub 最新 release, 非强制) ---
LATEST_VER = {"checking": True, "ok": False, "version": None, "url": None}
def _check_update():
    # 后台检查同样走 302: 开机就调 API 会白白吃掉当小时唯一的配额
    try:
        v = _latest_tag_via_redirect().lstrip("vV")
        LATEST_VER.update(checking=False, ok=True, version=v)
    except Exception:
        LATEST_VER.update(checking=False, ok=False)
threading.Thread(target=_check_update, daemon=True).start()

def _ver_gt(a, b):
    """版本号 a > b? 1.2.3 > 1.1.9"""
    for x, y in zip(a.split("."), b.split(".")):
        if int(x) != int(y): return int(x) > int(y)
    return len(a.split(".")) > len(b.split("."))

ASSET_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}
def asset_path(kind):
    """返回 pix_assets 下 banner.* / avatar.* 存在的文件路径,没有返回 None"""
    for f in os.listdir(ASSETS):
        if f.startswith(kind + "."):
            return os.path.join(ASSETS, f)
    return None

import re as _re
import pykakasi
_KAKASI = pykakasi.kakasi()

def romanize(s):
    """把标题中的假名转罗马音(小写),字母/汉字保留。生成跨语言检索别名。"""
    if not s: return ""
    parts = _re.split(r'([\u3040-\u30ff]+)', s)
    res = []
    for p in parts:
        if _re.fullmatch(r'[\u3040-\u30ff]+', p):
            try:
                res.append(''.join(x['hepburn'] for x in _KAKASI.convert(p)).lower())
            except Exception:
                res.append(p)
        else:
            res.append(p)
    return ''.join(res).lower()

# ===== 简繁/日文汉字归一化: 東方→东方, 让近义词/变体也能命中 =====
try:
    from opencc import OpenCC
    _T2S = OpenCC('t2s')
except Exception:
    _T2S = None

# opencc t2s 不覆盖的日文新字体(高频) → 简体 补丁
_JP_EXTRA = str.maketrans({
    "郷": "乡", "図": "图", "関": "关", "辺": "边", "駅": "站",
    "広": "广", "県": "县", "絵": "绘", "芸": "艺", "鉄": "铁",
    "読": "读", "語": "语", "説": "说", "話": "话", "調": "调",
    "線": "线", "続": "续", "網": "网", "経": "经", "総": "总",
    "統": "统", "訳": "译", "豊": "丰", "車": "车", "転": "转",
    "軽": "轻", "進": "进", "運": "运", "達": "达", "選": "选",
    "階": "阶", "際": "际", "雑": "杂", "難": "难", "響": "响",
    "頂": "顶", "顔": "颜", "風": "风", "飛": "飞", "飯": "饭",
    "飲": "饮", "館": "馆", "馬": "马", "鳥": "鸟", "黒": "黑",
    "歯": "齿", "齢": "龄", "竜": "龙", "売": "卖", "買": "买",
    "気": "气", "帰": "归", "観": "观", "覚": "觉", "強": "强",
    "検": "检", "権": "权", "師": "师", "実": "实", "収": "收",
    "従": "从", "渋": "涩", "書": "书", "勝": "胜", "条": "条",
    "乗": "乘", "場": "场", "数": "数", "声": "声", "静": "静",
    "節": "节", "積": "积", "絶": "绝", "戦": "战", "争": "争",
    "層": "层", "倉": "仓", "臓": "脏", "増": "增", "贈": "赠",
    "側": "侧", "卒": "卒", "孫": "孙", "損": "损", "対": "对",
    "帯": "带", "滞": "滞", "台": "台", "題": "题", "沢": "泽",
    "単": "单", "胆": "胆", "誕": "诞", "団": "团", "弾": "弹",
    "断": "断", "談": "谈", "値": "值", "着": "着", "沖": "冲",
    "駐": "驻", "帳": "帐", "張": "张", "徴": "征", "超": "超",
    "長": "长", "沈": "沉", "珍": "珍", "賃": "赁", "陳": "陈",
    "鎮": "镇", "墜": "坠", "低": "低", "底": "底", "弟": "弟",
    "点": "点", "伝": "传", "殿": "殿", "電": "电", "凍": "冻",
    "湯": "汤", "灯": "灯", "当": "当", "等": "等", "筒": "筒",
    "答": "答", "糖": "糖", "到": "到", "討": "讨", "東": "东",
    "頭": "头", "働": "动", "動": "动", "同": "同", "導": "导",
    "道": "道", "特": "特", "独": "独", "徳": "德", "突": "突",
    "届": "届", "曇": "昙", "鈍": "钝", "内": "内", "南": "南",
    "軟": "软", "認": "认", "寧": "宁", "熱": "热", "念": "念",
    "悩": "恼", "納": "纳", "脳": "脑", "濃": "浓", "派": "派",
    "破": "破", "覇": "霸", "廃": "废", "梅": "梅", "杯": "杯",
    "麦": "麦", "賠": "赔", "敗": "败", "倍": "倍", "培": "培",
    "陪": "陪", "媒": "媒", "晩": "晚", "番": "番", "盤": "盘",
    "比": "比", "皮": "皮", "疲": "疲", "被": "被", "避": "避",
    "備": "备", "筆": "笔", "必": "必", "姫": "姬", "票": "票",
    "標": "标", "漂": "漂", "病": "病", "秒": "秒", "浜": "滨",
    "貧": "贫", "頻": "频", "敏": "敏", "瓶": "瓶", "夫": "夫",
    "敷": "敷", "普": "普", "浮": "浮", "父": "父", "符": "符",
    "腐": "腐", "膚": "肤", "賦": "赋", "負": "负", "赴": "赴",
    "附": "附", "婦": "妇", "武": "武", "舞": "舞", "封": "封",
    "伏": "伏", "服": "服", "副": "副", "幅": "幅", "復": "复",
    "腹": "腹", "払": "拂", "沸": "沸", "仏": "佛", "物": "物",
    "分": "分", "噴": "喷", "紛": "纷", "雰": "氛", "文": "文",
    "聞": "闻", "併": "并", "兵": "兵", "米": "米", "閉": "闭",
    "陛": "陛", "平": "平", "弊": "弊", "並": "并", "柄": "柄",
    "別": "别", "片": "片", "返": "返", "変": "变", "便": "便",
    "勉": "勉", "歩": "步", "保": "保", "補": "补", "舗": "铺",
    "母": "母", "募": "募", "墓": "墓", "暮": "暮", "簿": "簿",
    "包": "包", "宝": "宝", "報": "报", "飽": "饱", "亡": "亡",
    "妨": "妨", "忘": "忘", "忙": "忙", "坊": "坊", "房": "房",
    "肪": "肪", "某": "某", "冒": "冒", "剖": "剖", "紡": "纺",
    "望": "望", "傍": "傍", "帽": "帽", "棒": "棒", "貿": "贸",
    "暴": "暴", "膨": "膨", "謀": "谋", "頬": "颊", "僕": "仆",
    "北": "北", "木": "木", "朴": "朴", "牧": "牧", "睦": "睦",
    "黙": "默", "墨": "墨", "本": "本", "翻": "翻", "凡": "凡",
    "盆": "盆", "麻": "麻", "摩": "摩", "磨": "磨", "魔": "魔",
    "毎": "每", "万": "万", "満": "满", "慢": "慢", "漫": "漫",
    "未": "未", "味": "味", "魅": "魅", "妙": "妙", "民": "民",
    "眠": "眠", "矛": "矛", "務": "务", "無": "无", "夢": "梦",
    "霧": "雾", "娘": "娘", "名": "名", "命": "命", "明": "明",
    "迷": "迷", "鳴": "鸣", "滅": "灭", "免": "免", "面": "面",
    "茂": "茂", "模": "模", "毛": "毛", "盲": "盲", "耗": "耗",
    "目": "目", "問": "问", "門": "门", "夜": "夜", "野": "野",
    "弥": "弥", "厄": "厄", "役": "役", "約": "约", "薬": "药",
    "躍": "跃", "愉": "愉", "油": "油", "癒": "愈", "諭": "谕",
    "輸": "输", "唯": "唯", "優": "优", "友": "友", "有": "有",
    "勇": "勇", "幽": "幽", "悠": "悠", "郵": "邮", "雄": "雄",
    "誘": "诱", "融": "融", "与": "与", "予": "予", "余": "余",
    "誉": "誉", "預": "预", "幼": "幼", "用": "用", "羊": "羊",
    "洋": "洋", "曜": "曜", "葉": "叶", "陽": "阳", "養": "养",
    "抑": "抑", "欲": "欲", "翌": "翌", "翼": "翼", "羅": "罗",
    "裸": "裸", "来": "来", "頼": "赖", "雷": "雷", "落": "落",
    "絡": "络", "酪": "酪", "乱": "乱", "卵": "卵", "覧": "览",
    "欄": "栏", "利": "利", "裏": "里", "理": "理", "痢": "痢",
    "履": "履", "離": "离", "陸": "陆", "立": "立", "律": "律",
    "略": "略", "柳": "柳", "流": "流", "留": "留", "粒": "粒",
    "隆": "隆", "僚": "僚", "両": "两", "凌": "凌", "料": "料",
    "涼": "凉", "猟": "猎", "陵": "陵", "量": "量", "領": "领",
    "力": "力", "緑": "绿", "倫": "伦", "輪": "轮", "隣": "邻",
    "臨": "临", "瑠": "琉", "累": "累", "塁": "垒", "涙": "泪",
    "類": "类", "令": "令", "礼": "礼", "励": "励", "戻": "回",
    "例": "例", "霊": "灵", "麗": "丽", "暦": "历", "歴": "历",
    "列": "列", "劣": "劣", "烈": "烈", "裂": "裂", "廉": "廉",
    "恋": "恋", "練": "练", "連": "连", "錬": "炼", "呂": "吕",
    "炉": "炉", "路": "路", "露": "露", "老": "老", "労": "劳",
    "弄": "弄", "朗": "朗", "浪": "浪", "楼": "楼", "漏": "漏",
    "論": "论", "和": "和", "賄": "贿", "惑": "惑", "枠": "框",
    "湾": "湾", "腕": "腕",
    # ── 2026-11 补: opencc t2s 不认识、但日文标题里高频的日本新字体 ──
    # 桜 是日文标题里最常见的字之一(本库 27 条), 不转换的话搜"樱"一条都搜不到。
    # 込/辻/栃/畑/峠 是日本国字(中文没有对应字), 故意不转换。
    "桜": "樱", "髪": "发", "蔵": "藏", "澁": "涩", "顕": "显",
    "曽": "曾", "済": "济",
})

def _norm_cjk(s):
    """把繁体/日文汉字转简体, 用于变体匹配(东方↔東方)。"""
    if not s: return s
    out = s.translate(_JP_EXTRA)
    if _T2S is not None:
        try:
            out = _T2S.convert(out)
        except Exception:
            pass
    return out

# ===== 拼音检索: dongfang → 东方/東方 =====
try:
    from pypinyin import lazy_pinyin as _LAZY_PY
except Exception:
    _LAZY_PY = None

try:
    import jieba
except Exception:
    jieba = None

def _pinyin(s):
    """把中文转拼音全拼(小写, 支持繁体), 假名/英文原样保留。"""
    if not s or _LAZY_PY is None: return ""
    try:
        return "".join(_LAZY_PY(s)).lower()
    except Exception:
        return ""


# ============================================================ 【目录树】
# 本地媒体库的"按目录浏览"。
# 关键设计: 树是**从已加载的索引反推**出来的, 不去碰文件系统。
#   * 索引里每条都留着 _path(绝对路径, _pub 会剥掉, 永不下发前端),
#     拿 dirname 一串就能得到完整的目录结构;
#   * 好处: 目录里的条数 == 你翻进去能看到的条数, 不会有"显示 30 个实际 3 个";
#   * 代价: 没被扫进来的子目录不会出现在树上 —— 这是**诚实**的,
#     界面上会明说"只显示已收录的内容", 而不是造一个点进去 404 的假目录。
# 目录 id 一律用 local_media._make_id(路径) 的哈希, 前端拿不到也推不出绝对路径。

def _lm_plugin():
    return plugin_of("localmedia") or {}


def _lm_root_paths(plugin=None):
    """取 localmedia 配置里的根目录(兼容 str 与 {path,...} 两种写法)。"""
    p = plugin if plugin is not None else _lm_plugin()
    out = []
    for r in ((p.get("config") or {}).get("roots") or []):
        q = r.get("path") if isinstance(r, dict) else r
        if isinstance(q, str) and q.strip():
            try:
                out.append(os.path.abspath(os.path.expandvars(q.strip())))
            except Exception:
                pass
    return out


def _lm_tree():
    """构建目录树。返回 {dir_id: node}, 其中 node 含
    name/path/parent_id/files(直属)/count(递归)/bytes/cover(封面文件id)。

    每次调用都重建: 2587 条 × 平均 3 层祖先 = 不到 8000 次字典操作, 毫秒级。
    缓存反而会在"重扫后目录没更新"上出问题。
    """
    plugin = _lm_plugin()
    items = PLUGIN_DATA.get("localmedia") or []
    roots = _lm_root_paths(plugin)
    root_keys = {}
    for r in roots:
        root_keys[os.path.normcase(r)] = r

    try:
        import local_media as _lm
        mkid = _lm._make_id
    except Exception:
        mkid = lambda x: str(abs(hash(os.path.normcase(x))))

    nodes = {"": {"id": "", "name": "", "path": "", "parent": "", "files": 0,
                  "count": 0, "bytes": 0, "cover": "", "_bid": -1}}

    def _key(path):
        return os.path.normcase(path)

    def _ensure(dirpath):
        """保证 dirpath 及其所有祖先(直到所属 root)都在 nodes 里, 返回它的 key。"""
        if not dirpath:
            return ""
        k = _key(dirpath)
        if k in nodes:
            return k
        dname = os.path.basename(dirpath.rstrip("\\/")) or dirpath
        parent_path = os.path.dirname(dirpath)
        # 到达配置的根 / 到顶 / 父子相同(盘符) 就挂到虚拟根下
        if (k in root_keys or not parent_path or _key(parent_path) == k
                or (dirpath in roots)):
            pk = ""
        else:
            pk = _ensure(parent_path)
        nodes[k] = {"id": mkid(dirpath), "name": dname, "path": dirpath, "parent": pk,
                    "files": 0, "count": 0, "bytes": 0, "cover": "", "_bid": -1}
        return k

    for it in items:
        p = it.get("_path") or ""
        if not p:
            continue
        try:
            d = os.path.dirname(os.path.abspath(p))
        except Exception:
            continue
        k = _ensure(d)
        n = nodes.get(k)
        if not n:
            continue
        n["files"] += 1
        n["bytes"] += int(it.get("size") or 0)
        # 封面: 直属文件里挑 mtime 最新的一张图/一段视频
        if (it.get("kind") in ("image", "video")) and not it.get("zero"):
            try:
                bid = int(it.get("mtime") or 0)
            except Exception:
                bid = 0
            if bid > n["_bid"]:
                n["_bid"] = bid
                n["cover"] = str(it.get("id") or "")

    # 递归计数: 每个节点把自己的 files/bytes 加到所有祖先上。O(n × 深度)。
    # 虚拟根 "" 的 parent 也是 ""，所以循环**必须**在 pk 为空时停下，
    # 否则会在虚拟根上自转 64 次，把 total 累成十几万(踩过)。
    for k, n in list(nodes.items()):
        if not k:
            continue
        pk = n["parent"]
        guard = 0
        while pk and guard < 64:
            pn = nodes.get(pk)
            if pn is None:
                break
            pn["count"] += n["files"]
            pn["bytes"] += n["bytes"]
            pk = pn["parent"]
            guard += 1
    # 每个节点的 count/bytes 都含自己这一层
    for k, n in nodes.items():
        if k:
            n["count"] += n["files"]
    root = nodes[""]
    root["count"] = sum(n["count"] for k, n in nodes.items() if k and not n["parent"])
    root["bytes"] = sum(n["bytes"] for k, n in nodes.items() if k and not n["parent"])
    for n in nodes.values():
        n.pop("_bid", None)
    return nodes


def _lm_tree_lookup(dir_id):
    """目录 id -> (nodes, key)。找不到返回 (nodes, None)。"""
    nodes = _lm_tree()
    if not dir_id:
        return nodes, ""
    for k, n in nodes.items():
        if n.get("id") == str(dir_id):
            return nodes, k
    return nodes, None


def _lm_dirs_under():
    """{目录 id: 绝对路径} —— /api/search 的 dir 筛选用。"""
    return {n["id"]: n["path"] for k, n in _lm_tree().items() if k}


def _resolve_local(plugin, item_id):
    """把 (插件, 条目id) 解析成本地绝对路径。
    返回 str = 绝对路径(可用)；返回 str 且以错误信息给出时为错误 —— 这里约定:
    正常返回 (path) 字符串；出错返回 ("ERR:" + 原因)。调用方判断前缀。
    """
    if not plugin:
        return "ERR:插件不存在"
    if not plugin.get("enabled"):
        return "ERR:插件未启用"
    pid = plugin.get("id") or ""
    items = PLUGIN_DATA.get(pid) or []
    it = next((x for x in items if str(x.get("id")) == str(item_id)), None)
    if not it:
        return "ERR:条目不存在"
    path = it.get("_path") or ""
    if not path or not os.path.isfile(path):
        return "ERR:文件已不存在"
    # 二次校验: 必须仍在配置的目录内(防索引被改/目录被移出后越界)
    roots = (plugin.get("config") or {}).get("roots") or []
    try:
        import local_media as _lm
        if roots and _lm.safe_path(roots, path) is None:
            return "ERR:路径越界"
    except Exception:
        pass
    return path


def _set_windows_clipboard(text):
    """用 Win32 直接把文本放进剪贴板。不依赖 pyperclip 之类的第三方包。

    形状: GlobalAlloc(GMEM_MOVEABLE) -> GlobalLock -> memmove -> SetClipboardData。
    失败返回 False, 不抛异常 —— 剪贴板被别的程序占用是常事, 让上层决定提示。
    """
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.OpenClipboard.argtypes = [wintypes.HWND]
        u.OpenClipboard.restype = wintypes.BOOL
        u.EmptyClipboard.restype = wintypes.BOOL
        u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u.SetClipboardData.restype = wintypes.HANDLE
        u.CloseClipboard.argtypes = []
        k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k.GlobalAlloc.restype = wintypes.HGLOBAL
        k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k.GlobalFree.argtypes = [wintypes.HGLOBAL]
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        size = (len(text) + 1) * 2
        h = k.GlobalAlloc(GMEM_MOVEABLE, size)
        if not h:
            return False
        p = k.GlobalLock(h)
        if not p:
            k.GlobalFree(h)
            return False
        ctypes.memmove(p, ctypes.create_unicode_buffer(text), size)
        k.GlobalUnlock(h)
        if not u.OpenClipboard(None):
            k.GlobalFree(h)
            return False
        try:
            u.EmptyClipboard()
            if not u.SetClipboardData(CF_UNICODETEXT, h):
                k.GlobalFree(h)
                return False
        finally:
            u.CloseClipboard()
        return True
    except Exception as _e:
        try:
            print("设置剪贴板失败:", _e)
        except Exception:
            pass
        return False


# 安全模式下整源不可见的来源。
# 这些源整体是成人向 / 私人收藏，不按单条 isR18 判定 —— 单条数据里往往没有 R18 字段
# (iwara 没标、本地媒体库是个人文件)，以前靠 isR18 过滤会让它们照样露出来。
SAFE_HIDDEN_SOURCES = {"nhentai", "iwara", "localmedia", "18comic"}

def _pub(it, hl=None):
    """输出给前端前清洗内部 _ 索引字段, 附加高亮词列表。"""
    o = {k: v for k, v in it.items() if not k.startswith("_")}
    o["hl"] = hl or []
    # Pixiv 官方 R18 判断: xRestrict(0=安全,1=R18,2=R18G) + sl(敏感度 0-6)
    is_r18_xrestrict = it.get("xRestrict", 0) > 0
    is_r18_sl = it.get("sl", 0) >= 6
    r18_tags = {"r-18", "r-18g", "r18", "r18g"}
    tags = [t.strip().lower() if isinstance(t, str) else str(t).strip().lower() for t in it.get("tags") or []]
    is_r18_tag = any(t in r18_tags for t in tags)
    o["isR18"] = is_r18_xrestrict or is_r18_sl or is_r18_tag
    # isMasked: 作品被隐藏/删除
    img_url = it.get("url", "")
    is_masked_url = "limit_" in img_url or "common/images/" in img_url or not img_url
    o["isMasked"] = it.get("isMasked", False) or is_masked_url
    # 作品链接 —— 按来源分派。
    # pixiv: 由 id 拼 artworks 页(既有行为, 一个字都没改)
    # nhentai: 用数据里自带的 url(https://nhentai.net/g/<id>/), 缺失才回退拼接
    src = it.get("_source") or "pixiv"
    o["source"] = src
    # 整源是否属于「安全模式不可见」。前端提示条 + 安全过滤都用这个同一个判定,
    # 免得两边各写一份名单后对不上。
    o["srcSafeHidden"] = src in SAFE_HIDDEN_SOURCES
    # 手动隐藏(用户自己标的"安全模式不可见") —— 只是本地覆盖, 不动抓取数据
    try:
        o["manHidden"] = _hid_key(src, o.get("id", "")) in _HIDDEN_IDS
    except Exception:
        o["manHidden"] = False
    # 手工标签(用户自己打的) —— 卡片上显示, 也能按它搜
    try:
        o["mtags"] = mtag_of(src, o.get("id", ""))
    except Exception:
        o["mtags"] = []
    if src == "iwara":
        o["url"] = it.get("url") or f"https://www.iwara.tv/video/{o['id']}"
        # 查看器用封面图(现阶段=卡片同款小图, 见 viewer_img_for_iwara)
        o["origUrl"] = _iwara_image_url(it, "card")
        # iwara 混合内容, 数据里没有 R18/安全的区分字段 → 不硬标 R18,
        # 否则安全模式下整个标签页会空掉(而它明明有正常内容)。
        o["isR18"] = False
        o["isMasked"] = False
        return o
    if src == "nhentai":
        o["url"] = it.get("url") or f"https://nhentai.net/g/{o['id']}/"
        # 查看器用封面图(cover.webp 比 thumb.webp 清晰, 实测 58KB vs 35KB)
        o["origUrl"] = _nhentai_cover_url(it) or ""
        # nhentai 全站是成人内容, 无 R18/安全的区分字段 → 一律标 R18。
        # 安全模式开启时会被过滤掉, 前端在该标签页给出明确提示(不是静默空列表)。
        o["isR18"] = True
        o["isMasked"] = False
        return o
    if src not in ("pixiv", "nhentai", "iwara"):
        # 插件源(本地媒体库等): 没有外站链接, 打开/定位走 /api/local/* 动作。
        # 绝不能落到下面的 pixiv 分支 —— 否则本地文件会拼出一个 pixiv.net 死链。
        o["url"] = it.get("url") or ""
        o["origUrl"] = ""
        o["isR18"] = bool(it.get("isR18", False))
        o["isMasked"] = False
        return o
    o["origUrl"] = img_url  # 原图/大图 URL(查看器用); isMasked 判断已在上面用过 img_url
    o["url"] = f"https://www.pixiv.net/artworks/{o['id']}"
    return o

def _analyze_terms(terms):
    """【单一分析器】把查询里的每个词分析成 (原文, 归一形), 一次算好。

    为什么必须在这里集中算: 简繁/日文汉字的转换(opencc t2s)每次约几微秒,
    放进"每个词 × 每 1 万条"的双重循环里会把搜索拖到秒级。这里是
    "词数" 次, 不是 "词数 × 条目数" 次。

    为什么需要它: 库里的标题大多是日文/繁体写法(实测 1967/9431 = 20.9% 的
    标题含异体字), 而用户打字是简体。原来的布尔预筛只拿**原文**去比,
    于是「間桐桜 制服」这种组合直接在预筛就全被丢掉 —— 单词搜同一个词却
    能中(那条路走的是归一域)。同一个查询, 两个匹配器, 两套规则, 就是这个 bug。
    """
    out = []
    for t in terms:
        t = (t or "").strip().lower()
        if not t:
            continue
        out.append((t, _norm_cjk(t).lower()))
    return out


def _pre_hit(it, ana):
    """布尔预筛的单次判定。ana = (原文, 归一形)。

    判定域: 原文 / 罗马音字段 / 拼音字段 / 归一化字段。
    最后一个域是本次新增 —— 它才是"简繁变体在多个词同时出现时"的救援路径。
    """
    raw, norm = ana
    if raw in it.get("_search", ""):
        return True
    if raw in it.get("_search_rom", ""):
        return True
    if raw in it.get("_search_py", ""):
        return True
    if norm and norm in it.get("_norm", ""):
        return True
    return False


def _seg_query(q_lower):
    """jieba 分词: 无空格的中文组合词(东方灵梦→东方+灵梦)切成词, 供 AND 匹配。"""
    if jieba is None or not q_lower:
        return []
    try:
        return [s for s in jieba.lcut(q_lower) if len(s) >= 2 and not s.isspace() and not s.isascii()]
    except Exception:
        return []

# 预热 jieba 词典, 避免第一次搜索卡顿
if jieba is not None:
    try:
        jieba.initialize()
    except Exception:
        pass

def _hl_variant(title, q_norm):
    """标题通过简繁变体命中时, 找出标题里对应的原文片段用于高亮(校验索引对齐)。"""
    try:
        title = title or ""
        norm = _norm_cjk(title).lower()
        i = norm.find(q_norm)
        if i < 0:
            return []
        j = i + len(q_norm)
        if j <= len(title) and _norm_cjk(title[i:j]).lower() == q_norm:
            return [title[i:j]]
    except Exception:
        pass
    return []

# 音译同义词组: 组内任意写法(中文音译/日文原名/罗马字)命中都算
# 例: 琪露诺 = 琦露诺 = チルノ = Cirno; 搜任何一个都能带出同组所有作品
_HOMOPHONE_GROUPS = [
    ["琪露诺", "琦露诺", "奇露诺", "チルノ", "cirno"],
    ["灵梦", "霊夢", "れいむ", "reimu"],
    ["魔理沙", "霧雨魔理沙", "まりさ", "marisa"],
    ["芙兰朵露", "フランドール", "flandre"],
    ["蕾米莉亚", "レミリア", "remilia"],
    ["帕秋莉", "パチュリー", "patchouli"],
    ["幽幽子", "幽々子", "ゆゆこ", "yuyuko"],
    ["八云紫", "八雲紫", "ゆかり", "yukari"],
    ["琪亚娜", "キアナ", "kiana"],
    ["布洛妮娅", "ブローニャ", "bronya"],
]
# 构建 写法→整组 映射(搜组内任意写法都拿到整组)
_HOMO_MAP = {}
for _grp in _HOMOPHONE_GROUPS:
    _forms = [
        {"raw": _w, "low": _w.lower(), "py": _pinyin(_w).lower(), "rom": romanize(_w).lower()}
        for _w in _grp
    ]
    for _w in _grp:
        _HOMO_MAP.setdefault(_w.lower(), _forms)

def _get_homophones(q_lower):
    """返回 q 命中的音译同义词组(整组 forms), 无则 None。
    优先整词匹配(琪露诺→整词命中), 再退化到 jieba 分词(东方灵梦→灵梦)。"""
    if not q_lower:
        return None
    if q_lower in _HOMO_MAP:
        return _HOMO_MAP[q_lower]
    for w in (_seg_query(q_lower) or []):
        if w.lower() in _HOMO_MAP:
            return _HOMO_MAP[w.lower()]
    return None

def _tok_prefix_hit(term, text):
    """term 是否在 text 里以"词首"出现。

    词首 = 前一个字符不是 ASCII 字母/数字。为什么要这个: 作者名里藏着大量
    编号式短串(ajib4401 / Mark1111014 / numeron01), 拿 "01" 去比任意子串
    会把这些人的整批作品翻出来 —— 用户搜个编号, 结果冒出一堆画师。
    CJK 相邻不拦: 作者名「魔法少女azusa」搜 azusa 应该能中。
    """
    if not term:
        return False
    start = 0
    while True:
        i = text.find(term, start)
        if i < 0:
            return False
        if i == 0:
            return True
        prev = text[i - 1]
        if not (prev.isascii() and prev.isalnum()):
            return True
        start = i + 1


def _author_hit(it, anas):
    """作者档判定: ASCII 词要求词首命中, CJK 词允许子串(中文名本来就短)。"""
    for raw, norm in anas:
        if raw.isascii():
            if not (_tok_prefix_hit(raw, it.get("_author", ""))
                    or _tok_prefix_hit(raw, it.get("_author_rom", ""))):
                return False
        else:
            if not (norm and norm in it.get("_author_norm", "")):
                return False
    return True


def _anas_all_hit(it, anas, norm_field="_norm", py_field="_search_py", rom_field="_search_rom"):
    """逐词判定: 每个词都在自己该查的域里命中。

    CJK 词 → 归一化字段(norm_field);ASCII 词(拼音/罗马字)→ 拼音域或罗马音域。
    分域而不是"一个字段全查", 是为了不让拼音串在中文子串里误命中
    (yihuan 在 _norm 里永远查不到;反之汉字在拼音串里也查不到)。
    """
    for raw, _norm in anas:
        if raw.isascii():
            if not (raw in it.get(py_field, "") or raw in it.get(rom_field, "")):
                return False
        else:
            if not (_norm and _norm in it.get(norm_field, "")):
                return False
    return True


def _match_score(it, q_lower, q_norm, q_rom, q_py, words, aliases=None, kana_roms=None, seg_words=None, homophones=None, term_anas=None):
    """对单个条目打分排序。返回 (score, hitsrc, hl) 或 None(不命中)。
    score 越大越相关; hl 为前端高亮词(拼音/罗马音命中原词未必出现, 不高亮)。
    命中优先级: 标题原文 > 全字段原文 > 分词AND > 别名 > 简繁变体(标题) > 简繁变体(全字段)
               > 拼音(标题,含音译同音) > 拼音(全字段) > 假名罗马音 > 音译同义词组 > 跨语言 fuzzy
    """
    if not q_lower:
        return (0, "exact", [])
    t_search = it.get("_search", "")
    t_title = (it.get("title") or "").lower()
    t_norm = it.get("_norm", "")
    t_norm_title = it.get("_norm_title", "")
    t_search_py = it.get("_search_py", "")
    t_title_py = it.get("_title_py", "")
    t_search_rom = it.get("_search_rom", "")
    raw_title = it.get("title") or ""
    wl = [w.lower() for w in words]
    # 1) 标题原文精确子串(最相关)
    if q_lower in t_title:
        return (100, "exact", [q_lower])
    # 2) 全字段原文: 每个词都命中
    if all(w in t_search for w in wl):
        return (90, "exact", wl)
    # 2b) 分词匹配: 无空格组合词 全部命中(东方灵梦 → 东方+灵梦)
    if seg_words and len(seg_words) >= 2 and all(s in t_search for s in seg_words):
        return (88, "exact", seg_words)
    # 3) 别名命中: 东方 → touhou project(同义词, 高亮实际命中的别名)
    if aliases:
        al = [a for a in aliases if a.lower() in t_search]
        if al:
            return (85, "exact", al)
    # 4) 简繁/日文汉字变体: 标题 (东方↔東方)
    if q_norm and q_norm in t_norm_title:
        return (80, "exact", _hl_variant(raw_title, q_norm))
    # 5) 简繁/日文汉字变体: 全字段
    if q_norm and q_norm in t_norm:
        return (70, "exact", _hl_variant(raw_title, q_norm))
    # 5b) 【新增】逐词归一命中: 每个词各自在自己的域里命中(不必在原文里连在一起)。
    #     这条是「間桐桜 制服」这类"异体词 + 普通词"组合的评分出口。
    #     放在第 5 层之后: 前面命中过的条目分数一个字都不变, 不会打乱既有排序。
    if term_anas and len(term_anas) >= 2 and _anas_all_hit(it, term_anas, "_norm"):
        _hl = []
        for _r, _n in term_anas:
            _hl.extend(_hl_variant(raw_title, _n))
        return (69, "exact", _hl)
    # 5c) 【新增】逐词归一命中 + 全部落在标题里(比 5b 强一档)
    if term_anas and len(term_anas) >= 2 and _anas_all_hit(it, term_anas, "_norm_title"):
        _hl2 = []
        for _r, _n in term_anas:
            _hl2.extend(_hl_variant(raw_title, _n))
        return (79, "exact", _hl2)
    # 6) 拼音/音译: 标题 (dongfang→东方, 琪露诺→琦露诺 同音)
    if q_py and q_py in t_title_py:
        return (75, "py", [])
    # 7) 拼音/音译: 全字段
    if q_py and q_py in t_search_py:
        return (65, "py", [])
    # 8) 假名罗马音整串
    if q_rom and q_rom in t_search_rom:
        return (60, "rom", [])
    # 8b) 假名片段单独匹配(如 アズサ→azusa)
    if kana_roms and any(kr and kr in t_search_rom for kr in kana_roms):
        return (60, "rom", [])
    # 8c) 音译同义词组: 琪露诺→チルノ/cirno/琦露诺 (中文译名↔日文原名↔罗马字)
    if homophones:
        for hp in homophones:
            if hp["low"] and hp["low"] in t_search:
                return (55, "exact", [hp["raw"]])
            if hp["rom"] and hp["rom"] in t_search_rom:
                return (55, "exact", [hp["raw"]])
            if hp["py"] and len(hp["py"]) >= 2 and hp["py"] in t_search_py:
                return (55, "exact", [hp["raw"]])
    # 8d) 作者名命中 —— 最低一档, 只在上面所有域都没中时才兜底。
    #     为什么放最低: 搜"水着"时不该因为某作者叫"水着大好き"就把他的全部作品
    #     混进结果; 但搜"Oyari Ashito"这种纯作者名时, 标题里本来就不会有,
    #     没有这一层就永远是 0 条。作者名单独成域, 所以不会污染既有排序。
    #     长度 >= 2 才生效: 单字符("a"、"樱")去比作者拼音串会造一堆噪声。
    if term_anas and all(len(r) >= 2 for r, _n in term_anas):
        if _author_hit(it, term_anas):
            _an = it.get("author") or it.get("userName") or it.get("user") or ""
            return (45, "author", [_an] if _an else [])
    # 9) 跨语言 fuzzy: 仅标题含假名 + 单关键词 + 查询本身也含假名(避免中文汉字编辑距离误判)
    if q_rom and len(words) == 1 and _re.search(r'[\u3040-\u30ff]', raw_title) and _re.search(r'[\u3040-\u30ff]', q_lower):
        if fuzzy_roman_match(q_rom, it.get("_title_rom", "")):
            return (50, "fuzzy", [])
    return None

def edit_distance(a, b):
    """朴素编辑距离(小串用)。"""
    if a == b: return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > 2 and min(la, lb) == 0: return max(la, lb)
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0]*lb
        for j in range(1, lb + 1):
            cur[j] = min(cur[j-1]+1, prev[j]+1, prev[j-1] + (a[i-1]!=b[j-1]))
        prev = cur
    return prev[lb]

def fuzzy_roman_match(query_rom, title_rom):
    """罗马音宽松匹配:跨语言同题(如 plana ↔ purana)。"""
    if not query_rom or not title_rom: return False
    q, t = query_rom, title_rom
    # 1) 直接包含
    if q in t: return True
    # 2) 按空白拆分后,任一 token 编辑距离小
    qtoks = q.split()
    ttoks = t.lower().split()
    for qt in qtoks:
        if len(qt) < 3: continue
        for tt in ttoks:
            if len(tt) < 3: continue
            if abs(len(qt)-len(tt)) <= 2 and edit_distance(qt, tt) <= 2:
                return True
    return False

# 代理 + pximg 下载需 Referer 头
#
# ⚠️ 这里曾有 pysocket.socket = pysocks.socksocket 的全局 socket 劫持(v1.0.0 遗留),
# 现已移除。原因: 它把全进程的 socket 都换成 SOCKS5 直连 10808, 而我们的
# 下载代码又通过 urllib.request.getproxies() 读到系统代理(同样是 10808),
# 于是 HTTP CONNECT 走 10808 → 底层 socket 再走 SOCKS 10808 = 双重代理,
# 请求永远打不通(实测: 移除前 12s 超时, 移除后 1.4s 成功)。
# 走代理的功能由 urllib 的 ProxyHandler 承担, 无需在 socket 层再做一次。
#
# 回退: 系统未配代理但本机有 SOCKS 时(纯 SOCKS 环境), 显式走 socks5。
_SOCKS_FALLBACK = ("127.0.0.1", 10808)

def _pximg_proxies():
    """返回 pximg 下载应使用的代理字典。

    优先系统代理(HTTP CONNECT, 与 curl -x http://… 行为一致);
    系统没配但本机 SOCKS 端口在听 → 回退到 socks5(需 PySocks)。
    """
    try:
        pr = urllib.request.getproxies()
        if pr and (pr.get("https") or pr.get("http")):
            return pr
    except Exception:
        pass
    # 纯 SOCKS 环境回退
    try:
        h, p = _SOCKS_FALLBACK
        s = pysocket.create_connection((h, p), timeout=0.6)
        try:
            s.close()
        except Exception:
            pass
        return {"http": f"socks5h://{h}:{p}", "https": f"socks5h://{h}:{p}"}
    except Exception:
        return {}

def norm_tags(tags):
    out = []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, dict): out.append(t.get("tag", ""))
            elif isinstance(t, str): out.append(t)
    elif isinstance(tags, str):
        out = [tags]
    return out

def _load_pixiv_data():
    """加载 pixiv 收藏数据。优先用户数据 bookmarks.json, 缺失则回退示例数据 demo_data.json。"""
    path = DATA
    fell_back = False
    if not os.path.exists(path):
        if os.path.exists(DEMO_DATA):
            path = DEMO_DATA
            fell_back = True
        else:
            # 两者都没有: 返回空列表(界面会提示先导出或放置数据)
            return [], 0.0
    return json.load(open(path, encoding="utf-8")), os.path.getmtime(path)

BOOKMARKS, BOOKMARKS_LOAD_TIME = _load_pixiv_data()

def get_data_src():
    """动态判断当前数据源: 导入后 bookmarks.json 出现要从 demo 切到 user"""
    if not os.path.exists(DATA) or os.path.getsize(DATA) < 100:
        return "demo"
    return "user"

_data_src = get_data_src()  # 初始值(兼容旧引用)
import threading as _t
PIXIV_LOCK = _t.Lock()
# 预计算每幅的可检索映射:
# _title_rom: 标题假名→罗马音(跨语言)
# _search:    标题+标签+说明 原文串
# _search_rom: 同上 假名→罗马音
#
# ⚠️ 这套逻辑原本在三个地方各写了一遍(启动加载 / 热重载 / 插件源),
#    加一个新域(作者)时漏掉其中一处, 表现就是"插件源能搜作者、pixiv 不能",
#    而且从代码里看不出差异 —— 三份一模一样的 7 行 setdefault。
#    现在统一到这里, 加域只改一个地方。
def _index_item(it):
    """给单条作品补全部可检索域。三条索引路径都调它。"""
    title = it.get("title") or ""
    tags = " ".join(norm_tags(it.get("tags")))
    # 简介字段名各源不一致: pixiv 用 description, 18comic 用 desc。
    # 之前只读 description → 18comic 抓到简介也进不了索引(它的 desc 恒为空,
    # 所以一直没被发现)。两个名字都认。
    desc = it.get("description") or it.get("desc") or ""
    alt = it.get("alt") or it.get("_alt") or ""   # _alt: 壁纸工程简介, 只进索引不下发
    # 作品系列(series) / 登场人物(chars): 18comic/nhentai 详情页才有, 是列表。
    # 属于内容本体(不是作者那种"身份"), 所以直接进全字段串 —— 搜「Overlord」
    # 能搜出改编同人本, 搜「十六夜咲夜」能搜出人物出场的那几本。
    _se, _ch = it.get("series"), it.get("chars")
    series = " ".join(_se) if isinstance(_se, list) else (_se or "")
    chars = " ".join(_ch) if isinstance(_ch, list) else (_ch or "")
    raw = " ".join(x for x in (title, tags, desc, alt, series, chars) if x)
    it.setdefault("_title_rom", romanize(title).lower())
    it.setdefault("_search", raw.lower())
    it.setdefault("_search_rom", romanize(raw).lower())
    it.setdefault("_norm", _norm_cjk(raw).lower())
    it.setdefault("_norm_title", _norm_cjk(title).lower())
    it.setdefault("_search_py", _pinyin(raw).lower())
    it.setdefault("_title_py", _pinyin(title).lower())
    # ── 作者域 (v1.6.8) ──
    # pixiv 叫 userName / 漫画站叫 author / iwara 叫 user —— 三个名字一个概念。
    # 单独建域而不是塞进 _search: 塞进去会让"作者名里恰好含某个词"的作品
    # 混进普通关键词结果(比如作者叫「水着大好き」), 把既有排序污染掉。
    # 独立域 + 独立低分档 = 只有别的域都匹配不上时才靠作者兜底。
    _a = (it.get("userName") or it.get("author") or it.get("user")
          or it.get("artist") or "")
    it.setdefault("_author", _a.lower())
    it.setdefault("_author_norm", _norm_cjk(_a).lower())
    it.setdefault("_author_py", _pinyin(_a).lower())
    it.setdefault("_author_rom", romanize(_a).lower())


for it in BOOKMARKS:
    _index_item(it)
print(f"加载 {len(BOOKMARKS)} 幅书签(标题/标签/说明全字段索引 + 跨语言)")
# ===== 同人本/漫画标题结构解析 =====
# 这类站点的标题是结构化串, 但抓取时被压成一行:
#   [汉化组] (C93) [サークル (作者)] 作品名 (原作) [中国翻訳] [DL版]
#   [作者] 作品名 (レーベル)
# 作者名就在里面, 只是没被拆出来 —— 于是 author 字段 0% 有值, 搜作者只能靠
# 整串子串碰巧命中, 也没法在界面上显示"这是谁画的"。
#
# 规则(按优先级, 都是显式的):
#   1) 含 汉化/翻译/掃圖/嵌字/DL版/语言标记 的括号 → 不是作者, 跳过
#   2) (C93) (例大祭) (COMIC LO 2017年7月号) 这类场次/杂志 → 记 event, 不是作者
#   3) 剩下第一个 [xxx] → 作者/社团; 若形如 [社团 (作者)] → 括号里是作者
#   4) 末尾的 (yyy) → 原作/系列
_GROUP_SKIP = (
    "汉化", "漢化", "翻译", "翻譯", "扫图", "掃圖", "嵌字", "修图", "修圖",
    "润色", "校對", "校对", "個人", "个人", "联合", "聯合", "同人",
    "dl版", "中国", "中文", "無修正", "无修正", "無碼", "无码",
    "chinese", "english", "digital", "ongoing", "complete", "decensored",
)
_EVENT_RE = _re.compile(
    r'^(?:C\d{2,3}|例大祭|コミティア|コミケ|とら祭り|サンクリ|紅楼夢|'
    r'COMIC\s*\S*|メガストア|二次元ドリーム|\d{4}年\d{1,2}月号)',
    _re.I)


def _parse_doujin_title(title):
    """从同人本/漫画标题里拆出 社团/作者/场次/原作。

    返回 dict(可能全空)。**只做无损提取** —— 原文一个字都不改, 拆出来的只是
    额外的可检索/可显示字段。解析不出来的就留空, 不猜。
    """
    out = {"group": "", "artist": "", "event": "", "series": ""}
    if not title:
        return out
    # 最外层方括号与小括号, 按出现顺序
    brs, par = [], []
    i, n = 0, len(title)
    while i < n:
        c = title[i]
        if c == "[":
            j = title.find("]", i + 1)
            if j == -1:
                break
            brs.append(title[i + 1:j].strip())
            i = j + 1
        elif c == "(":
            j = title.find(")", i + 1)
            if j == -1:
                break
            par.append(title[i + 1:j].strip())
            i = j + 1
        else:
            i += 1

    def _skip(s):
        low = s.lower()
        return any(k in low for k in _GROUP_SKIP) or bool(_EVENT_RE.match(s))

    # 场次
    for p in par:
        if _EVENT_RE.match(p):
            out["event"] = p
            break
    # 作者: 第一个"不是汉化组/不是场次"的方括号
    for _idx, b in enumerate(brs):
        if _skip(b):
            continue
        inner = _re.search(r'\(([^()]+)\)', b)
        if inner:                       # [サークル (作者)]
            out["group"] = b[:inner.start()].strip()
            out["artist"] = inner.group(1).strip()
        else:
            # 紧跟着还有一个方括号、且也不是汉化组 → 约定为 [社团][作者]
            # 例: [風的工房][アズマサワヨシ] → 社团 風的工房 / 作者 アズマサワヨシ
            nxt = brs[_idx + 1] if _idx + 1 < len(brs) else ""
            if nxt and not _skip(nxt) and not _EVENT_RE.match(nxt):
                out["group"] = b
                out["artist"] = nxt
            else:
                out["artist"] = b        # [作者] 作品名
        break
    # 原作/系列: 最后一个"不是场次/不是汉化组"的小括号
    for p in reversed(par):
        if _EVENT_RE.match(p) or _skip(p):
            continue
        # [Xration (mil)] 里的 (mil) 是作者, 不是原作
        if out["artist"] and p == out["artist"]:
            continue
        out["series"] = p
        break
    return out


def _build_pixiv_index(bookmarks):
    """对书签列表重建可检索索引字段。逻辑在 _index_item 里, 这里只是循环。"""
    for it in bookmarks:
        _index_item(it)


# ═══════════════════════════════════════════════════════════════════
# 多源支持 (v1.4.0): nhentai 独立数据源
#
# 设计原则: 各源数据**分开存**, 互不干扰。
#   pixiv   → data/bookmarks.json   (既有, 本次不改动任何既有数据)
#   nhentai → data/nhentai.json     (新增)
# 内存里各自一个列表, 由 source_items(name) 按名字取。
#
# 为什么不合并成一张大表:
#   1) 两站字段语义不同 —— xRestrict / bookmarkId / coltag / aiType 是
#      pixiv 独有概念, 硬塞进同一 schema 会污染 pixiv 侧所有既有逻辑
#      (R18 判定、收藏夹分类、按收藏时间排序全部依赖这些字段);
#   2) 单独重抓某一源时不会牵连另一源的数据;
#   3) 用户明确要求分开存。
#
# 来源标记用 `_source` 字段(下划线开头 = 内部字段, _pub() 不会直接吐给前端),
# 由 _pub() 显式转成 o["source"] 下发。默认值 "pixiv" 保证旧数据零改动。
# ═══════════════════════════════════════════════════════════════════
NHENTAI_DATA = os.path.join(OUT, "nhentai.json")

def _load_nhentai_data():
    """加载 nhentai 收藏。文件不存在 → 空列表(界面该源显示 0 条, 不是报错)。"""
    if not os.path.exists(NHENTAI_DATA):
        return [], 0.0
    try:
        raw = json.load(open(NHENTAI_DATA, encoding="utf-8"))
    except Exception as e:
        print(f"nhentai 数据读取失败: {e!r}")
        return [], 0.0
    out = []
    for w in (raw if isinstance(raw, list) else []):
        gid = str(w.get("id") or "").strip()
        if not gid:
            continue
        out.append({
            "id": gid,
            "title": w.get("title") or "",
            "thumb": w.get("thumb") or "",
            "url": w.get("url") or f"https://nhentai.net/g/{gid}/",
            "lang": w.get("lang") or "",
            "_source": "nhentai",
        })
    return out, os.path.getmtime(NHENTAI_DATA)

NHENTAI, NHENTAI_LOAD_TIME = _load_nhentai_data()

# ── iwara ───────────────────────────────────────────────────────────
# 与 nhentai 的区别(决定了管线简单得多):
#   · 缩略图 i.iwara.tv 是**直连可达的 CDN**, 不需要代理、不需要 token
#     (api.iwara.tv 反而被 Cloudflare 挡着, 返回 "Just a moment..." 403)
#   · 数据里自带完整封面 URL, 不需要从 id 推导
#   · 只有 220x160 的小图用于卡片(用户选择"先用小图");
#     CDN 上另有 original/<uuid>/thumbnail-01.jpg 可达 1920x1080,
#     但最大单张 6.6MB, 现阶段不启用 —— 将来要升级只改 _iwara_image_url 一处
IWARA_DATA = os.path.join(OUT, "iwara.json")

def _load_iwara_data():
    """加载 iwara 收藏。文件不存在 → 空列表(该源显示 0 条, 不是报错)。

    列表顺序即 JSON 里的顺序 —— 也就是当初抓取的顺序(用户要求按抓取顺序排,
    不重排、不排序, 原样保留)。
    """
    if not os.path.exists(IWARA_DATA):
        return [], 0.0
    try:
        raw = json.load(open(IWARA_DATA, encoding="utf-8"))
    except Exception as e:
        print(f"iwara 数据读取失败: {e!r}")
        return [], 0.0
    out = []
    for w in (raw if isinstance(raw, list) else []):
        wid = str(w.get("id") or "").strip()
        if not wid:
            continue
        slug = (w.get("slug") or "").strip()
        # 跳转 URL: 有 slug 用完整路径(对 SEO 友好、站点也认),
        # 没有 slug(460 条里有 65 条)就用 /video/<id> —— 实测同样 200
        url = w.get("url") or (f"https://www.iwara.tv/video/{wid}"
                               + (f"/{slug}" if slug else ""))
        out.append({
            "id": wid,
            "title": w.get("title") or "",
            "thumb": w.get("thumb") or "",
            "url": url,
            "user": w.get("user") or "",
            "views": w.get("views") or "",
            "likes": w.get("likes") or "",
            "duration": w.get("duration") or "",
            "slug": slug,
            "_source": "iwara",
        })
    return out, os.path.getmtime(IWARA_DATA)

IWARA, IWARA_LOAD_TIME = _load_iwara_data()

def _build_source_index(items):
    """给任意源的作品补可检索字段。

    与 pixiv 共用同一套索引(_index_item), 这样几个源在同一个搜索框里行为完全一致。
    唯一多出来的一步: 漫画站/同人本的 author 字段常年是空字符串,
    而作者名就写在标题里([汉化组] (C93) [社团 (作者)] 作品 (原作)),
    所以在索引前先从标题结构里解析一次。只填不覆盖, 解析不出就留空 —— 不猜。
    """
    for it in items:
        if not (it.get("author") or it.get("artist")):
            _pr = _parse_doujin_title(it.get("title") or "")
            if _pr["artist"]:
                it["author"] = _pr["artist"]
            if _pr["group"]:
                it.setdefault("group", _pr["group"])
            if _pr["series"]:
                it.setdefault("series", _pr["series"])
            if _pr["event"]:
                it.setdefault("event", _pr["event"])
        _index_item(it)

_build_source_index(NHENTAI)

# iwara 的"标签"就是作者名 —— 把 user 塞进 tags 位置,
# 这样现有索引会把作者名也建进去, 搜作者名就能出结果, 零额外代码。
for _it in IWARA:
    if _it.get("user"):
        _it["tags"] = [_it["user"]]
_build_source_index(IWARA)

# 已注册的源。顺序即前端标签页顺序。
# v1.22.16: nhentai / iwara 已改为插件(见 DEFAULT_PLUGINS), 这里只剩永远存在的 pixiv。
# 后果: 没添加任何插件时 real_sources() == ("pixiv",) → active_sources() 不插「全局」。
SOURCES = ("pixiv",)
SOURCE_LABEL = {"pixiv": "Pixiv", "nhentai": "nhentai", "iwara": "iwara"}

# 全局源: 不是一个真实数据源, 而是"把当前所有已启用源合并成一条流"。
# 实现上它没有自己的数据文件 —— 只在两处特殊对待:
#   1. /api/search 里 source=all 时把各源交错合并成一个池
#   2. /api/sources 里多一行(总数 = 各源之和), 前端就自动多一个标签页
GLOBAL_SOURCE = "all"
GLOBAL_LABEL = "全局"
SOURCE_FILE = {}   # v1.22.16: nhentai/iwara 的 data_file 改由插件 config 决定, 不在这里登记

# ===== 插件系统 (B1: 插件 = source 架构里多一个源) =====
# 设计要点:
#   1. 插件不新造第二套切换逻辑 —— 启用一个插件, 就是 /api/sources 多一项、
#      src-tabs 多一个标签页、/api/search?source=<pid> 多一条分发路径。
#      这样插件源和 pixiv/nhentai/iwara 在前端行为完全一致(同一套筛选栏/卡片墙/行操作)。
#   2. 插件默认全部关闭, 未启用时对既有三源零影响(不加载、不出现在 SOURCES)。
#   3. 数据存内存 PLUGIN_DATA, 配置文件 plugins.json 持久化到 APP_DATA。
import copy as _copy

PLUGIN_CONFIG_FILE = os.path.join(APP_DATA, "plugins.json")
PLUGIN_DATA = {}          # {plugin_id: [items]}
PLUGIN_LIST = []          # 有序列表, 顺序即前端标签页顺序
PLUGIN_STATS = {}         # {plugin_id: 扫描统计, 供 /api/local/stats 与标签页角标}
PLUGIN_ERR = {}           # {plugin_id: 加载错误信息}
_PLUGIN_MTIME = {}        # {plugin_id: 数据文件 mtime} 内置型(nhentai/iwara)热重载用
_TRASH_TOKENS = {}        # {token: (pid, 过期时间戳)}  清理确认用

# 插件条目的扩展字段: _normalize_item 默认只保留标准字段,
# 但本地媒体库要用 size/mtime/kind/zero 做筛选排序, 所以显式白名单放行。
PLUGIN_EXTRA_FIELDS = ("size", "mtime", "ext", "kind", "zero",
                       # 详情页才有的结构化字段(v1.6.9): 白名单不放行就会被
                       # _normalize_item 静默丢掉, 表现为"数据文件里有、搜不到"。
                       "series", "chars", "pages", "date", "uploader",
                       "author_src", "isR18")

# ===== 本地媒体库标题表 (Telegram 正文) =====
# 本地文件名常常是 Telegram Desktop 自动命名的(0gwi4sw..._720p.mp4 / photo_10_2026-10-31_...jpg),
# 看不出内容。这张表由收藏源导出的数据比对生成, 键是本地文件名,
# 值是该文件在 Telegram 原始消息里的正文 —— 扫描时挂到条目 title 上。
# 文件不存在 = 用户没做过这一步, 一切照旧用文件名, 绝不报错。
LOCAL_TITLES_FILE = os.path.join(APP_DATA, "localmedia_titles.json")
_LOCAL_TITLES = {}          # {小写文件名: 标题}
_LOCAL_TITLES_MTIME = -1.0  # 用来判断磁盘上的表是否被重新生成过


def reload_local_titles(force=False):
    """读标题表进内存。文件没变就跳过(mtime 缓存), 变了自动重读。

    任何异常都只清空内存表并记一条日志 —— 标题只是锦上添花,
    绝不能因为它读失败就让本地媒体库整个不可用。
    """
    global _LOCAL_TITLES, _LOCAL_TITLES_MTIME
    try:
        mt = os.path.getmtime(LOCAL_TITLES_FILE)
    except OSError:
        if _LOCAL_TITLES:
            print("[local-titles] 标题表已移除, 回退到文件名")
        _LOCAL_TITLES = {}
        _LOCAL_TITLES_MTIME = -1.0
        return 0
    if not force and mt == _LOCAL_TITLES_MTIME:
        return len(_LOCAL_TITLES)
    try:
        with open(LOCAL_TITLES_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        tbl = raw.get("titles") if isinstance(raw, dict) else None
        if not isinstance(tbl, dict):
            raise ValueError("标题表结构不对(缺 titles)")
        out = {}
        for name, v in tbl.items():
            t = v.get("title") if isinstance(v, dict) else v
            if isinstance(t, str) and t.strip():
                out[name.lower()] = t.strip()
        _LOCAL_TITLES = out
        _LOCAL_TITLES_MTIME = mt
        print(f"[local-titles] 载入 {len(out)} 条标题")
        return len(out)
    except Exception as e:
        print(f"[local-titles] 读取失败, 回退到文件名: {e!r}")
        _LOCAL_TITLES = {}
        _LOCAL_TITLES_MTIME = -1.0
        return 0


def local_title_of(filename):
    """按文件名取 Telegram 正文标题; 没有就返回空串。"""
    if not filename:
        return ""
    return _LOCAL_TITLES.get(filename.lower(), "")


# ===== 本地媒体库"收藏时间"表 (Telegram 导出) =====
# 为什么单独要它: 本地媒体库排序用的是文件 mtime, 但 Telegram 下载回来的文件
# mtime 是**原视频的日期**(2024 年的视频 2026 年才收藏), 不是收藏时间 —— 按
# mtime 排看起来就是乱的。收藏时间表从源导出数据抽出 {文件名: 收藏时间},
# 扫描时挂到 tgdate 上, 「最新/最旧优先」就按它排。
# 文件不存在 / 读失败 = 全部 tgdate=0 → 自动回退到 mtime, 一切照旧。
LOCAL_DATES_FILE = os.path.join(APP_DATA, "localmedia_dates.json")
_LOCAL_DATES = {}
_LOCAL_DATES_MTIME = -1.0


def reload_local_dates(force=False):
    """读收藏时间表。异常只清空内存表, 不影响本地媒体库可用性。"""
    global _LOCAL_DATES, _LOCAL_DATES_MTIME
    try:
        mt = os.path.getmtime(LOCAL_DATES_FILE)
    except OSError:
        _LOCAL_DATES = {}
        _LOCAL_DATES_MTIME = -1.0
        return 0
    if not force and mt == _LOCAL_DATES_MTIME:
        return len(_LOCAL_DATES)
    try:
        with open(LOCAL_DATES_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        tbl = raw.get("dates") if isinstance(raw, dict) else None
        if not isinstance(tbl, dict):
            raise ValueError("收藏时间表结构不对(缺 dates)")
        out = {}
        for name, v in tbl.items():
            try:
                ts = int(v)
            except Exception:
                continue
            if ts > 0:
                out[name.lower()] = ts
        _LOCAL_DATES = out
        _LOCAL_DATES_MTIME = mt
        print(f"[local-dates] 载入 {len(out)} 条收藏时间")
        return len(out)
    except Exception as e:
        print(f"[local-dates] 读取失败, 回退到 mtime: {e!r}")
        _LOCAL_DATES = {}
        _LOCAL_DATES_MTIME = -1.0
        return 0


def local_saved_at(filename):
    """按文件名取 Telegram 收藏时间(unix 秒); 没有就返回 0。"""
    if not filename:
        return 0
    return int(_LOCAL_DATES.get(filename.lower(), 0) or 0)


def _lm_sort_ts(m):
    """本地媒体库的排序时间(带优先级档位): (有没有收藏时间, 时间值)。

    为什么分档: 原来"没有收藏时间就用 mtime", 但 mtime 对壁纸是 Steam 更新时间、
    对下载文件是下载时间 —— 这些东西会窜到"真正最新收藏"前面, 看起来排序全乱。
    分档后: 最新收藏优先 = 有 tgdate 的按 tgdate 新到旧, 没有的按 mtime 新到旧
    排在它们后面; 最早收藏优先反过来(没有记录的还在最后)。
    """
    tg = int(m.get("tgdate") or 0)
    if tg > 0:
        return (1, tg)
    return (0, int(m.get("mtime") or 0))


def _lm_sort_mtime(m):
    """按文件时间(mtime)排 —— 给"按文件时间"这个选项用, 与收藏无关。"""
    return int(m.get("mtime") or 0)


# ===== 本地媒体库"坏文件"清单 (抽不出首帧 / 打不开的视频) =====
# 由 run 一次 ffmpeg 抽帧扫描得到 (id 是 sha1(路径)[:16], 与本地媒体库条目 id 同源)。
# 用途: 筛选条上的「隐藏坏文件」= /api/search?nobad=1 把这些 id 从结果里扣掉。
# 文件不存在 = 没有坏文件概念, 一切照旧。
LOCAL_BAD_FILE = os.path.join(APP_DATA, "localmedia_bad.json")
_LM_BAD_IDS = set()
_LM_BAD_MTIME = -1.0


def reload_local_bad(force=False):
    """读坏文件清单。读失败只清空集合, 不报错。"""
    global _LM_BAD_IDS, _LM_BAD_MTIME
    try:
        mt = os.path.getmtime(LOCAL_BAD_FILE)
    except OSError:
        _LM_BAD_IDS = set()
        _LM_BAD_MTIME = -1.0
        return 0
    if not force and mt == _LM_BAD_MTIME:
        return len(_LM_BAD_IDS)
    try:
        with open(LOCAL_BAD_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        ids = raw.get("ids") if isinstance(raw, dict) else raw
        _LM_BAD_IDS = set(str(x) for x in (ids or []))
        _LM_BAD_MTIME = mt
        return len(_LM_BAD_IDS)
    except Exception as e:
        print(f"[local-bad] 读取失败, 忽略: {e!r}")
        _LM_BAD_IDS = set()
        _LM_BAD_MTIME = -1.0
        return 0


DEFAULT_PLUGINS = [
    # ===== v1.22.16 数据源插件化 =====
    # nhentai / iwara 以前是硬编码的 "内置三源", 永远出现在标签页里。
    # 现在改成和 18comic 一样的插件: 默认关闭, 设置 → 数据源 里手动「添加」才出现。
    # search_type="builtin" 表示数据仍走各自的老加载器(_load_nhentai_data / _load_iwara_data),
    # 字段语义(pixiv 独有的还得靠它们)不变, 只是"要不要加载"归插件开关管。
    {
        "id": "nhentai",
        "name": "nhentai",
        "type": "builtin",
        "enabled": False,
        "icon": "📖",
        "search_type": "builtin",
        "config": {"data_file": "nhentai.json"},
        "mapping": {},
        "favorite_url": "https://nhentai.net/user/favorites/",
        "fetch_mode": "snippet",
    },
    {
        "id": "iwara",
        "name": "iwara",
        "type": "builtin",
        "enabled": False,
        "icon": "🎬",
        "search_type": "builtin",
        "config": {"data_file": "iwara.json"},
        "mapping": {},
        "favorite_url": "https://www.iwara.tv/favorites/videos",
        "fetch_mode": "snippet",
    },
    {
        # 18comic 收藏是"网外站", 和本地媒体库一样只做展示 + 跳转, 不做文件操作。
        # 数据由 /api/plugin/import 灌进来(浏览器脚本导出 JSON), 因为
        # 18comic.vip 挂 Cloudflare, 服务器端直连会被 403 挡掉。
        "id": "18comic",
        "name": "18comic",
        "type": "builtin",
        "enabled": False,          # 默认关闭
        "icon": "📕",
        "search_type": "local",    # local = 读一个 JSON 文件当数据源
        "config": {"data_file": "18comic.json"},
        "mapping": {},
        "favorite_url": "https://18comic.vip/user/<你的用户名>/favorite/albums",  # 改成你自己的收藏夹地址
        "fetch_mode": "snippet",
    },
    {
        "id": "localmedia",
        "name": "本地媒体库",
        "type": "builtin",
        "enabled": False,          # 默认关闭
        "icon": "🗂",
        "search_type": "dirscan",  # dirscan = 扫描本地目录
        "config": {
            "roots": [],           # 目录列表, 用户在设置页增删
            "recursive": False,    # 默认不递归(平铺目录更安全)
        },
        "mapping": {},
    },
]

PLUGIN_STD_FIELDS = ["id", "title", "author", "thumb", "tags", "url", "desc"]


def load_plugin_config():
    """读 plugins.json。

    ★ 铁律: 读取失败时**绝不覆盖原文件**。
      旧实现一旦 json 解析失败就用 DEFAULT_PLUGINS(enabled=false) 写盘,
      等于"用户插件被静默关掉且不可追溯" —— 这个坑真踩过。
      现在的策略: 文件不存在 → 写默认; 解析失败 → 内存用默认 + 备份 .bad + 大声报警, 但不动原文件。
    """
    global PLUGIN_LIST
    if not os.path.exists(PLUGIN_CONFIG_FILE):
        PLUGIN_LIST[:] = _copy.deepcopy(DEFAULT_PLUGINS)
        save_plugin_config(PLUGIN_LIST, reason="首次创建")
        return
    try:
        with open(PLUGIN_CONFIG_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        pl = d.get("plugins") if isinstance(d, dict) else None
        if not isinstance(pl, list) or not pl:
            raise ValueError("plugins 字段缺失或为空")
        PLUGIN_LIST[:] = pl
        # 版本升级后新增的插件不在老配置里 —— 必须补进来, 否则用户永远看不到它。
        # 只补"文件里没有的 id", 已有条目一个字都不动(用户开关/目录不能被覆盖)。
        _ids = {x.get("id") for x in pl if isinstance(x, dict)}
        _added = []
        for _d in DEFAULT_PLUGINS:
            if _d.get("id") not in _ids:
                PLUGIN_LIST.append(_copy.deepcopy(_d))
                _added.append(_d.get("id"))
        if _added:
            save_plugin_config(PLUGIN_LIST, reason="补全新插件:%s" % ",".join(_added))
            print("[plugin] 已补全新增插件: %s" % ",".join(_added))
        _on = [p.get("id") for p in PLUGIN_LIST if p.get("enabled")]
        print("[plugin] 配置载入: 共 %d 个, 已启用 %s" % (len(PLUGIN_LIST), _on or "无"))
        return
    except Exception as e:
        print("[plugin] !! 配置读取失败(原文件已保留, 未覆盖): %r" % (e,))
        _dbg("PLUGIN", "配置读取失败, 保留原文件: %r" % (e,))
        try:
            import shutil as _sh
            _sh.copy2(PLUGIN_CONFIG_FILE, PLUGIN_CONFIG_FILE + ".bad")
            print("[plugin]    已备份到 plugins.json.bad 供排查")
        except Exception:
            pass
        PLUGIN_LIST[:] = _copy.deepcopy(DEFAULT_PLUGINS)


def save_plugin_config(plugins=None, reason=""):
    """写 plugins.json(原子写: .tmp → os.replace)。

    每次写盘都记一条日志(含调用方文件:行号 + 各插件 enabled 状态),
    这样"插件自己变没了"时有据可查, 而不是只能猜。
    """
    try:
        data = {"plugins": plugins if plugins is not None else PLUGIN_LIST}
        try:
            import traceback as _tb
            _fr = _tb.extract_stack()[-2]
            _who = "%s:%d" % (os.path.basename(_fr.filename), _fr.lineno)
            _states = ",".join("%s=%s" % (p.get("id"), p.get("enabled")) for p in data["plugins"])
            _line = "%s by=%s %s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), _who, _states, reason)
            print("[plugin] 写入配置 " + _line)
            _dbg("PLUGIN", "save " + _line)
            # 窗口版 exe 的 stdout 是黑洞, 必须落一个独立小日志,
            # 否则"插件自己变没了"永远查不出是谁改的(这次就吃了这个亏)
            try:
                with open(PLUGIN_CONFIG_FILE + ".log", "a", encoding="utf-8") as _lf:
                    _lf.write(_line + "\n")
            except Exception:
                pass
        except Exception:
            pass
        os.makedirs(APP_DATA, exist_ok=True)
        tmp = PLUGIN_CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, PLUGIN_CONFIG_FILE)
        return True
    except Exception as e:
        print("[plugin] 配置保存失败:", repr(e)[:150])
        return False


def _normalize_item(raw, mapping, pid):
    """把任意JSON条目映射到标准字段 + 扩展字段。"""
    if not isinstance(raw, dict):
        return None
    mp = mapping or {}
    out = {}
    for f in PLUGIN_STD_FIELDS:
        key = mp.get(f) or f
        v = raw.get(key)
        if f == "tags":
            if isinstance(v, str):
                v = [x.strip() for x in v.split(",") if x.strip()]
            elif not isinstance(v, list):
                v = []
        elif v is None:
            v = ""
        out[f] = v
    out["id"] = str(out.get("id") or "").strip()
    if not out["id"]:
        return None
    # 扩展字段原样透传(本地媒体库需要)
    for f in PLUGIN_EXTRA_FIELDS:
        if f in raw:
            out[f] = raw[f]
    out["_source"] = pid
    return out


def _scan_plugin_dir(cfg):
    """dirscan 类型: 扫本地目录, 转成 source 标准条目。

    roots 支持两种写法(可混用), 因为同一个库里往往既有"一堆平铺文件的目录",
    又有"每个作品一个子目录、里面还塞着一堆杂项"的结构(Steam 创意工坊壁纸):
        "D:\\your-folder"                                   # 老写法, 用全局 recursive
        {"path": "D:\\...\\431960", "max_depth": 1}     # 每个目录单独定下钻层数
    分开配置才能既扫到目录里那层文件、又不把子目录里的残片/临时文件拖进库里。
    """
    raw_roots = cfg.get("roots") or []
    rec = bool(cfg.get("recursive"))

    def _depth(v):
        try:
            return int(v) if v is not None and str(v).strip() != "" else None
        except (TypeError, ValueError):
            return None

    md_def = _depth(cfg.get("max_depth"))
    specs = []            # [(path, recursive, max_depth)]
    for r in raw_roots:
        if isinstance(r, str) and r.strip():
            specs.append((r.strip(), rec, md_def))
        elif isinstance(r, dict):
            p_ = str(r.get("path") or "").strip()
            if not p_:
                continue
            specs.append((p_, bool(r.get("recursive", rec)), _depth(r.get("max_depth", md_def))))
    if not specs:
        return [], {"total": 0, "bytes": 0, "zero": 0, "exts": {}, "roots": [], "scanned_ms": 0}
    try:
        import local_media as _lm
    except Exception as e:
        raise RuntimeError("local_media 模块不可用: %r" % (e,))
    # 每个 root 单独扫, 结果在服务端合并: 只有这样才能给不同目录不同的下钻深度
    items, stats = [], {"total": 0, "bytes": 0, "zero": 0, "exts": {}, "roots": [],
                        "scanned_ms": 0, "errors": []}
    seen_ids = set()
    for _p, _rec, _md in specs:
        its, st = _lm.scan_roots([_p], recursive=_rec, max_depth=_md)
        for x in its:
            if x.get("id") in seen_ids:
                continue
            seen_ids.add(x.get("id"))
            items.append(x)
        for k in ("total", "bytes", "zero", "scanned_ms"):
            stats[k] = stats.get(k, 0) + int(st.get(k) or 0)
        # 壁纸条数单独计数: 前端筛选条要显示「壁纸 N」, 不能靠 total 去猜
        stats["wp"] = stats.get("wp", 0) + sum(1 for x in its if x.get("origin") == "wallpaper")
        for e_, n_ in (st.get("exts") or {}).items():
            stats["exts"][e_] = stats["exts"].get(e_, 0) + n_
        stats["roots"].extend(st.get("roots") or [])
        stats["errors"].extend(st.get("errors") or [])
    reload_local_titles()
    reload_local_dates()
    items.sort(key=lambda x: (0 - _lm_sort_ts(x)[0], -_lm_sort_ts(x)[1], (x.get("title") or "").lower()))
    KIND_LABEL = {"video": "视频", "image": "图片", "other": "其他"}
    out = []
    titled = 0
    for it in items:
        tags = []
        if it.get("ext"):
            tags.append(it["ext"])
        tags.append(KIND_LABEL.get(it.get("kind"), "其他"))
        if it.get("zero"):
            tags.append("0字节")
        # 文件名 vs 标题:
        #   title       = Telegram 正文(有就优先), 否则文件名 —— 卡片主标题
        #   description = 文件名 —— 让搜索框仍然能用文件名搜到(索引建在 title+description 上)
        fname = os.path.basename(it.get("path") or "") or (it.get("title") or "")
        meta = it.get("meta") or {}
        cap = (meta.get("title") or "").strip() or local_title_of(fname)
        if cap:
            titled += 1
        # 壁纸工程自带 tags(Anime/MMD/CGI...) 也并进来: 既能搜, 也能让 R-18 判定
        # 跟 Wallpaper Engine 里的分级一致(_pub 会看 tags 里有没有 r-18)。
        _mtags = meta.get("tags") or []
        if _mtags:
            tags = list(tags) + [t for t in _mtags if t not in tags]
        out.append({
            "id": it["id"],
            "title": cap or fname,
            "author": it.get("author") or "",
            "thumb": "",
            "tags": tags,
            "url": "",
            "desc": "",
            # 壁纸简介只做检索: 挂在 _alt 上, _build_source_index 会并进搜索索引,
            # 但 _pub 会剥掉下划线开头的字段, 不占每页 200 条的响应体积。
            "_alt": (meta.get("desc") or "")[:600],
            "_preview": meta.get("preview") or "",
            "description": fname,
            "size": it.get("size", 0),
            "mtime": it.get("mtime", 0),
            # 收藏时间(Telegram 导出里的 date); 0 = 没有记录(壁纸工坊等), 排序回退 mtime
            "tgdate": local_saved_at(fname),
            "ext": it.get("ext", ""),
            "kind": it.get("kind", "other"),
            "zero": bool(it.get("zero")),
            # origin: "wallpaper" = Steam 创意工坊壁纸(有 project.json 的目录);
            # 普通目录为空。前端「只看壁纸」筛选与卡片角标都用它。
            "origin": it.get("origin") or "",
            # 绝对路径只在后端留存(_ 前缀 → _pub 会剥掉, 永不下发前端)
            "_path": it.get("path", ""),
            "_source": "localmedia",
        })
    if titled:
        print(f"[local-titles] 本次扫描 {titled}/{len(out)} 条用上了 Telegram 标题")
    return out, stats


def _favorite_snippet(fav_url):
    """生成"在浏览器控制台里跑"的收藏抓取脚本。

    为什么不靠固定 class 选择器: 站点改版一次脚本就废。这里只认 href 里的
    /album/<数字>/ —— 无论卡片外层 class 叫什么, 链接一定长这样。
    翻页用 fetch 同源请求(带 cookie), 连续两页没有新条目就停 —— 不用猜总页数。
    """
    u = json.dumps(fav_url or "")
    return (
        "(async () => {\n"
        "  const BASE = " + u + ";\n"
        "  const all = new Map();\n"
        "  const absorb = (doc) => {\n"
        "    doc.querySelectorAll('a[href*=\"/album/\"]').forEach(a => {\n"
        "      const m = (a.getAttribute('href') || '').match(/\\/album\\/(\\d+)/);\n"
        "      if (!m) return;\n"
        "      const id = m[1];\n"
        "      const img = a.querySelector('img');\n"
        "      const t = (a.getAttribute('title') || a.textContent || '').replace(/\\s+/g, ' ').trim();\n"
        "      const prev = all.get(id) || {};\n"
        "      all.set(id, {\n"
        "        id: id,\n"
        "        title: t || prev.title || '',\n"
        "        url: BASE.replace(/\\/user\\/.*$/, '') + '/album/' + id + '/',\n"
        "        thumb: img ? (img.getAttribute('data-original') || img.getAttribute('data-src')\n"
        "                     || img.getAttribute('src') || prev.thumb || '') : (prev.thumb || '')\n"
        "      });\n"
        "    });\n"
        "  };\n"
        "  absorb(document);\n"
        "  let emptyStreak = 0;\n"
        "  for (let p = 2; p <= 200; p++) {\n"
        "    const before = all.size;\n"
        "    try {\n"
        "      const r = await fetch(BASE + (BASE.includes('?') ? '&' : '?') + 'page=' + p,\n"
        "                            { credentials: 'include' });\n"
        "      if (!r.ok) break;\n"
        "      absorb(new DOMParser().parseFromString(await r.text(), 'text/html'));\n"
        "    } catch (e) { break; }\n"
        "    if (all.size === before) { if (++emptyStreak >= 2) break; } else emptyStreak = 0;\n"
        "  }\n"
        "  const out = JSON.stringify([...all.values()]);\n"
        "  try { await navigator.clipboard.writeText(out);\n"
        "        console.log('已复制 ' + all.size + ' 条到剪贴板'); }\n"
        "  catch (e) { console.log('自动复制失败, 请手动复制下面的输出'); }\n"
        "  console.log(out);\n"
        "  return all.size;\n"
        "})()\n"
    )



# ===== v1.22.16: nhentai / iwara 的控制台抓取脚本(备用路径; 首选是 ① ② 的 CDP 抓取) =====
# 两个脚本都要求: 在**已登录的同一个浏览器**里打开收藏页 → F12 Console 粘贴回车。
# 输出: JSON 数组 → 自动写入剪贴板 → 粘到设置页的文本框点「导入」。
# 字段与 _load_nhentai_data / _load_iwara_data 的原生格式一致。
def _snippet_nhentai():
    return (
        "(async()=>{\n"
        "  const BASE='https://nhentai.net/user/favorites/';\n"
        "  const sleep=ms=>new Promise(r=>setTimeout(r,ms));\n"
        "  const all=new Map();\n"
        "  const absorb=(doc)=>{\n"
        "    doc.querySelectorAll('.gallery').forEach(g=>{\n"
        "      const a=g.querySelector('a.cover'); if(!a) return;\n"
        "      const m=(a.getAttribute('href')||'').match(/\\/g\\/(\\d+)/); if(!m) return;\n"
        "      const img=g.querySelector('img');\n"
        "      const t=((img&&img.getAttribute('alt'))||((g.querySelector('.caption')||{}).textContent)||'').trim();\n"
        "      const lm=(g.className||'').match(/lang-([a-z]+)/);\n"
        "      let th=img?(img.getAttribute('data-src')||img.getAttribute('src')||''):'';\n"
        "      if(th.startsWith('//')) th='https:'+th;\n"
        "      all.set(m[1],{id:m[1],title:t,thumb:th,url:'https://nhentai.net/g/'+m[1]+'/',lang:lm?lm[1]:''});\n"
        "    });\n"
        "  };\n"
        "  absorb(document);\n"
        "  let empty=0;\n"
        "  for(let p=2;p<=80;p++){\n"
        "    const before=all.size;\n"
        "    try{ const r=await fetch(BASE+'?page='+p,{credentials:'include'}); if(!r.ok) break;\n"
        "      absorb(new DOMParser().parseFromString(await r.text(),'text/html')); }catch(e){ break; }\n"
        "    if(all.size===before){ if(++empty>=2) break; } else empty=0;\n"
        "    await sleep(12000);\n"
        "  }\n"
        "  const out=JSON.stringify([...all.values()]);\n"
        "  try{ await navigator.clipboard.writeText(out); console.log('已复制 '+all.size+' 条到剪贴板'); }\n"
        "  catch(e){ console.log('自动复制失败, 请手动复制下面的输出'); }\n"
        "  console.log(out);\n"
        "  return all.size;\n"
        "})()\n"
    )


def _snippet_iwara():
    return (
        "(async()=>{\n"
        "  const sleep=ms=>new Promise(r=>setTimeout(r,ms));\n"
        "  const all=new Map();\n"
        "  const absorb=(doc)=>{\n"
        "    doc.querySelectorAll('.videoTeaser').forEach(c=>{\n"
        "      const a=c.querySelector('a[href*=\"/video/\"]'); if(!a) return;\n"
        "      const m=a.href.match(/\\/video\\/([^/]+)(?:\\/([^/]+))?/); if(!m) return;\n"
        "      const img=c.querySelector('img');\n"
        "      const te=c.querySelector('.videoTeaser__title');\n"
        "      const ue=c.querySelector('.username');\n"
        "      const vw=c.querySelector('.views .text--tiny');\n"
        "      const lk=c.querySelector('.likes .text--tiny');\n"
        "      const du=c.querySelector('.duration .text--tiny');\n"
        "      let th=img?(img.src||''):''; if(th.startsWith('//')) th='https:'+th;\n"
        "      all.set(m[1],{id:m[1],slug:m[2]||'',\n"
        "        title:te?(te.getAttribute('title')||te.innerText||'').trim():'',\n"
        "        user:ue?(ue.getAttribute('title')||ue.innerText||'').trim():'',\n"
        "        userUrl:ue?ue.href:'', thumb:th,\n"
        "        views:vw?vw.innerText.trim():'', likes:lk?lk.innerText.trim():'',\n"
        "        duration:du?du.innerText.trim():''});\n"
        "    });\n"
        "  };\n"
        "  absorb(document);\n"
        "  let empty=0;\n"
        "  for(let p=2;p<=60;p++){\n"
        "    const before=all.size;\n"
        "    try{ const r=await fetch('https://www.iwara.tv/favorites/videos?page='+p,{credentials:'include'}); if(!r.ok) break;\n"
        "      absorb(new DOMParser().parseFromString(await r.text(),'text/html')); }catch(e){ break; }\n"
        "    if(all.size===before){ if(++empty>=2) break; } else empty=0;\n"
        "    await sleep(8000);\n"
        "  }\n"
        "  const out=JSON.stringify([...all.values()]);\n"
        "  try{ await navigator.clipboard.writeText(out); console.log('已复制 '+all.size+' 条到剪贴板'); }\n"
        "  catch(e){ console.log('自动复制失败, 请手动复制下面的输出'); }\n"
        "  console.log(out);\n"
        "  return all.size;\n"
        "})()\n"
    )


def _load_plugin_json(cfg, mapping, pid):
    """local 类型: 读一个 JSON 文件当数据源。"""
    fn = (cfg.get("data_file") or "").strip()
    if not fn:
        raise RuntimeError("未配置 data_file")
    path = fn if os.path.isabs(fn) else os.path.join(OUT, fn)
    if not os.path.exists(path):
        raise RuntimeError("数据文件不存在: " + fn)
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, dict):
        for v in raw.values():
            if isinstance(v, list):
                raw = v
                break
    if not isinstance(raw, list):
        raise RuntimeError("数据格式不是列表")
    out = []
    for it in raw:
        n = _normalize_item(it, mapping, pid)
        if n:
            out.append(n)
    return out


def _load_plugin(plugin):
    """加载单个插件的数据到 PLUGIN_DATA。"""
    pid = plugin.get("id") or ""
    if not pid:
        return {"error": "插件缺少 id"}
    cfg = plugin.get("config") or {}
    stype = plugin.get("search_type") or "local"
    PLUGIN_ERR.pop(pid, None)
    try:
        if pid == "nhentai":
            # 复刻原先硬编码三源的加载: 字段语义(nhentai 要标 R18、url 走 /g/<id>/)在 _pub 里按 _source 分派
            items, _mt = _load_nhentai_data()
            _PLUGIN_MTIME[pid] = _mt
            PLUGIN_STATS[pid] = {"total": len(items), "bytes": 0, "zero": 0, "exts": {}}
        elif pid == "iwara":
            items, _mt = _load_iwara_data()
            for _it in items:
                if _it.get("user"):
                    _it["tags"] = [_it["user"]]
            _PLUGIN_MTIME[pid] = _mt
            PLUGIN_STATS[pid] = {"total": len(items), "bytes": 0, "zero": 0, "exts": {}}
        elif stype == "dirscan":
            items, stats = _scan_plugin_dir(cfg)
            PLUGIN_STATS[pid] = stats
            if stats.get("error"):
                PLUGIN_ERR[pid] = stats["error"]
        elif stype == "api":
            # API 模式按需转发, 不预加载
            PLUGIN_DATA[pid] = []
            return {"count": 0, "mode": "api"}
        else:
            items = _load_plugin_json(cfg, plugin.get("mapping") or {}, pid)
            PLUGIN_STATS[pid] = {"total": len(items), "bytes": 0, "zero": 0, "exts": {}}
    except Exception as e:
        PLUGIN_ERR[pid] = repr(e)[:200]
        PLUGIN_DATA[pid] = []
        return {"error": repr(e)[:200]}
    for it in items:
        it["_source"] = pid
    _build_source_index(items)
    PLUGIN_DATA[pid] = items
    return {"count": len(items)}


def load_plugins():
    """加载所有已启用插件。未启用的直接跳过(零开销)。"""
    PLUGIN_DATA.clear()
    for p in PLUGIN_LIST:
        if not p.get("enabled"):
            PLUGIN_DATA.pop(p.get("id"), None)
            continue
        r = _load_plugin(p)
        if "error" in r:
            print(f"[plugin] {p.get('id')} 加载失败: {r['error']}")
        else:
            print(f"[plugin] {p.get('id')} 加载 {r.get('count', 0)} 条")


def plugin_enabled_ids():
    """已启用且加载成功的插件 id 列表(永远不含 pixiv)。"""
    if is_lite():
        return []   # 方案 A 内测：只开放 Pixiv，已启用的插件也不进标签页/接口
    out = []
    for p in PLUGIN_LIST:
        pid = p.get("id")
        if pid and p.get("enabled") and pid != "pixiv":
            out.append(pid)
    return out


def _lite_deny(req, what="数据源插件"):
    """内测版统一拒绝插件写操作/抓取接口。已发送 403 时返回 True。"""
    if not is_lite():
        return False
    req.send_json(403, {"ok": False, "error": "内测版只开放 Pixiv 数据源，" + what + "暂未开放"})
    return True


def real_sources():
    """真实数据源 = 内置三源 + 已启用插件。不含"全局"。"""
    base = list(SOURCES)
    for pid in plugin_enabled_ids():
        if pid not in base:
            base.append(pid)
    return tuple(base)


def active_sources():
    """前端标签页顺序的源列表。

    多于一个真实源时, 最前面插入"全局"(合并所有源的视图);
    只有一个源时插进去没有意义(全局 == 那个源), 所以不插。
    """
    real = real_sources()
    if len(real) > 1:
        return (GLOBAL_SOURCE,) + real
    return real


def source_label_of(name):
    if name == GLOBAL_SOURCE:
        return GLOBAL_LABEL
    for p in PLUGIN_LIST:
        if p.get("id") == name:
            return p.get("name") or name
    return SOURCE_LABEL.get(name, name)


def source_icon_of(name):
    if name == GLOBAL_SOURCE:
        return "🌐"
    for p in PLUGIN_LIST:
        if p.get("id") == name:
            return p.get("icon") or "📁"
    return ""


def plugin_of(name):
    for p in PLUGIN_LIST:
        if p.get("id") == name:
            return p
    return None


# 启动即加载(未启用插件直接跳过, 不产生任何开销)
load_plugin_config()
load_plugins()

# ===== v1.22.16 插件抓取器(B 档半自动) =====
# 抓取器只负责「独立 Edge + CDP 翻页 + 写数据文件」; 它需要的路径与重载回调在这里注入。
try:
    import plugin_fetcher as _pf
    _pf.configure({"nhentai": NHENTAI_DATA, "iwara": IWARA_DATA,
                   "18comic": os.path.join(OUT, (plugin_of("18comic") or {}).get("config", {}).get("data_file") or "18comic.json")},
                  reload_cb=lambda _pid: _reload_plugin_by_id(_pid))
except Exception as _e:   # 抓取器是可选能力: 导入失败不能拖垮主服务
    _pf = None
    print("[plugin-fetch] 抓取器不可用:", repr(_e))
print("[plugin-fetch] fetcher =", ("plugin_fetcher" if _pf else "unavailable"))


def _reload_plugin_by_id(pid):
    """按 id 重新加载一个插件(不抛异常)。"""
    p = plugin_of(pid)
    if not p:
        return
    if not p.get("enabled"):
        p["enabled"] = True
        try:
            save_plugin_config(PLUGIN_LIST, reason="fetch:%s" % pid)
        except Exception:
            pass
    _load_plugin(p)

def source_items(name):
    """按名字取该源的作品列表。未知/空名字回退 pixiv(向后兼容旧前端与旧书签)。"""
    if name == GLOBAL_SOURCE:
        # 全局视图的数据在 /api/search 里现场合并(见 _merge_pool_for_global)。
        # 走到这里说明有人直接把 all 当普通源用了 —— 返回空比返回 pixiv 更诚实。
        return []
    # 所有可加载的数据源(nhentai / iwara / 18comic / localmedia)都由插件加载进 PLUGIN_DATA
    if name in PLUGIN_DATA:
        return PLUGIN_DATA[name]
    # 是插件但没启用/没加载 → 空列表。绝不能掉到下面回退成 pixiv 的 BOOKMARKS
    if plugin_of(name) is not None:
        return []
    return BOOKMARKS

def global_sources():
    """全局视图包含哪些源。

    只合并"收藏类"源: 内置三源 + 非 dirscan 的插件(如 18comic 收藏)。
    dirscan 插件(本地媒体库)是本地文件库, 不是收藏 —— 混进来会让全局页
    一半是下载的视频文件名, 与"所有收藏"这个语义不符。
    """
    out = []
    for s in real_sources():
        if s in SOURCES:
            out.append(s)
            continue
        p = plugin_of(s) or {}
        if (p.get("search_type") or "") != "dirscan":
            out.append(s)
    return tuple(out)


def merge_pool_for_global():
    """把各已启用源的数据交错合并成一个池(全局视图用)。

    为什么交错而不分段: 全局页的第一屏应该每一家都露脸。如果按源分段,
    头 200 张全是 pixiv, nhentai/iwara 排在十几页之后 —— 用户会说"看不到"。

    代价是每个源内部顺序被摊开, 所以 sort=new/old 在全局模式下不做二次排序
    (各源的 bookmarkId 不可比, 混排会变成毫无意义的乱序), 只在源内保持原序。
    """
    lists = []
    for s in global_sources():
        try:
            lists.append(source_items(s))
        except Exception as e:
            _dbg("GLOBAL", "取源 %s 失败: %r" % (s, e))
    if not lists:
        return []
    out = []
    longest = max(len(x) for x in lists)
    for i in range(longest):
        for lst in lists:
            if i < len(lst):
                out.append(lst[i])
    return out


def _reload_builtin_if_changed(pid, path):
    """内置型插件(nhentai/iwara)的数据文件被更新时热重载。

    和 pixiv 同一套模式(看 mtime, 免重启)。区别: 数据要重新落进 PLUGIN_DATA,
    而且**插件没启用就不做任何事** —— 以前这两个源永远加载, 现在归开关管。"""
    p = plugin_of(pid)
    if not p or not p.get("enabled"):
        return
    try:
        if not os.path.exists(path):
            return
        mt = os.path.getmtime(path)
    except Exception:
        return
    if mt <= _PLUGIN_MTIME.get(pid, 0):
        return
    try:
        r = _load_plugin(p)
        if "error" not in r:
            print(f"{pid} 数据热更新: {r.get('count', 0)} 条")
            _dbg("RELOAD", f"{pid} 热更新 {r.get('count', 0)} 条")
    except Exception as e:
        print(f"{pid} 热更新失败:", repr(e))

def reload_nhentai_if_changed():
    _reload_builtin_if_changed("nhentai", NHENTAI_DATA)

def reload_iwara_if_changed():
    _reload_builtin_if_changed("iwara", IWARA_DATA)

# ── nhentai 图片管线 ────────────────────────────────────────────────
# 与 pixiv 的差别:
#   pixiv   : 一张作品有多个候选 URL(原图 jpg/png/master1200/缩略图), 走格式回退链
#   nhentai : 一张作品只有一张封面, 且只有一种格式(webp)。没有回退链。
#             缩略图 thumb.webp(~250px/35KB) → 卡片
#             封面   cover.webp(~350px/58KB) → 查看器
#             (实测 cover.jpg / cover.png / thumb.jpg 全部 404,
#              只有 thumb.webp 与 cover.webp 存在 —— 别按常规图片站规律猜后缀)
# 代理: nhentai 全程墙外, 无代理必然超时。用与 pixiv 相同的代理发现逻辑,
#       但**必须**能区分"没代理"和"代理挂了", 否则会像 pixiv 那样批量误标失效。
NHENTAI_HOST = "nhentai.net"
_NH_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _nhentai_cover_url(item):
    """由 thumb.webp 推导 cover.webp。推不出来就返回 None(调用方回退到缩略图)。"""
    t = item.get("thumb") or ""
    if "/thumb.webp" in t:
        return t.replace("/thumb.webp", "/cover.webp")
    return None


def _nhentai_fetch(url, dest_part, timeout=25, maxbytes=8 * 1024 * 1024):
    """下载一张 nhentai 图片到 dest_part(临时路径)。返回 (ok, err_kind, detail)。

    err_kind 取值: "ok" / "net"(网络/代理问题, 可重试) / "gone"(404, 确定没有)
    区分这两种是为了不把网络抖动写进失败缓存 —— 这是 pixiv 那边踩过的坑,
    在这里提前做对。
    """
    proxies = _pximg_proxies()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies)) if proxies \
        else urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={
        "User-Agent": _NH_UA,
        "Referer": "https://nhentai.net/",
        "Accept": "image/webp,image/*,*/*;q=0.8",
    })
    try:
        with opener.open(req, timeout=timeout) as r:
            data = r.read(maxbytes + 1)
            if len(data) > maxbytes:
                return False, "net", f"too big >{maxbytes}"
            if len(data) < 200:
                return False, "net", f"too small {len(data)}B"
            with open(dest_part, "wb") as f:
                f.write(data)
            return True, "ok", f"{len(data)}B"
    except urllib.error.HTTPError as e:
        # 404/403/410 = 这张图确实没了; 其余(429/5xx)算网络问题
        kind = "gone" if e.code in (403, 404, 410) else "net"
        return False, kind, f"HTTP {e.code}"
    except Exception as e:
        return False, "net", repr(e)[:120]


def _nh_thumb_path(pid, quality=None):
    """nhentai 缩略图缓存路径。

    文件名加 `nh_` 前缀: pixiv 的 id 是 9 位、nhentai 是 6 位, 眼下不撞,
    但 ID 空间是别人的, 不能赌它永远不撞。前缀是零成本的保险。
    """
    q = quality or THUMB_QUALITY
    return os.path.join(THUMB, f"nh_{pid}_{q}.jpg")


def thumb_for_nhentai(item):
    """nhentai 缩略图: 下载 webp → 转 JPEG 落缓存 → 返回本地路径。"""
    pid = str(item.get("id"))
    local = _nh_thumb_path(pid)
    if os.path.exists(local) and os.path.getsize(local) > 500:
        return local
    # 失败标记用 nh_ 命名空间: pixiv 侧同一个 id 数字的失败记录不该影响这里
    if _is_thumb_failed("nh_" + pid):
        return _make_placeholder_thumb(pid, item.get("title", ""), "gone")
    url = item.get("thumb") or ""
    if not url:
        return _make_placeholder_thumb(pid, item.get("title", ""), "gone")
    # 网络不可用就别白等: 复用 pixiv 那套熔断器(同一个进程, 同一个网络状态)
    if not net_can_try():
        return _make_placeholder_thumb(pid, item.get("title", ""), "net")
    tmp = local + ".part"
    ok, kind, detail = _nhentai_fetch(url, tmp)
    if ok:
        try:
            from PIL import Image
            with Image.open(tmp) as im:
                im.load()
                # webp 有 alpha 通道, 转 JPEG 必须落 RGB, 否则 OSError
                if im.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    conv = im.convert("RGBA")
                    bg.paste(conv, mask=conv.split()[-1])
                    im2 = bg
                else:
                    im2 = im.convert("RGB")
                im2.save(local, "JPEG", quality=88, optimize=True, progressive=True)
            net_report(True)
            return local
        except Exception as e:
            _dbg("THUMB-ERR", f"nh pid={pid} 转换失败 {repr(e)[:80]}")
            kind = "net"
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    else:
        try:
            os.remove(tmp)
        except Exception:
            pass
    # 只有明确"没了"才写失败缓存; 网络问题一律不锁, 下次还能试
    if kind == "gone":
        _mark_thumb_fail("nh_" + pid)
        _dbg("THUMB-ERR", f"nh pid={pid} 已失效 {detail}")
        return _make_placeholder_thumb(pid, item.get("title", ""), "gone")
    net_report(False, detail)
    _dbg("THUMB-RETRY", f"nh pid={pid} 未锁定(可重试) {detail}")
    return _make_placeholder_thumb(pid, item.get("title", ""), "net")


def viewer_img_for_nhentai(item):
    """nhentai 查看器: 用 cover.webp(比 thumb 清晰), 失败回退缩略图。"""
    pid = str(item.get("id"))
    base_dir = os.path.join(APP_DATA, "viewer")
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    local = os.path.join(base_dir, f"nh_{pid}.jpg")
    if os.path.exists(local) and os.path.getsize(local) > 500:
        return local
    url = _nhentai_cover_url(item)
    if not url:
        return thumb_for_nhentai(item)
    if not net_can_try():
        return thumb_for_nhentai(item)
    tmp = local + ".part"
    ok, kind, detail = _nhentai_fetch(url, tmp)
    if ok:
        try:
            from PIL import Image
            with Image.open(tmp) as im:
                im.load()
                if im.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    conv = im.convert("RGBA")
                    bg.paste(conv, mask=conv.split()[-1])
                    im2 = bg
                else:
                    im2 = im.convert("RGB")
                im2.save(local, "JPEG", quality=92, optimize=True, progressive=True)
            net_report(True)
            return local
        except Exception as e:
            _dbg("THUMB-ERR", f"nh 查看器 pid={pid} 转换失败 {repr(e)[:80]}")
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    else:
        try:
            os.remove(tmp)
        except Exception:
            pass
        net_report(False, detail)
    return thumb_for_nhentai(item)


# ── iwara 图片管线 ──────────────────────────────────────────────────
# 比 nhentai 简单: 数据里自带完整封面 URL, 不用推导, 也没有候选回退链。
#
# 网络策略: 与 pixiv/nhentai 一样**依赖代理**。
#   实测无代理时 i.iwara.tv 会 33.9 秒超时(不是快速失败), 走代理 0.3-6s 就下来。
#   所以必须代理优先, 否则每张图白等 34 秒。
#   (早期误判"直连可达": urllib 默认读系统代理, 没显式禁代理的"直连测试"
#    其实一直走在代理上 —— 这种假象会让人写出先试直连的代码, 代价是每张 34s。)
#
# 熔断器: 参与(与 nhentai 一致)。三者共用同一个代理, 代理挂了三个源一起挂,
# 让 iwara 上报失败能帮 pixiv 更早熔断, 而不是各打各的。
IWARA_CDN_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _iwara_image_url(item, size="card"):
    """取 iwara 封面 URL。

    size="card"  → 220x160 小图(默认, 用户选择"先用小图", 约 6KB, 秒开)
    size="full"  → 同一张图的 1920x1080 版本(约 447KB 平均, 最大 6.6MB)

    升级路径: 想把查看器换成高清, 把 viewer_img_for_iwara 里传的
    size="card" 改成 size="full" 即可, 其余代码不用动。
    CDN 路径规律(实测): 把 /image/thumbnail/ 换成 /image/original/ 即可,
    文件名不变(thumbnail-01.jpg)。
    """
    t = item.get("thumb") or ""
    if not t:
        return ""
    if size == "full":
        return t.replace("/image/thumbnail/", "/image/original/")
    return t


def _iwara_fetch(url, dest_part, timeout=20, maxbytes=12 * 1024 * 1024):
    """下载一张 iwara 图片到 dest_part。返回 (ok, err_kind, detail)。

    err_kind: "ok" / "net"(可重试) / "gone"(404 等, 确定没有)
    先直连, 失败再试代理 —— 这是它跟另外两个源最大的不同。
    """
    headers = {
        "User-Agent": IWARA_CDN_UA,
        "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
        "Referer": "https://www.iwara.tv/",
    }

    def _try(opener):
        req = urllib.request.Request(url, headers=headers)
        with opener.open(req, timeout=timeout) as r:
            data = r.read(maxbytes + 1)
            if len(data) > maxbytes:
                raise ValueError(f"too big >{maxbytes}")
            if len(data) < 200:
                raise ValueError(f"too small {len(data)}B")
            with open(dest_part, "wb") as f:
                f.write(data)
            return len(data)

    # ⚠️ 顺序很重要: **代理优先**。
    # 实测 i.iwara.tv 在无代理时 33.9s 超时(不是快速失败), 而走代理 0.3-6s 就下来。
    # 如果先试直连, 每张图都要白等 34 秒才发现不行 —— 20 张就是 11 分钟。
    # (早先"直连可达"的结论是假象: urllib 默认会读系统代理, 没显式禁代理的
    #  "直连测试"其实一直走在代理上。)
    proxies = _pximg_proxies()
    if proxies:
        try:
            n = _try(urllib.request.build_opener(urllib.request.ProxyHandler(proxies)))
            return True, "ok", f"proxy {n}B"
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                return False, "gone", f"HTTP {e.code}"
            last = f"proxy HTTP {e.code}"
        except Exception as e:
            last = f"proxy {repr(e)[:90]}"
    else:
        last = "no proxy"

    # 兜底: 没有代理配置(或代理挂了)时试直连 —— 有些网络环境确实能直连
    try:
        n = _try(urllib.request.build_opener(urllib.request.ProxyHandler({})))
        return True, "ok", f"direct {n}B"
    except urllib.error.HTTPError as e:
        if e.code in (403, 404, 410):
            return False, "gone", f"HTTP {e.code}"
        last = f"direct HTTP {e.code} / {last}"
    except Exception as e:
        last = f"direct {repr(e)[:70]} / {last}"

    return False, "net", last


def _iwara_thumb_path(wid, quality=None):
    """iwara 缩略图缓存路径。前缀 iw_ 与 pixiv/nhentai 的 id 空间隔开。

    iwara 的 id 是 14-17 位大小写字母数字(如 aiCq7AaC2pjB4M), 天然不会撞,
    但统一加前缀能让清理/排查时一眼看出归属。
    """
    q = quality or THUMB_QUALITY
    return os.path.join(THUMB, f"iw_{wid}_{q}.jpg")


def thumb_for_iwara(item):
    """iwara 缩略图: 下载 CDN 小图 → 转 JPEG 落缓存 → 返回本地路径。"""
    wid = str(item.get("id"))
    local = _iwara_thumb_path(wid)
    if os.path.exists(local) and os.path.getsize(local) > 500:
        return local
    if _is_thumb_failed("iw_" + wid):
        return _make_placeholder_thumb(wid, item.get("title", ""), "gone")
    url = _iwara_image_url(item, "card")
    if not url:
        return _make_placeholder_thumb(wid, item.get("title", ""), "gone")
    # 网络不可用就别白等: 三个源共用同一个代理, 复用同一套熔断器
    if not net_can_try():
        return _make_placeholder_thumb(wid, item.get("title", ""), "net")
    tmp = local + ".part"
    ok, kind, detail = _iwara_fetch(url, tmp)
    if ok:
        try:
            from PIL import Image
            with Image.open(tmp) as im:
                im.load()
                im2 = im.convert("RGB")
                im2.save(local, "JPEG", quality=90, optimize=True, progressive=True)
            net_report(True)
            return local
        except Exception as e:
            _dbg("THUMB-ERR", f"iwara id={wid} 转换失败 {repr(e)[:80]}")
            kind = "net"
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    else:
        try:
            os.remove(tmp)
        except Exception:
            pass
    # 只有明确"没了"才写失败缓存; 网络问题一律不锁
    if kind == "gone":
        _mark_thumb_fail("iw_" + wid)
        _dbg("THUMB-ERR", f"iwara id={wid} 已失效 {detail}")
        return _make_placeholder_thumb(wid, item.get("title", ""), "gone")
    net_report(False, detail)
    _dbg("THUMB-RETRY", f"iwara id={wid} 未锁定(可重试) {detail}")
    return _make_placeholder_thumb(wid, item.get("title", ""), "net")


def viewer_img_for_iwara(item):
    """iwara 查看器。

    用户选择"先用小图" → 查看器也用 220x160 那张, 与卡片同源、同缓存。
    好处: 零额外网络请求, 打开查看器是瞬时的。
    代价: 放大后模糊 —— 想看高清的话点封面跳 iwara 原站(本来就是这个用法)。

    将来要换高清: 这里改成 _iwara_image_url(item, "full") 并单独缓存即可。
    """
    return thumb_for_iwara(item)


def reload_pixiv_if_changed():
    """pixiv 数据文件被导出脚本更新时热重载(增量)。每次搜索前调用。"""
    global BOOKMARKS, BOOKMARKS_LOAD_TIME
    try:
        mtime = os.path.getmtime(DATA)
    except Exception:
        return
    if mtime <= BOOKMARKS_LOAD_TIME:
        return
    with PIXIV_LOCK:
        try:
            mtime = os.path.getmtime(DATA)
        except Exception:
            return
        if mtime <= BOOKMARKS_LOAD_TIME:
            return
        try:
            data = json.load(open(DATA, encoding="utf-8"))
            # 备份旧数据(在覆盖内存前留快照, 防新数据有问题时能回滚)
            backup_data_file(DATA, ".pre-reload")
            _build_pixiv_index(data)
            BOOKMARKS = data
            BOOKMARKS_LOAD_TIME = mtime
            print(f"pixiv 数据热更新: {len(BOOKMARKS)} 幅书签")
            _dbg("RELOAD", f"数据热更新 {len(BOOKMARKS)} 幅")
            log_info(f"收藏数据热更新 {len(BOOKMARKS)} 条 | Bookmark data hot-reloaded: {len(BOOKMARKS)} items")
        except Exception as e:
            print("pixiv 热更新失败:", repr(e))
            log_error(f"收藏数据热更新失败: {repr(e)} | Bookmark hot-reload failed: {repr(e)}")

# --- 收藏导入/更新(CDP 抓取最新收藏) ---
_import_state = {"running": False, "code": None, "msg": "", "count": 0, "done": 0, "total": 0,
                 "cur": "", "new_count": -1, "t": 0.0, "t_start": 0.0}

# 导入进度共享块: exporter 每抓一批回写 done/total, import_status() 实时读取
_IMPORT_PROG = {"total": 0, "done": 0}

def import_status():
    """返回当前导入状态(供前端轮询)。t 为完成时间戳, 前端用于判断是否新一轮完成。"""
    s = dict(_import_state)
    # 从 exporter 的实时进度块同步 total/done/cur(导入期间 exporter 持续回写)
    if s["running"]:
        s["total"] = _IMPORT_PROG.get("total", 0) or s.get("total", 0)
        s["done"] = _IMPORT_PROG.get("done", 0) or s.get("done", 0)
        if _IMPORT_PROG.get("cur"):
            s["cur"] = _IMPORT_PROG["cur"]
    # ETA 计算
    if s["running"] and s.get("total", 0) > 0 and s.get("t_start", 0):
        elapsed = time.time() - s["t_start"]
        rate = s.get("done", 0) / max(0.01, elapsed)
        remaining = max(0, s["total"] - s.get("done", 0))
        s["eta_s"] = int(remaining / max(0.01, rate)) if rate > 0 else -1
    else:
        s["eta_s"] = -1
    try:
        s["cached"] = sum(1 for f in os.listdir(THUMB) if f.endswith(".jpg"))
    except Exception:
        s["cached"] = -1
    return s

def _import_worker():
    """后台线程: 调用 pixiv_export.main() 抓取收藏, 写 bookmarks.json 后触发热重载。

    同时把 pixiv_export 的 stdout/stderr 逐行转发到日志(DEBUG), 方便诊断卡点。
    """
    global _import_state
    _dbg("IMPORT", "导入开始")
    log_info("开始导入收藏 | Import bookmarks started")
    import io as _io
    import contextlib as _ctx
    _buf = _io.StringIO()
    # 注入进度回调: exporter 每抓到一批就回写 done, 首次拿到 total
    _IMPORT_PROG["total"] = 0
    _IMPORT_PROG["done"] = 0
    try:
        import pixiv_export as _ex
        try:
            _ex.set_progress_callback(_IMPORT_PROG)
        except Exception:
            pass
        with _ctx.redirect_stdout(_buf), _ctx.redirect_stderr(_buf):
            code = _ex.main()
        # 把子模块的 print 输出逐行写入日志(DEBUG), 便于定位失败阶段
        for _line in _buf.getvalue().splitlines():
            if _line.strip():
                log_debug(f"[pixiv_export] {_line} | {_line}")
        count = len(BOOKMARKS)
        # 触发热重载(每次搜索前也会自动检查, 这里主动重载一次)
        reload_pixiv_if_changed()
        count = len(BOOKMARKS)
        if code == 0:
            msg = f"导入完成, 当前共 {count} 幅收藏"
            log_info(f"收藏导入完成, 共 {count} 幅 | Import finished, {count} bookmarks")
        else:
            _out = _buf.getvalue()
            _low = _out.lower()
            if "no saved cookies" in _low or "no cookies.json" in _low:
                msg = "导入失败：还没有登录 Pixiv。请回到上一步，用 Edge 登录后再导入"
            elif "cannot detect uid" in _low:
                msg = "导入失败：登录态里找不到账号信息（cookie 可能已过期）。请重新登录 Pixiv 后再试"
            elif "403" in _out or "forbidden" in _low:
                msg = "导入失败：Pixiv 拒绝了请求（403）。请确认登录未过期，或检查代理设置"
            elif "429" in _out or "rate" in _low:
                msg = "导入失败：请求太频繁被 Pixiv 限流了，等几分钟再试"
            elif "timed out" in _low or "timeout" in _low or "connection" in _low or "proxy" in _low or "urlopen error" in _low:
                msg = "导入失败：网络连不上 Pixiv。请检查网络/代理（设置 → 网络），或稍后重试"
            elif "no items fetched" in _low or "final 为空" in _out:
                msg = "导入失败：没有抓到任何收藏（可能是登录态失效或收藏为空）"
            else:
                msg = "导入失败：读取收藏时出错。请重试；仍失败请查看日志（设置 → 高级 → 详细日志）"
            log_error(f"收藏导入失败(code={code}) | Import failed (code={code})")
        _dbg("IMPORT", f"导入完成 code={code} count={count}")
        # 本次新增条数(exporter 回写): 0 = 没有新收藏
        _new = int(_IMPORT_PROG.get("new_count", -1))
        try:
            _ex.set_progress_callback(None)
        except Exception:
            pass
        _import_state.update({"running": False, "code": code, "msg": msg, "count": count,
                              "done": count, "total": count, "new_count": _new, "t": time.time()})
    except Exception as e:
        if debug_on():
            import traceback
            _dbg("IMPORT-ERR", f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-1200:])
        # 异常时也要把已缓存的子模块输出写入日志
        for _line in _buf.getvalue().splitlines():
            if _line.strip():
                log_debug(f"[pixiv_export] {_line} | {_line}")
        log_error(f"收藏导入异常: {repr(e)} | Import exception: {repr(e)}")
        _import_state.update({"running": False, "code": -1, "msg": f"导入异常: {repr(e)}", "count": 0, "t": time.time()})

def start_import():
    """启动导入任务。已在跑则返回 False。"""
    if _import_state["running"]:
        return False
    _import_state.update({"running": True, "code": None, "msg": "导入中…", "count": 0,
                          "done": 0, "total": 0, "t": 0.0, "t_start": time.time()})
    _IMPORT_PROG["total"] = 0
    _IMPORT_PROG["done"] = 0
    import threading as _thr
    _thr.Thread(target=_import_worker, daemon=True).start()
    return True

# 中文/日文别名 → 英文标签/角色名(多语言关联, 中文搜索也能命中)
NH_ALIAS = {
    "碧蓝档案": ["blue archive"], "蔚蓝档案": ["blue archive"], "ブルアカ": ["blue archive"], "ブルーアーカイブ": ["blue archive"],
    "白洲梓": ["azusa"], "白洲アズサ": ["azusa"], "アズサ": ["azusa"],
    "砂狼白子": ["shiroko"], "白子": ["shiroko"],
    "小鸟游星野": ["hoshino"], "星野": ["hoshino"],
    "十六夜野宫": ["nonomi"], "野宫": ["nonomi"],
    "奥空绫音": ["ayane"], "绫音": ["ayane"],
    "陆八魔亚瑠": ["aru"], "亚瑠": ["aru"],
    "鬼方佳代子": ["kayoko"], "佳代子": ["kayoko"],
    "伊草春香": ["haruka"], "春香": ["haruka"],
    "才羽桃井": ["momoi"], "桃井": ["momoi"],
    "才羽绿": ["midori"],
    "天童爱丽丝": ["alice"], "爱丽丝": ["alice"],
    "早濑优香": ["yuuka"], "优香": ["yuuka"],
    "黑见芹香": ["serika"], "芹香": ["serika"],
    "阿慈谷日富美": ["hifumi"], "日富美": ["hifumi"],
    "一之濑明日奈": ["asuna"], "明日奈": ["asuna"],
    "河和静子": ["shizuko"], "静子": ["shizuko"],
    "小涂真纪": ["maki konuri"], "真纪": ["maki konuri"],
    "浅黄睦月": ["mutsuki"], "睦月": ["mutsuki"],
    "狐坂若藻": ["wakamo"], "若藻": ["wakamo"],
    "久田泉奈": ["izuna"], "泉奈": ["izuna"],
    "月雪宫子": ["miyako"], "宫子": ["miyako"],
    "空井咲": ["saki"], "咲": ["saki"],
    "霞泽美游": ["miyu"], "美游": ["miyu"],
    "春日椿": ["tsubaki"], "椿": ["tsubaki"],
    "阿拜多斯": ["abydos"], "圣三一": ["trinity"], "格黑娜": ["gehenna"], "千年": ["millennium"],
    "精灵宝可梦": ["pokemon"], "宝可梦": ["pokemon"], "ポケモン": ["pokemon"],
    "原神": ["genshin impact"], "崩坏星穹铁道": ["honkai star rail"], "崩坏3": ["honkai impact"],
    "明日方舟": ["arknights"], "碧蓝航线": ["azur lane"], "东方project": ["touhou project"], "东方": ["touhou project"],
    "舰队collection": ["kantai collection"], "舰娘": ["kantai collection"],
    "fate": ["fate"], "型月": ["fate"], "fgo": ["fate grand order"], "命运冠位指定": ["fate grand order"],
    "赛马娘": ["uma musume"], "马娘": ["uma musume"],
    "偶像大师": ["idolmaster"], "爱马仕": ["idolmaster"],
    "孤独摇滚": ["bocchi the rock"], "电锯人": ["chainsaw man"], "咒术回战": ["jujutsu kaisen"],
    "绝区零": ["zenless zone zero"], "zzz": ["zenless zone zero"], "空洞骑士": ["hollow knight"],
    "别当欧尼酱了": ["onii-chan wa oshimai"],
    "为美好的世界献上祝福": ["kono subarashii sekai ni syukufuku o"], "素晴": ["kono subarashii sekai ni syukufuku o"],
    "clannad": ["clannad"], "无职转生": ["mushoku tensei"],
    "约会大作战": ["date a live"], "租借女友": ["kanojo okarishimasu"],
    "hololive": ["hololive"], "彩虹社": ["nijisanji"],
    "凉宫春日的忧郁": ["the melancholy of haruhi suzumiya"], "凉宫春日": ["the melancholy of haruhi suzumiya"],
    "公主连结": ["princess connect"], "公主连接": ["princess connect"],
    "刀剑神域": ["sword art online"], "sao": ["sword art online"],
    "青春猪头少年": ["seishun buta yarou"], "青春猪头": ["seishun buta yarou"],
    "你的名字": ["kimi no na wa"], "摇曳露营": ["yuru camp"], "龙与虎": ["toradora"],
    "re零": ["re zero"], "从零开始的异世界生活": ["re zero"],
    "邦邦": ["bang dream"], "边狱公司": ["limbus company"],
    "中二病也要谈恋爱": ["chuunibyou demo koi ga shitai"], "中二病": ["chuunibyou demo koi ga shitai"],
    "lovelive": ["love live"], "love live": ["love live"], "爱生活": ["love live"],
    "出包王女": ["to love-ru"], "to love": ["to love-ru"],
    "物语系列": ["monogatari"], "俺妹": ["oreimo"], "埃罗芒阿老师": ["eromanga sensei"],
    "五等分的新娘": ["gotoubun no hanayome"], "五等分": ["gotoubun no hanayome"],
    "间谍过家家": ["spy x family"], "鬼灭之刃": ["kimetsu no yaiba"],
    "进击的巨人": ["shingeki no kyojin"], "进击": ["shingeki no kyojin"],
    "夏日重现": ["summer time rendering"], "葬送的芙莉莲": ["sousou no frieren"],
    "芙莉莲": ["sousou no frieren"], "我推的孩子": ["oshi no ko"], "推子": ["oshi no ko"],
    "少女前线": ["girls frontline"], "少前": ["girls frontline"],
    "明日方舟终末地": ["arknights endfield"], "终末地": ["arknights endfield"],
    "绝区零": ["zenless zone zero"],
    "像素工厂": ["mindustry"], "王国风云": ["crusader kings"], "群星": ["stellaris"],
}

# ----------------------------------------------------------------------
# 手动隐藏: 把作品标记成"安全模式不可见"(本地覆盖, 不改抓取到的数据)
#
# 为什么单独一个文件而不是写进 bookmarks.json:
#   1) bookmarks.json 每次导入会被整体重写, 用户的标记会被冲掉
#   2) 这是"用户的判断", 不是"Pixiv 的数据", 混在一起以后没法区分来源
# key = "source:id"(例 "pixiv:123456"), 这样 nhentai/iwara 的同号 id 不会撞。
# ----------------------------------------------------------------------
SAFE_HIDDEN_FILE = os.path.join(APP_DATA, "safe_hidden.json")
_HIDDEN_IDS = set()


def _hid_key(src, wid):
    return "%s:%s" % (src or "pixiv", wid)


def load_safe_hidden():
    global _HIDDEN_IDS
    try:
        if os.path.exists(SAFE_HIDDEN_FILE):
            raw = json.load(open(SAFE_HIDDEN_FILE, encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("ids"), list):
                _HIDDEN_IDS = {str(x) for x in raw["ids"] if str(x)}
            elif isinstance(raw, list):
                _HIDDEN_IDS = {str(x) for x in raw if str(x)}
            print("加载手动隐藏:", len(_HIDDEN_IDS))
    except Exception as _e:
        print("加载手动隐藏失败:", _e)
    return _HIDDEN_IDS


def save_safe_hidden():
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        tmp = SAFE_HIDDEN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ver": 1, "ids": sorted(_HIDDEN_IDS)}, f, ensure_ascii=False)
        os.replace(tmp, SAFE_HIDDEN_FILE)
        return True
    except Exception as _e:
        print("保存手动隐藏失败:", _e)
        return False


# ----------------------------------------------------------------------
# 手工标签: 用户自己给作品/文件打标签, 用来二次检索
#
# 为什么不用数据里现成的 tags:
#   1) Pixiv 的 tags 是平台/作者给的, 改不了, 而且经常一坨日文, 没有分类意义
#   2) 本地媒体库(Telegram/壁纸)压根没有标签字段, 只能靠文件名找
# key 用 "source:id"(与手动隐藏同一套), 这样 pixiv:123 和 nhentai:123 不会撞。
# 内存里两份, 永远一起改:
#   _MTAG_BY_KEY  键 -> [标签]     卡片显示 / 编辑器回填
#   _MTAG_INDEX   标签 -> {键}     按标签过滤(交集运算)
# ----------------------------------------------------------------------
MANUAL_TAGS_FILE = os.path.join(APP_DATA, "manual_tags.json")
_MTAG_BY_KEY = {}
_MTAG_INDEX = {}
_MTAG_MAX_LEN = 24          # 单个标签最长字符数 —— 太长卡片上会撑爆一行
_MTAG_MAX_PER_ITEM = 30     # 单个条目最多挂几个标签


def _mtag_norm(name):
    """标签归一: 去首尾空白、去开头的 #、把连续空白压成一个空格、限长。"""
    t = re.sub(r"\s+", " ", str(name or "").strip())
    while t.startswith("#"):
        t = t[1:].strip()
    return t[:_MTAG_MAX_LEN]


def _mtag_index_add(key, tag):
    _MTAG_BY_KEY.setdefault(key, [])
    if tag not in _MTAG_BY_KEY[key]:
        _MTAG_BY_KEY[key].append(tag)
    _MTAG_INDEX.setdefault(tag, set()).add(key)


def _mtag_index_del(key, tag):
    lst = _MTAG_BY_KEY.get(key) or []
    if tag in lst:
        lst.remove(tag)
    if not lst:
        _MTAG_BY_KEY.pop(key, None)
    st = _MTAG_INDEX.get(tag)
    if st:
        st.discard(key)
        if not st:
            _MTAG_INDEX.pop(tag, None)


def load_manual_tags():
    global _MTAG_BY_KEY, _MTAG_INDEX, _MTAG_MTIME
    _MTAG_BY_KEY, _MTAG_INDEX = {}, {}
    try:
        _MTAG_MTIME = os.path.getmtime(MANUAL_TAGS_FILE)
    except OSError:
        _MTAG_MTIME = -1.0
        return 0
    try:
        with open(MANUAL_TAGS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        by = raw.get("byKey") if isinstance(raw, dict) else None
        for k, tags in (by or {}).items():
            for t in (tags or []):
                nm = _mtag_norm(t)
                if nm:
                    _mtag_index_add(str(k), nm)
        print("加载手工标签:", len(_MTAG_BY_KEY), "条 /", len(_MTAG_INDEX), "个标签")
    except Exception as e:
        print("加载手工标签失败:", repr(e))
        _MTAG_BY_KEY, _MTAG_INDEX = {}, {}
    return len(_MTAG_BY_KEY)


def save_manual_tags():
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        tmp = MANUAL_TAGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ver": 1, "byKey": _MTAG_BY_KEY}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, MANUAL_TAGS_FILE)
        return True
    except Exception as e:
        print("保存手工标签失败:", repr(e))
        return False


def mtag_of(src, wid):
    """某条目的手工标签(升序, 前端直接渲染)。"""
    return _MTAG_BY_KEY.get(_hid_key(src, wid), [])


def mtag_keys_for(name):
    """某个标签下的所有条目键(没有就是空集合)。"""
    return _MTAG_INDEX.get(_mtag_norm(name)) or set()


load_manual_tags()

# 加载收藏标签分类(用户自建 #收藏标签): {tag: [works]}
COLTAG_MAP = {}
COLTAG_META = {}
# 文件里的原始顺序。COLTAG_MAP 用 set 存(判断成员快), 但 set 无序 ——
# 直接 list(set) 会把收藏分组里的作品顺序打乱, 而用户明确要求"不得打乱原有顺序"。
# 所以加载时留一份顺序表, 保存时按它输出。
COLTAG_ORDER = {}
if os.path.exists(COLTAGS):
    try:
        raw = json.load(open(COLTAGS, encoding="utf-8"))
        _byid = {}
        for tag, works in raw.items():
            if not works: 
                COLTAG_MAP[tag] = []
                continue
            # 提取该标签下的作品id
            ids = set()
            seq = []
            for w in works:
                if isinstance(w, dict) and w.get("id"):
                    ids.add(str(w["id"])); seq.append(str(w["id"]))
                elif isinstance(w, str):
                    ids.add(w); seq.append(w)
            if not ids:
                # 可能是 {id:...} 结构?或直接列表了id
                pass
            COLTAG_MAP[tag] = ids
            COLTAG_ORDER[tag] = [i for i in seq if i in ids]
        print("加载收藏标签分类:", {t: len(v) for t, v in COLTAG_MAP.items()})
    except Exception as e:
        print("收藏标签加载失败:", repr(e))
load_safe_hidden()

def _coltag_ids_ordered(tag):
    """该分组应写回文件的顺序: 原顺序在前, 新增的按 id 排序接在后面。"""
    s_ids = COLTAG_MAP.get(tag) or set()
    order = [i for i in COLTAG_ORDER.get(tag, []) if i in s_ids]
    extra = [i for i in s_ids if i not in set(order)]
    return order + sorted(extra)


def _save_coltags():
    """把内存里的分组写回 coltags.json。所有写入路径都走这一个出口。"""
    raw = {}
    for tag in COLTAG_MAP:
        raw[tag] = _coltag_ids_ordered(tag)
    with open(COLTAGS, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    # 写完之后原顺序就是新顺序, 免得第二次保存又把新加的挤到末尾随机位置
    for tag in COLTAG_MAP:
        COLTAG_ORDER[tag] = raw[tag]
    return True


THUMB_LOCK = threading.Lock()
THUMB_SEM = threading.Semaphore(8)

# demo 模式的示例占位图配色(每组 2 色渐变, 由 id 哈希决定, 稳定不闪变)
_DEMO_PALETTES = [
    ("#ff9a9e", "#fad0c4"), ("#a18cd1", "#fbc2eb"), ("#fbc2eb", "#a6c1ee"),
    ("#84fab0", "#8fd3f4"), ("#fccb90", "#d57eeb"), ("#f6d365", "#fda085"),
    ("#f093fb", "#f5576c"), ("#4facfe", "#00f2fe"), ("#43e97b", "#38f9d7"),
    ("#fa709a", "#fee140"), ("#30cfd0", "#330867"), ("#a8edea", "#fed6e3"),
]
def demo_thumb_svg(item, lang="zh"):
    """demo 数据(未导入收藏时)的本地占位图: 渐变色背景 + 占位文字(标题/作者/PID 用示例文案, 不泄露真实收藏)。
    lang='en' 时文字为英文占位(Title/Author/Sample), 否则中文(标题/作者/示例)。纯本地生成, 不依赖网络。"""
    pid = str(item.get("id", ""))
    en = lang == "en"
    title = "Title" if en else "标题"
    author = "Author" if en else "作者"
    pid_lbl = "Sample" if en else "示例"
    h = 0
    for ch in pid:
        h = (h * 31 + ord(ch)) & 0xffff
    c1, c2 = _DEMO_PALETTES[h % len(_DEMO_PALETTES)]
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400" viewBox="0 0 400 400">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>'
            '<rect width="400" height="400" fill="url(#g)"/>'
            '<rect x="8" y="8" width="384" height="384" rx="10" fill="rgba(255,255,255,0.08)"/>'
            f'<text x="200" y="120" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="64" fill="rgba(255,255,255,0.35)">🖼</text>'
            f'<text x="200" y="215" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="26" font-weight="600" fill="#fff">{title}</text>'
            f'<text x="200" y="255" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="17" fill="rgba(255,255,255,0.92)">{author}</text>'
            f'<text x="20" y="380" font-family="Consolas,monospace" font-size="13" fill="rgba(255,255,255,0.55)">{pid_lbl} {pid}</text>'
            '<text x="380" y="380" text-anchor="end" font-family="Segoe UI,Arial,sans-serif" font-size="13" fill="rgba(255,255,255,0.55)">PixivFavSearch demo</text>'
            '</svg>')

# ----------------------------------------------------------------------
# 缩略图失败缓存: 下载失败的作品(如 limit_ 被限制图)记录下来, 24h 内不再重试
# 防止每次刷新都发几百个注定 403 的请求
# ----------------------------------------------------------------------
_THUMB_FAIL_FILE = os.path.join(APP_DATA, "thumb_failed.json")
_thumb_fail = {}          # pid -> 失败时间戳
_thumb_fail_loaded = False
_THUMB_FAIL_TTL = 86400   # 24h 后允许重试(作品可能解除限制)

# ----------------------------------------------------------------------
# 网络熔断 (circuit breaker)
#
# 为什么需要: 在无代理 / 代理未启动的机器上(测试机、新用户), i.pximg.net
# 的 DNS 在国内会被污染到不可达 IP, TCP 直接超时。实测: 单张图要 210s
# (候选 5 个 × 30s 超时 + API 调用 20s), 并发只有 8, 于是 200 张卡片
# 要等 1.5 小时、整页永远是一片灰块 —— 用户以为程序坏了。
#
# 做法: 连续 N 次网络级失败就"开路"(open), 一段时间内不再发网络请求,
# 直接返回占位图, 让界面保持可用; 冷却结束后自动"半开"探测一次,
# 成功即闭合, 恢复正常下载。
# ----------------------------------------------------------------------
_NET_LOCK = threading.Lock()
_NET = {
    "fails": 0,        # 连续网络级失败次数
    "open_until": 0.0, # 开路截止时间(单调时钟)
    "reason": "",      # 最后一次失败原因(给界面显示)
    "opened_at": 0.0,  # 本次开路时间
}
_NET_FAIL_THRESHOLD = 4     # 连续失败几次就开路
_NET_COOLDOWN = 90.0        # 开路后冷却秒数
# 代理配置错误(如占位地址 127.0.0.1:9)导致的失败明显是配置问题而非网络波动,
# 阈值降到 2 次, 免得白等 4 轮。
_NET_FAIL_THRESHOLD_BADCFG = 2

def _proxy_reachable(pr, timeout=1.2):
    """判断代理字典指向的端口是否真的在听。用于区分「代理配错/没开」与「网络波动」。"""
    if not pr:
        return False
    try:
        u = urllib.parse.urlparse(pr.get("https") or pr.get("http") or "")
        if not u.hostname or not u.port:
            return False
        s = pysocket.create_connection((u.hostname, u.port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False

def net_can_try():
    """熔断器是否允许发起网络请求。开路期间直接返回 False, 调用方应走占位图。"""
    with _NET_LOCK:
        if _NET["open_until"] and time.monotonic() < _NET["open_until"]:
            return False
        return True

# 快速可达性探测的结果缓存。
# 为什么要探测: urllib 的 timeout 是「每次 socket 操作」的上限, 不是总时长。
# i.pximg.net 被 DNS 污染时会解析出多个不可达地址(实测拿到 2 个), 逐个
# 各等一轮, 于是"单张图"实测要 53~210s。与其让每张卡片都去撞墙, 不如先花
# 2 秒确认"根本连不上", 然后立刻走占位图。
_NET_PROBE = {"ts": 0.0, "ok": True}
_NET_PROBE_TTL_OK = 30.0     # 通的时候缓存久一点, 少探测
_NET_PROBE_TTL_BAD = 8.0     # 不通时短一点, 用户开好代理后能较快自动恢复

def _probe_target():
    """返回该探测的对象: 配了代理就探代理端口, 否则探 i.pximg.net。"""
    try:
        pr = _pximg_proxies()
        if pr:
            u = urllib.parse.urlparse(pr.get("https") or pr.get("http") or "")
            if u.hostname and u.port:
                return (u.hostname, int(u.port))
        return ("i.pximg.net", 443)
    except Exception:
        return None

def net_reachable(force=False):
    """2 秒快速判断网络是否可用(带缓存)。不可达时调用方应立即走占位图。"""
    now = time.monotonic()
    ttl = _NET_PROBE_TTL_OK if _NET_PROBE["ok"] else _NET_PROBE_TTL_BAD
    if not force and (now - _NET_PROBE["ts"]) < ttl:
        return _NET_PROBE["ok"]
    tgt = _probe_target()
    if not tgt:
        return True   # 判断不了就别拦, 交给真实下载去试
    ok = False
    try:
        _s = pysocket.create_connection(tgt, timeout=2.0)
        try:
            _s.close()
        except Exception:
            pass
        ok = True
    except Exception:
        ok = False
    _NET_PROBE["ts"], _NET_PROBE["ok"] = now, ok
    return ok

def net_report(ok, reason=""):
    """上报一次网络结果。ok=False 且达到阈值 → 开路。"""
    global _NET
    with _NET_LOCK:
        if ok:
            if _NET["fails"] or _NET["open_until"]:
                _dbg("NET", f"网络恢复, 熔断闭合 (之前失败 {_NET['fails']} 次: {_NET['reason']})")
            _NET["fails"] = 0
            _NET["open_until"] = 0.0
            _NET["reason"] = ""
            _NET["opened_at"] = 0.0
            return
        _NET["fails"] += 1
        _NET["reason"] = str(reason)[:180]
        thr = _NET_FAIL_THRESHOLD
        pr = _pximg_proxies()
        proxy_bad = bool(pr) and not _proxy_reachable(pr)
        if not pr:
            # 完全没有代理可用: 国内直连基本必失败, 立即开路, 不必等满阈值
            thr = 2
        elif proxy_bad:
            thr = _NET_FAIL_THRESHOLD_BADCFG
        if _NET["fails"] >= thr and not _NET["open_until"]:
            _NET["open_until"] = time.monotonic() + _NET_COOLDOWN
            _NET["opened_at"] = time.monotonic()
            why = ("未检测到可用代理" if not pr
                   else f"代理 {pr.get('https') or pr.get('http')} 无法连接" if proxy_bad
                   else "网络连续失败")
            _NET["reason"] = why
            log_info(f"网络熔断开路: {why} (连续失败 {_NET['fails']} 次, 冷却 {int(_NET_COOLDOWN)}s) | "
                     f"Network circuit opened: {why}")

def net_status():
    """给 /api/health 与界面用的熔断状态。"""
    with _NET_LOCK:
        now = time.monotonic()
        opened = bool(_NET["open_until"]) and now < _NET["open_until"]
        return {
            "open": opened,
            "retry_in": round(max(0.0, _NET["open_until"] - now), 1) if opened else 0,
            "fails": _NET["fails"],
            "reason": _NET["reason"],
            "has_proxy": bool(_pximg_proxies()),
            "reachable": bool(_NET_PROBE["ok"]),
        }

def _load_thumb_fail():
    global _thumb_fail, _thumb_fail_loaded
    if _thumb_fail_loaded:
        return
    _thumb_fail_loaded = True
    try:
        if os.path.exists(_THUMB_FAIL_FILE):
            raw = json.load(open(_THUMB_FAIL_FILE, encoding="utf-8"))
            now = time.time()
            # 过期清理
            _thumb_fail = {k: v for k, v in raw.items() if now - v < _THUMB_FAIL_TTL}
    except Exception:
        _thumb_fail = {}   # 文件损坏(并发写坏) → 丢弃重建

_THUMB_FAIL_SAVE = threading.Lock()

def _mark_thumb_fail(pid):
    # 并发安全: 预载多线程同时标记失败, 不加锁会写坏 JSON
    with _THUMB_FAIL_SAVE:
        _load_thumb_fail()
        _thumb_fail[str(pid)] = time.time()
        try:
            tmp = _THUMB_FAIL_FILE + ".tmp"
            json.dump(_thumb_fail, open(tmp, "w", encoding="utf-8"))
            os.replace(tmp, _THUMB_FAIL_FILE)
        except Exception:
            pass

def _make_placeholder_thumb(pid, title="", kind="gone"):
    """为永久拿不到图的作品(limit_/已删除)生成本地 SVG 占位图。
    带"已失效"标识和作品ID, 比纯色块友好; 生成一次永久复用。

    kind="gone"   作品已失效(默认, 缓存复用)
    kind="net"    网络不可用(不缓存, 网络恢复后应能拿到真图)
    """
    pid = str(pid)
    if kind == "net":
        # 网络型占位图不落盘: 它只是"现在拿不到", 不是"这图没了"。
        # 落盘会让网络恢复后依然显示旧占位图。
        local = os.path.join(THUMB, pid + ".netsvg")
    else:
        local = os.path.join(THUMB, pid + ".svg")
        if os.path.exists(local):
            return local
    try:
        t = (title or "")[:18].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if kind == "net":
            # 网络不可用: 用醒目的警示配色, 明确告诉用户"不是图没了, 是连不上"
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600">'
                   '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                   '<stop offset="0" stop-color="#3a2a1a"/><stop offset="1" stop-color="#1f1710"/>'
                   '</linearGradient></defs>'
                   '<rect width="600" height="600" fill="url(#g)"/>'
                   '<path d="M180 250 L420 250 M300 250 L300 200" stroke="#c9a227" stroke-width="12" stroke-linecap="round" fill="none"/>'
                   '<circle cx="300" cy="300" r="26" fill="#c9a227"/>'
                   '<text x="300" y="410" text-anchor="middle" fill="#c9a227" font-size="30" font-family="sans-serif">网络不可用</text>'
                   '<text x="300" y="452" text-anchor="middle" fill="#8a7a4a" font-size="20" font-family="sans-serif">请检查代理设置</text>'
                   '<text x="300" y="500" text-anchor="middle" fill="#5c5478" font-size="18" font-family="sans-serif">ID ' + pid + '</text>'
                   '</svg>')
        else:
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600">'
                   '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                   '<stop offset="0" stop-color="#2a2440"/><stop offset="1" stop-color="#171226"/>'
                   '</linearGradient></defs>'
                   '<rect width="600" height="600" fill="url(#g)"/>'
                   '<circle cx="300" cy="262" r="74" fill="none" stroke="#5c5478" stroke-width="10"/>'
                   '<line x1="248" y1="314" x2="352" y2="210" stroke="#5c5478" stroke-width="10" stroke-linecap="round"/>'
                   '<text x="300" y="392" text-anchor="middle" fill="#8a80a8" font-size="30" font-family="sans-serif">作品已失效</text>'
                   '<text x="300" y="436" text-anchor="middle" fill="#5c5478" font-size="22" font-family="sans-serif">ID ' + pid + '</text>'
                   '<text x="300" y="480" text-anchor="middle" fill="#453d60" font-size="18" font-family="sans-serif">' + t + '</text>'
                   '</svg>')
        if kind == "net":
            # 网络占位图单独用 .netsvg 后缀: 既不会被当成真图缓存
            # ({pid}_{quality}.jpg), 也不会被当成"作品已失效"的永久占位
            # ({pid}.svg)。网络恢复后走正常下载路径时顺手删掉它。
            try:
                with open(local, "w", encoding="utf-8") as f:
                    f.write(svg)
            except Exception:
                pass
            return local
        with open(local, "w", encoding="utf-8") as f:
            f.write(svg)
        return local
    except Exception:
        return None

def _is_thumb_failed(pid):
    _load_thumb_fail()
    ts = _thumb_fail.get(str(pid))
    return ts is not None and (time.time() - ts) < _THUMB_FAIL_TTL

# ----------------------------------------------------------------------
# 缩略图全量预载: 后台线程从最新到最旧批量下载, 断点续传, 进度可查
# ----------------------------------------------------------------------
_PREFETCH = {
    "running": False, "stop": False,
    "total": 0, "done": 0, "ok": 0, "fail": 0, "skip": 0,
    "cur": "", "t_start": 0.0, "finished_at": 0.0, "last_error": "",
}
_PREFETCH_LOCK = threading.Lock()

def start_thumb_prefetch():
    """启动全量预载(已在跑则返回 False)。按 BOOKMARKS 顺序 = 收藏时间倒序(最新→最旧)。"""
    with _PREFETCH_LOCK:
        if _PREFETCH["running"]:
            return False
        _PREFETCH.update({"running": True, "stop": False, "done": 0, "ok": 0,
                          "fail": 0, "skip": 0, "cur": "", "t_start": time.time(),
                          "last_error": ""})
        _dbg("PREFETCH", f"预载启动 待下={_PREFETCH['total']}")
        # 手动启动预载时清空失败缓存: 给瞬时失败的图重试机会
        # (limit_ 图走占位图逻辑不受影响)
        global _thumb_fail
        _thumb_fail = {}
        try:
            if os.path.exists(_THUMB_FAIL_FILE):
                os.remove(_THUMB_FAIL_FILE)
        except Exception:
            pass
        # 待下载数量(排除已缓存; limit_ 图会生成占位图也算待处理)
        _PREFETCH["total"] = sum(
            1 for it in BOOKMARKS
            if not _thumb_cached(str(it.get("id", "")))
            and ("i.pximg.net" in (it.get("url") or "") or "s.pximg.net" in (it.get("url") or "")))
    threading.Thread(target=_prefetch_worker, daemon=True).start()
    return True

def _thumb_cached(pid):
    """是否已处理过(真图或占位图)。真图查当前档位的缓存名。"""
    # 真图: 当前档位的 {pid}_{quality}.jpg
    try:
        p = _thumb_cache_path(pid)
        if os.path.exists(p) and os.path.getsize(p) > 100:
            return True
    except Exception:
        pass
    # 占位图: {pid}.svg (无档位概念, 生成一次永久复用)
    # 注意: 不含 .netsvg(网络不可用的临时占位), 那不是"已有缓存",
    # 否则网络恢复后会一直被认为已缓存而不去下载。
    try:
        svg = os.path.join(THUMB, str(pid) + ".svg")
        if os.path.exists(svg) and os.path.getsize(svg) > 100:
            return True
    except Exception:
        pass
    return False

def _prefetch_one(it):
    """处理单个作品的缩略图(预载并发单元)。"""
    pid = str(it.get("id", ""))
    url = it.get("url") or ""
    if not pid:
        return
    if _thumb_cached(pid):
        return
    # limit_ 图: 秒生成占位图(不发网络请求)
    if "s.pximg.net" in url or "limit_" in url:
        _make_placeholder_thumb(pid, it.get("title", ""))
        with _PREFETCH_LOCK:
            _PREFETCH["ok"] += 1
            _PREFETCH["done"] += 1
        return
    if "i.pximg.net" not in url:
        with _PREFETCH_LOCK:
            _PREFETCH["skip"] += 1
            _PREFETCH["done"] += 1
        return
    _PREFETCH["cur"] = pid
    try:
        local = thumb_for(it, "zh")
        if local and os.path.getsize(local) > 100:
            with _PREFETCH_LOCK:
                _PREFETCH["ok"] += 1
        else:
            with _PREFETCH_LOCK:
                _PREFETCH["fail"] += 1
    except Exception as e:
        with _PREFETCH_LOCK:
            _PREFETCH["fail"] += 1
            _PREFETCH["last_error"] = repr(e)[:80]
    with _PREFETCH_LOCK:
        _PREFETCH["done"] += 1
    time.sleep(0.04)  # 温和限速(并发下每线程间隔)

def _prefetch_worker():
    """预载线程: 3 并发分片下载(最新→最旧), 比串行快 ~3 倍。"""
    try:
        items = [it for it in list(BOOKMARKS)  # BOOKMARKS 顺序 = 收藏时间倒序
                 if not _thumb_cached(str(it.get("id", "")))]
        # 分 3 片并发(每片内部保序)
        def _slice_run(sl):
            for it in sl:
                if _PREFETCH["stop"]:
                    return
                _prefetch_one(it)
        import queue as _q
        shards = [items[i::6] for i in range(6)]
        threads = [threading.Thread(target=_slice_run, args=(s,), daemon=True) for s in shards]
        for t in threads: t.start()
        for t in threads: t.join()
        # 兼容: 下方原循环改为只处理已缓存跳过统计(不再重复下载)
        for it in list(BOOKMARKS):
            if _PREFETCH["stop"]:
                break
            pid = str(it.get("id", ""))
            if _thumb_cached(pid):
                _PREFETCH["skip"] += 1
                _PREFETCH["done"] += 1
        return
        # (原串行逻辑保留在下方, 不可达, 仅作历史参考)
        for it in list(BOOKMARKS):  # BOOKMARKS 顺序 = 收藏时间倒序
            if _PREFETCH["stop"]:
                break
            pid = str(it.get("id", ""))
            url = it.get("url") or ""
            if not pid:
                _PREFETCH["skip"] += 1
                _PREFETCH["done"] += 1
                continue
            if _thumb_cached(pid):
                _PREFETCH["skip"] += 1
                _PREFETCH["done"] += 1
                continue
            # limit_ 图: 秒生成占位图(不发网络请求)
            if "s.pximg.net" in url or "limit_" in url:
                _make_placeholder_thumb(pid, it.get("title", ""))
                _PREFETCH["ok"] += 1
                _PREFETCH["done"] += 1
                continue
            if "i.pximg.net" not in url:
                _PREFETCH["skip"] += 1
                _PREFETCH["done"] += 1
                continue
            _PREFETCH["cur"] = pid
            try:
                local = thumb_for(it, "zh")
                if local and os.path.getsize(local) > 500:
                    _PREFETCH["ok"] += 1
                else:
                    _PREFETCH["fail"] += 1
            except Exception as e:
                _PREFETCH["fail"] += 1
                _PREFETCH["last_error"] = repr(e)[:80]
            _PREFETCH["done"] += 1
            time.sleep(0.04)  # 温和限速(并发下每线程间隔), 不抢正常请求的带宽
    finally:
        _PREFETCH["running"] = False
        _PREFETCH["finished_at"] = time.time()
        _dbg("PREFETCH", f"预载结束 ok={_PREFETCH['ok']} fail={_PREFETCH['fail']} skip={_PREFETCH['skip']}")
        log_info(f"缩略图预载完成: 成功{_PREFETCH['ok']} 失败{_PREFETCH['fail']} 跳过{_PREFETCH['skip']} | "
                 f"Thumb prefetch done: ok={_PREFETCH['ok']} fail={_PREFETCH['fail']} skip={_PREFETCH['skip']}")

def stop_thumb_prefetch():
    _PREFETCH["stop"] = True
    return True

# ===== 插件源缩略图（本地媒体库：图片缩放 / 视频抽首帧）=====
def thumb_for_plugin(item):
    """本地媒体库缩略图。图片用 Pillow 缩放，视频用 ffmpeg 抽首帧，落盘缓存。

    失败一律返回 None（前端显示占位），不抛异常 —— 一个坏文件不能拖垮整页。
    """
    pid = str(item.get("id") or "")
    src = str(item.get("_source") or "plugin")
    if not pid:
        return None
    # ① 先查"浏览器抓好落盘"的封面缓存。
    # 有外链的插件源(18comic 这类)服务器抓不到图 —— 站点 Cloudflare 对图片也 403，
    # 只有用户浏览器带 cf_clearance 能拿。所以图由浏览器抓、POST /api/plugin/thumbs
    # 落进同一个目录, 这里只负责查。查不到再走下面的本地文件抽图。
    try:
        tdir0 = os.path.join(THUMB, "plugins")
        for ext in (".jpg", ".png", ".gif"):
            cand = os.path.join(tdir0, "%s_%s%s" % (src, pid, ext))
            if os.path.exists(cand) and os.path.getsize(cand) > 300:
                return cand
    except Exception:
        pass
    spath = item.get("_path") or ""
    if not spath or not os.path.isfile(spath):
        return None
    # 壁纸工程自带 preview.jpg/gif/png —— 直接拿它缩图: 比 ffmpeg 抽首帧快(省一次
    # 解码)而且预览图本来就是作者挑过的封面, 观感对得上 Wallpaper Engine。
    _prev = item.get("_preview") or ""
    img_src = _prev if (_prev and os.path.isfile(_prev)) else ""
    _src_for_mtime = img_src or spath
    try:
        tdir = os.path.join(THUMB, "plugins")
        os.makedirs(tdir, exist_ok=True)
    except Exception:
        return None
    out = os.path.join(tdir, str(item.get("_source") or "plugin") + "_" + pid + ".jpg")
    # 已有缓存直接返回（比源文件新即可）
    try:
        if os.path.exists(out) and os.path.getsize(out) > 500:
            if os.path.getmtime(out) >= os.path.getmtime(_src_for_mtime):
                return out
    except Exception:
        pass
    try:
        import local_media as _lm
    except Exception:
        return None
    ok = False
    kind = item.get("kind") or "other"
    try:
        if img_src:
            ok = _lm.make_thumb(img_src, out, 520)
        elif kind == "image":
            ok = _lm.make_thumb(spath, out)
        elif kind == "video":
            ok = _lm.make_video_thumb(spath, out)
    except Exception:
        ok = False
    return out if (ok and os.path.exists(out) and os.path.getsize(out) > 500) else None


def thumb_for(item, lang="zh"):
    """返回本地缩略图路径(不存在则下载, 受并发信号量限制避免占满线程池)。
    demo 数据(未导入收藏)直接返回本地 SVG 占位图。lang 参数只在 demo 模式生效(控制 SVG 占位文字语言)。"""
    # 按来源分派: nhentai 只有一张 webp 封面, 没有格式回退链, 走独立管线
    if (item.get("_source") or "pixiv") == "nhentai":
        return thumb_for_nhentai(item)
    if (item.get("_source") or "pixiv") == "iwara":
        return thumb_for_iwara(item)
    _src0 = item.get("_source") or "pixiv"
    if _src0 not in ("pixiv", "nhentai", "iwara"):
        return thumb_for_plugin(item)
    # demo 模式: 不尝试下载, 直接返回本地占位图
    if get_data_src() == "demo":
        pid = str(item["id"])
        svg = demo_thumb_svg(item, lang)
        _demo_dir = os.path.join(OUT, "demo_thumbs")
        try:
            os.makedirs(_demo_dir, exist_ok=True)
        except Exception:
            pass
        # lang 写入文件名, 避免 zh/en 缓存互相污染
        demo_local = os.path.join(_demo_dir, pid + ("_en.svg" if lang == "en" else "_zh.svg"))
        try:
            with open(demo_local, "w", encoding="utf-8") as f:
                f.write(svg)
            return demo_local
        except Exception:
            return None
    pid = str(item["id"])
    # 缓存文件名带档位后缀: 换档位不会误用旧分辨率的图(历史无后缀文件已归档)
    local = _thumb_cache_path(pid)
    if os.path.exists(local) and os.path.getsize(local) > 500:
        return local
    # 失败缓存: 近期下载失败的作品不再重试,
    # 防止每次刷新都发几百个注定 403 的请求占满下载信号量
    if _is_thumb_failed(pid):
        # 永久失败 → 占位图(带"已失效"标识, 不是纯色块)
        return _make_placeholder_thumb(pid, item.get("title", ""))
    url = item.get("url", "")
    # limit_ 图 = pixiv 已删除/私密化, API 也拿不到 → 直接占位图, 不浪费请求
    if "s.pximg.net" in url or "limit_" in url:
        return _make_placeholder_thumb(pid, item.get("title", ""))
    if not url or "i.pximg.net" not in url:
        # url 缺失或不是图片 URL, 尝试从 pixiv API 获取
        url = _fetch_thumb_url_from_api(pid)
        if not url:
            return None
    # 按清晰度档位取候选 URL, 失败依次回退 (fast=250 / normal=600 / high=1200 / original=原图)
    # 原图最大 5MB+, 单张超时放宽到 30s
    _timeout = 30 if THUMB_QUALITY == "original" else 12
    _maxbytes = 12 * 1024 * 1024 if THUMB_QUALITY == "original" else 5 * 1024 * 1024
    _candidates = _quality_url_variants(url, THUMB_QUALITY)
    # 熔断检查: 已知网络不通时不要再去撞墙。测试机(无代理)上如果每张仍
    # 跑满 5 候选 × 30s, 200 张卡片要等一个半小时, 用户只看到一片灰。
    # net_reachable() 先花最多 2 秒确认连不连得上, 连不上立刻走占位图。
    if not net_can_try() or not net_reachable():
        return _make_placeholder_thumb(pid, item.get("title", ""), kind="net")
    # ⚠️ 曾经这里把候选裁到前 2 个, 为了在"域不可达"时少等几轮超时。
    # 那是错的: 候选链是**格式回退链**, 后面的候选兜住的是"这张作品没有
    # 原图"的情况。实测有些作品 img-original 全 404, 只能靠 master1200;
    # 裁到 2 个就够不到它 → 全链条失败 → 被误标"作品已失效"(实测 231 件)。
    # 正确做法保留全链: 前面候选 404 只要几十毫秒(不是超时), 代价极小;
    # 真正的 210s 卡顿来自"域不可达", 那个由上面的熔断器 + net_reachable()
    # 拦截, 一进函数就返回, 根本不会走到这个循环。两者职责不要混淆。
    # 网络真正不可达时, 第 1 个候选就会耗尽整个超时; 与其让每个候选
    # 各等一轮, 不如一次判定。探测超时取较小值, 连通后再用完整超时下载。
    _probe_timeout = 6
    with THUMB_SEM:
        # 二次检查(可能在排队期间已下载)
        if os.path.exists(local) and os.path.getsize(local) > 500:
            return local
        try:
            # 禁重定向: 防 SSRF 跳内网
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            # 走系统代理 (v2rayN 等) —— 注意: 绝不能在 socket 层再做一次代理,
            # 否则与这里的 ProxyHandler 叠加成双重代理, 请求永远打不通
            proxies = _pximg_proxies()
            if proxies:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies), NoRedirect)
            else:
                opener = urllib.request.build_opener(NoRedirect)
            _last_err = None
            # 跟踪每个候选的失败类型, 用于最后判定「这张图是真的没了」还是
            # 「候选全部不适用」。
            # ⚠️ 关键教训: 候选链是"格式回退"链(jpg → png → master1200 → 缩略图),
            # 前面的候选 404 只说明"这种格式不存在", 完全不等于作品已失效。
            # 旧代码拿"最后一个错误"判死 —— 一个作品前 4 个候选全 404、第 5 个
            # 超时, 就会被判成确定性失效锁 24h。实测因此误标 231 件正常作品。
            _saw_http = False       # 出现过 HTTP 响应 → 域是通的
            _all_definitive = True  # 每个候选都是 404/403/410 → 才是真失效
            for _cu in _candidates:
                if not _cu:
                    continue
                try:
                    req = urllib.request.Request(_cu, headers={
                        "Referer": "https://www.pixiv.net/",
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
                    })
                    # 网络可疑时用短探测超时快速收敛(详见 thumb_for 同名注释)
                    _t = 6 if net_status()["fails"] > 0 else _timeout
                    with opener.open(req, timeout=_t) as r:
                        data = r.read(_maxbytes + 1)
                    _saw_http = True
                    if not data or len(data) > _maxbytes:
                        _last_err = "too big / empty"
                        _all_definitive = False
                        continue
                    # 魔数校验: 拒绝非图片内容。代理/网关在出错时会返回
                    # HTTP 200 + HTML 错误页(1260B 那种), 若不校验就会被当成
                    # 图片永久缓存(大小 >500B 即判定"有效缓存"), 该作品永久碎图。
                    _PNG_SIG = bytes([137, 80, 78, 71, 13, 10, 26, 10])
                    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == _PNG_SIG
                            or data[:6] in (b"GIF87a", b"GIF89a") or data[:4] == b"RIFF"):
                        _last_err = "not an image (magic mismatch)"
                        _all_definitive = False
                        continue
                    # 完整性校验: 魔数只保证"开头像图片"。网络中断会让下载得到
                    # 截断的图 —— 头部完整(能读出尺寸)、像素数据缺失(PIL load 报
                    # truncated)。这种残图一旦落盘就会被永久当成有效缓存, 而且
                    # 因为重采样必然失败, 它会以未缩放的巨图形态留在缓存里
                    # (实测抓到 7 个: 2560×3712 的 6.8MB 残缺 PNG)。
                    # load() 会强制全量解码, 是唯一可靠的完整性检测(约 0.05s)。
                    try:
                        import io as _io
                        from PIL import Image as _Img
                        with _Img.open(_io.BytesIO(data)) as _im:
                            _im.load()
                    except Exception as _ve:
                        _last_err = f"corrupt download: {type(_ve).__name__}"
                        _all_definitive = False
                        if debug_on():
                            _dbg("THUMB-CORRUPT", f"pid={pid} 截断/损坏, 丢弃并重试: {str(_ve)[:70]}")
                        continue
                    # 先写临时文件, 重采样后再原子改名到 local。
                    # 直接写 local 会有窗口期: 别的线程(6并发预载)会读到
                    # 未缩放的巨图, 缓存里出现超尺寸文件(已实测抓到)。
                    _tmp = local + ".part"
                    try:
                        with open(_tmp, "wb") as f:
                            f.write(data)
                        # 关键: 用 LANCZOS 重采样到卡片显示尺寸再入库。
                        # 不这么做的话, 11MB / 7680px 的原图会被直接交给浏览器,
                        # GPU 缩放没有预过滤 → 高频细节折叠成摩尔纹。
                        _did, _dim = _store_resampled(_tmp, local)
                        if _did and debug_on():
                            _dbg("THUMB-RS", f"pid={pid} {THUMB_QUALITY} → {_dim[0]}x{_dim[1]} "
                                             f"({os.path.getsize(local)//1024}KB)")
                    except Exception:
                        try:
                            if os.path.exists(_tmp):
                                os.replace(_tmp, local)
                        except Exception:
                            pass
                    # 成功下载 → 通知熔断器网络已恢复(会自动闭合),
                    # 并清掉此前留下的"网络不可用"临时占位图
                    net_report(True)
                    try:
                        _np = os.path.join(THUMB, pid + ".netsvg")
                        if os.path.exists(_np):
                            os.remove(_np)
                    except Exception:
                        pass
                    return local
                except Exception as _e:
                    _last_err = _e
                    # 有 HTTP 状态码 = 域是通的(只是这个候选不存在);
                    # 超时/连接错误/非 HTTP 异常 = 不确定, 不能当作"真失效"。
                    if isinstance(_e, urllib.error.HTTPError):
                        _saw_http = True
                        if _e.code not in (404, 403, 410):
                            _all_definitive = False
                    else:
                        _all_definitive = False
                    continue
            # 全部候选失败
            # 全部候选失败。
            # ⚠️ _last_err 常常是字符串(如 "too big / empty"、"corrupt download"),
            # 而 "raise 字符串" 在 Python 3 会抛 TypeError("exceptions must derive
            # from BaseException") —— 真正的失败原因被吃掉, 还害得熔断器把它
            # 当成网络故障误触发(实测 26 次)。所以这里统一包成 RuntimeError。
            if isinstance(_last_err, BaseException):
                raise _last_err
            raise RuntimeError(str(_last_err or "no candidate url"))
        except Exception as e:
            if debug_on():
                _dbg("THUMB-ERR", f"pid={pid} {type(e).__name__}: {str(e)[:120]}")
            # 关键: 区分「确定性失败」与「瞬时失败」。
            # 只有 404/403 这种"这张图确实没了"才值得锁 24h;
            # 超时/连接错误/429 限速/5xx 都是瞬时的, 锁死会让
            # 整页图集体变成占位图(实测: 一次限速事件制造了 159 条假失败,
            # 其中抽查 5/6 张其实能正常下载)。
            _transient = True
            if isinstance(e, urllib.error.HTTPError):
                _transient = e.code not in (404, 403, 410)
            else:
                _es = str(e)
                if ("timed out" in _es or "URLError" in type(e).__name__
                        or "Connection" in type(e).__name__ or "Remote" in type(e).__name__):
                    _transient = True
            # 熔断器只统计"真的是网络故障"的错误。
            # 用 type() 精确匹配而非字符串包含: 程序内部异常(如 TypeError)
            # 消息里也可能带 "Connection" 字样, 误算进去会让熔断平白开合
            # (实测这类误触发发生过 26 次)。
            # ⚠️ HTTPError 是 URLError 的子类! 必须先判 HTTPError, 否则 404
            # 这类"作品已失效"会被当成网络故障, 上百个死链能把熔断一直打开。
            # 注意: 本模块导入的是 `socket as pysocket`, 没有裸 `socket` 这个名字,
            # 误用会静默 NameError —— 只用标准异常类做判断, 避免这个坑。
            if isinstance(e, urllib.error.HTTPError):
                _is_net_err = e.code in (429, 500, 502, 503, 504)
            else:
                _is_net_err = isinstance(e, (urllib.error.URLError, TimeoutError,
                                             ConnectionError, ConnectionResetError,
                                             ConnectionAbortedError))
            if _is_net_err:
                net_report(False, f"{type(e).__name__}: {str(e)[:120]}")
                # 网络级失败 → 强制重探, 让"连不上"的判断尽快生效,
                # 避免后续每张卡片都要撞一次墙
                net_reachable(force=True)
            elif _saw_http:
                net_report(True)  # 至少有一个候选拿到了 HTTP 响应 = 网络是通的
            # ── 判定「确定性失败」────────────────────────────────────────
            # 只有"这张图确实没了"才值得锁 24h。锁错的代价极高: 该作品在
            # 24h 内永远显示"作品已失效"占位图, 用户以为图没了。
            # 实测教训(误标 231 件正常作品):
            #   ① 候选链是格式回退链, 前面 404 只说明"这种格式没有", 不代表
            #      作品失效 —— 必须「所有候选都拿到 404/403/410」才算真失效。
            #   ② 只要有一个候选是超时/连接错误/内容异常, 就属于"不确定",
            #      绝不能锁死(否则一次网络抖动 = 一批作品集体被判死刑)。
            #   ③ 至少要见到一个 HTTP 响应, 否则纯属网络问题, 更不该锁。
            if isinstance(e, urllib.error.HTTPError):
                # 末次是 HTTP 响应: 要求它属于"确实没了", 且每个候选都如此
                _definitive = (e.code in (404, 403, 410)) and _all_definitive and _saw_http
            else:
                # 末次是超时/连接错误/内容异常 → 一律不确定, 不锁
                _definitive = False
            if _definitive:
                _mark_thumb_fail(pid)   # 确定性失败: 24h 内用占位图
            elif debug_on():
                _dbg("THUMB-RETRY",
                     f"pid={pid} 不锁(候选不适用/瞬时): {type(e).__name__} "
                     f"all_def={_all_definitive} saw_http={_saw_http}")
            if not hasattr(thumb_for, '_err_logged'):
                thumb_for._err_logged = set()
            err_key = type(e).__name__
            if err_key not in thumb_for._err_logged:
                thumb_for._err_logged.add(err_key)
                log_info(f"缩略图下载失败: {e} | Thumb download failed: {e}")
            return None
# pixiv API 获取缩略图 URL (缓存)
_thumb_url_cache = {}
# 负缓存(拿不到 URL 的作品)带 TTL: 以前把 None 永久缓存, 网络恢复后
# 依然返回 None, 该作品永远看不到图。
_thumb_url_neg = {}
_THUMB_URL_NEG_TTL = 600   # 10 分钟后允许重新尝试
def viewer_img_for(item):
    """查看器大图: 按当前预览档位下载(与缩略图同一套提示, 但独立缓存目录)。
    原图档会拿到无损原图(1~5MB, 可能 png); 低档位则用 600/1200 压缩版。
    失败时回退到普通缩略图, 保证查看器不空窗。
    """
    if (item.get("_source") or "pixiv") == "nhentai":
        return viewer_img_for_nhentai(item)
    if (item.get("_source") or "pixiv") == "iwara":
        return viewer_img_for_iwara(item)
    _vsrc0 = item.get("_source") or "pixiv"
    if _vsrc0 not in ("pixiv", "nhentai", "iwara"):
        # 本地媒体库: 查看器直接给缩略图(图片本身就是原图缩小; 视频不抽大图)
        return thumb_for_plugin(item)
    pid = str(item.get("id"))
    base_dir = os.path.join(APP_DATA, "viewer")
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    # 缓存文件带档位名: 换档位不会误用旧图
    for ext in (".png", ".jpg"):
        p = os.path.join(base_dir, f"{pid}_{THUMB_QUALITY}{ext}")
        if os.path.exists(p) and os.path.getsize(p) > 500:
            return p
    url = item.get("url", "")
    if not url or "i.pximg.net" not in url:
        url = _fetch_thumb_url_from_api(pid)
    if not url:
        return thumb_for(item)
    _timeout = 30 if THUMB_QUALITY == "original" else 15
    _maxbytes = 14 * 1024 * 1024 if THUMB_QUALITY == "original" else 6 * 1024 * 1024
    cands = _quality_url_variants(url, THUMB_QUALITY)
    try:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        proxies = _pximg_proxies()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies), NoRedirect) if proxies \
            else urllib.request.build_opener(NoRedirect)
        with THUMB_SEM:
            for cu in cands:
                if not cu:
                    continue
                try:
                    req = urllib.request.Request(cu, headers={
                        "Referer": "https://www.pixiv.net/",
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
                    })
                    with opener.open(req, timeout=_timeout) as r:
                        data = r.read(_maxbytes + 1)
                    if not data or len(data) > _maxbytes:
                        continue
                    # 按magic判断真实格式, 避免 png 存成 .jpg
                    ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
                    p = os.path.join(base_dir, f"{pid}_{THUMB_QUALITY}{ext}")
                    with open(p, "wb") as f:
                        f.write(data)
                    return p
                except Exception:
                    continue
    except Exception:
        pass
    # 全部失败 → 退回普通缩略图(至少能看到内容)
    return thumb_for(item)

def _fetch_thumb_url_from_api(pid):
    """从 pixiv API 获取作品缩略图 URL。

    ⚠️ 熔断: 网络不通时这里要 10~20s(urllib 的 timeout 是「每次 socket 操作」,
    而 DNS 会返回多个 A/AAAA 记录, 逐个各等一轮 → 实测 20.1s)。
    不检查熔断的话, 200 张卡片光是这一步就要等很久。
    """
    if not net_can_try():
        return None
    if not net_reachable():
        return None
    # 负缓存带 TTL: 以前把 None 永久写进缓存, 网络恢复后依然一直返回 None,
    # 该作品就永远拿不到图了。
    _hit = _thumb_url_cache.get(pid)
    if _hit:
        return _hit
    if _hit is None and pid in _thumb_url_cache:
        _neg_ts = _thumb_url_neg.get(pid, 0)
        if time.time() - _neg_ts < _THUMB_URL_NEG_TTL:
            return None
    try:
        api_url = f"https://www.pixiv.net/ajax/illust/{pid}?lang=zh"
        req = urllib.request.Request(api_url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
            "Referer": "https://www.pixiv.net/",
        })
        proxies = _pximg_proxies()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies)) if proxies else urllib.request.build_opener()
        _t = 5 if net_status()["fails"] > 0 else 10
        with opener.open(req, timeout=_t) as resp:
            data = json.loads(resp.read())
        body = data.get("body", {})
        # 优先使用高清图 (regular > small > thumb)
        urls = body.get("urls", {})
        url = (urls.get("regular") or 
               urls.get("small") or 
               urls.get("thumb") or 
               urls.get("mini") or "")
        # 提升缩略图分辨率
        url = url.replace("250x250_80_a2", "480x480_80_a2")
        if url and "i.pximg.net" in url:
            net_report(True)
            _thumb_url_cache[pid] = url
            return url
    except Exception as _e:
        net_report(False, f"api: {type(_e).__name__}: {str(_e)[:100]}")
    _thumb_url_cache[pid] = None
    _thumb_url_neg[pid] = time.time()
    return None

# ========== 局域网访问安全(白名单 + Host校验 + 访问令牌 + 限速) ==========
# 来源 IP 放行规则(见 H._ip_ok):
#   本机回环        → 放行, 免密钥
#   私有网段        → 放行, 但必须带正确访问密钥(手机/平板走这条)
#   其他(公网 IP)   → 一律拒绝, 除非在 PIX_ALLOW_IPS 里显式列出
# 以前这里硬编码了一组私有 IP(作者自己手机的地址), 结果是:
#   换台机器/换个网络就必须改源码, 而且开源后等于把家里的网段写进仓库。
# 注: IPv6 回环 ::1 必须保留, 否则某些浏览器本机访问会失败。
ALLOWED_IPS = {"127.0.0.1", "::1"}

# Host 头白名单: 挡 DNS rebinding(恶意网页借本机通道读数据)。
#   回环主机名    → 放行
#   IP 字面量且私有 → 放行(手机用 http://192.168.x.x:8897 访问电脑)
#   其余(任意域名) → 拒绝: 攻击者让 evil.com 解析到 127.0.0.1 时,
#                     Host 头会是 evil.com, 这里就挡住了。
# 只认 IP 字面量、不认域名, 是这个防线的关键 —— 认域名就等于没防。
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}

# 访问令牌: 非本机设备(手机)访问必须带 ?key=<ACCESS_KEY> 或已种下的 Cookie。
# 本机访问无需 key。
#
# 密钥是"每台机器自己生成"的, 不是源码里的常量 ——
# 硬编码在仓库里等于开源即公开所有人的手机入口, 和当初硬编码 PHPSESSID 是同一类错误。


def _lan_ipv4_list():
    """本机所有可用局域网 IPv4 地址(给设置页拼"手机访问地址")。

    第一个用 UDP connect 探: 不真的发包, 只是让内核选一条出口路由,
    这样拿到的就是"同一网段里别的设备能连过来的那个地址"。
    之后再并上 hostname 解析出的地址(多网卡/虚拟网卡时有用)。
    """
    ips = []
    try:
        _s = pysocket.socket(pysocket.AF_INET, pysocket.SOCK_DGRAM)
        _s.settimeout(0.3)
        try:
            _s.connect(("8.8.8.8", 80))
            _ip = _s.getsockname()[0]
            if _ip and not _ip.startswith("127."):
                ips.append(_ip)
        finally:
            _s.close()
    except Exception:
        pass
    try:
        for _info in pysocket.getaddrinfo(pysocket.gethostname(), None, pysocket.AF_INET):
            _ip = _info[4][0]
            if _ip and not _ip.startswith("127.") and _ip not in ips:
                if ipaddress.ip_address(_ip).is_private:
                    ips.append(_ip)
    except Exception:
        pass
    return ips


def _load_or_create_access_key():
    """读本地 secret.json 里的访问密钥; 没有就生成一个并落盘。

    返回: 密钥字符串。
    落盘失败(目录只读等)时退化为"本次运行有效"的随机值, 设置页会提示
    key_persisted=false —— 宁可提示用户, 也不要悄悄用一个固定值。
    """
    try:
        with open(SECRET_FILE, "r", encoding="utf-8") as _f:
            _d = json.load(_f)
        _k = str(_d.get("access_key") or "").strip()
        if 12 <= len(_k) <= 64:
            return _k
    except Exception:
        pass
    _k = secrets.token_urlsafe(12)
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        _tmp = SECRET_FILE + ".part"
        with open(_tmp, "w", encoding="utf-8") as _f:
            json.dump({"access_key": _k,
                       "created_at": time.time(),
                       "note": "手机等非本机设备访问本服务时用 ?key=<access_key>"},
                      _f, ensure_ascii=False, indent=2)
        os.replace(_tmp, SECRET_FILE)
    except Exception as _e:
        try:
            log_warn(f"访问密钥无法写入 {SECRET_FILE}: {_e}")
        except Exception:
            pass
    return _k


def _rotate_access_key():
    """换一个访问密钥并落盘, 同时清掉 token→IP 绑定(已连设备全部失效)。"""
    global ACCESS_KEY
    _k = secrets.token_urlsafe(12)
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        _tmp = SECRET_FILE + ".part"
        with open(_tmp, "w", encoding="utf-8") as _f:
            json.dump({"access_key": _k,
                       "created_at": time.time(),
                       "rotated_at": time.time(),
                       "note": "手机等非本机设备访问本服务时用 ?key=<access_key>"},
                      _f, ensure_ascii=False, indent=2)
        os.replace(_tmp, SECRET_FILE)
    except Exception as _e:
        try:
            log_warn(f"新访问密钥写盘失败: {_e}")
        except Exception:
            pass
    ACCESS_KEY = _k
    try:
        with _TOKEN_IP_LOCK:
            _TOKEN_IP.clear()
    except Exception:
        pass
    return _k


ACCESS_KEY = _load_or_create_access_key()


def _qr_svg(text, scale=5):
    """文本 → 内联二维码 SVG。

    用 segno(纯 Python, 无编译依赖, 约 76 KB)。没装/出错时返回空串,
    设置页只显示可复制的链接 —— 降级但不报错。
    """
    try:
        import segno
        return segno.make(text, error="m").svg_inline(
            scale=scale, border=2, dark="#000000", light="#ffffff")
    except Exception:
        return ""

# 缩略图下载域名白名单: 代理只允许拉取这些域名下的图, 防数据文件被篡改时 SSRF。
THUMB_ALLOW_HOSTS = ("pximg.net",)

# ============ 预览清晰度档位 ============
# 探测实测(2026-10-01, 同一作品):
#   250x250 原样    16 KB   ← 现状
#   c/600x600/      238 KB
#   c/1200x1200/    310 KB
#   img-original/   1.0 MB (jpg) / 5.1 MB (png)  ← 真原图
# 说明: 只有 img-original 是无损原图; c/1200x1200 是压缩过的 1200 长边版本。
#      原图 jpg/png 两种格式都要试(pixiv 两种都存在), 先 jpg 后 png。
THUMB_PRESETS = {
    # key: (显示名, URL变换函数, 说明)
    "fast":     {"label": "省流 (250px)",   "desc": "最快, 导入最省时间",           "size": "~16 KB"},
    "normal":   {"label": "标准 (600px)",   "desc": "默认, 清晰度与速度平衡",        "size": "~240 KB"},
    "high":     {"label": "高清 (1200px)",  "desc": "较清晰, 导入稍慢",             "size": "~310 KB"},
    "original": {"label": "原图 (无损)",     "desc": "最高清, 直接取作品原图, 导入最慢", "size": "1~5 MB"},
}
THUMB_QUALITY = "normal"        # 运行时档位(由设置写入)
_THUMB_QUALITY_FILE = os.path.join(APP_DATA, "thumb_quality.json")

# ---- 卡片重采样 ----
# 卡片实际显示宽度: masonry 4 列 @1400px - 3×14px gap ≈ 339.5px
# 高DPI 屏按 2x 计算 → 680px 长边足够锐利。
# 为什么必须重采样: 直接把原图(最大 7680x4992)交给浏览器, GPU 缩放缺少
# 预过滤, 源图高频细节(网点/锐利描线)超过奈奎斯特频率后折叠成规则纹路,
# 即肉眼可见的摩尔纹。服务端用 LANCZOS 先降到目标尺寸即可彻底避免。
THUMB_CARD_MAX = 680            # 长边上限(px)
THUMB_CARD_QUALITY = 88         # 重采样后 JPEG 质量

def _thumb_cache_path(pid, quality=None):
    """缩略图缓存路径。文件名带档位后缀, 避免换档位后误用旧分辨率的图。
    历史遗留的无后缀文件({pid}.jpg)视为失效, 由 _purge_legacy_thumbs() 归档。
    """
    q = quality or THUMB_QUALITY
    return os.path.join(THUMB, f"{pid}_{q}.jpg")

def _resample_for_card(path, max_edge=None):
    """把刚下载的大图用 LANCZOS 重采样到卡片显示尺寸。

    JPEG 走 draft() 预缩: 让 libjpeg 以 1/2、1/4、1/8 比例直接解码,
    是 DCT 域的盒式滤波(天然抗混叠, 正好抑制摩尔纹), 实测比全尺寸解码
    再缩快 3~11 倍, 像素差异 <0.5%。PNG 无此机制, 走常规路径。

    返回 (是否缩过, 新尺寸)。失败时保留原文件, 不阻断流程。
    注意: 调用方必须传"临时文件"路径, 见 _store_resampled()。
    """
    max_edge = max_edge or THUMB_CARD_MAX
    try:
        from PIL import Image
    except Exception:
        return False, None
    try:
        with Image.open(path) as im:
            w, h = im.size
            if max(w, h) <= max_edge:
                return False, (w, h)
            sc = max_edge / float(max(w, h))
            nw, nh = max(int(w * sc), 1), max(int(h * sc), 1)
            # JPEG: 先让解码器按比例抽样, 大幅省内存与时间
            if (im.format or "").upper() in ("JPEG", "MPO"):
                try:
                    im.draft("RGB", (nw, nh))
                except Exception:
                    pass
            rgb = im.convert("RGB")
            small = rgb.resize((nw, nh), Image.LANCZOS)
        small.save(path, "JPEG", quality=THUMB_CARD_QUALITY, optimize=True, progressive=True)
        return True, (nw, nh)
    except Exception:
        return False, None

def _store_resampled(tmp_path, final_path):
    """把下载好的图重采样后原子落盘到最终路径。

    为什么要原子: 下载线程(含 6 并发预载)与 HTTP 读取线程并存。
    若先把原图写到最终路径、再原地重采样, 中间窗口里别的线程会读到
    未缩放的巨图(实测抓到这个竞态: 缓存里出现过 1536px 文件)。
    做法是先在同目录写 .part, 重采样后 os.replace 原子改名 ——
    最终路径要么不存在, 要么已是重采样后的版本。

    ⚠️ 关键：重采样失败时**绝不落盘**。
    以前这里失败也会把原文件 os.replace 到最终路径, 于是"下载被截断"的
    残图(头部完整、像素缺失)被永久留在缓存里, 而且是未缩放的巨图形态
    (实测抓到 7 个: 2560×3712 的 6.8MB 残缺 PNG, 卡片直接碎图)。
    宁可这次没有缓存、下次重试, 也不要把坏图钉死在缓存里。
    """
    try:
        _did, _dim = _resample_for_card(tmp_path)
    except Exception:
        _did, _dim = False, None
    if not _did:
        # 没成功重采样就不入库。可能是: 图本来就小(无需缩放, 见下) 或 解码失败。
        # 两者都要用 load() 区分清楚, 否则会把"本来就小"的好图误删。
        _keep = False
        try:
            from PIL import Image as _Img
            with _Img.open(tmp_path) as _im:
                _im.load()
                # 真的解码成功且尺寸本来就合规 → 保留(例如 544×670 的 PNG)
                if max(_im.size) <= (THUMB_CARD_MAX + 40):
                    _keep = True
        except Exception:
            _keep = False
        if not _keep:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            return False, None
    # 走到这里: 要么已重采样成功, 要么是尺寸本来就合规的完整图
    try:
        os.replace(tmp_path, final_path)
    except Exception:
        # 改名失败(跨卷/占用): 回退为复制
        import shutil as _sh
        try:
            _sh.copyfile(tmp_path, final_path)
            try: os.remove(tmp_path)
            except Exception: pass
        except Exception:
            return False, None
    return _did, _dim

def _thumb_complete(path):
    """廉价判断图片文件是否完整(未被截断)。返回 True/False。

    为什么不用体积: 截断的文件可能很小(实测 175KB 的残图), 体积筛不出来。
    为什么不用 load(): 全解码 6400 个文件太慢。
    做法: 读文件尾部标记 —— JPEG 必须以 FFD9 结束, PNG 必须以 IEND 结束。
    这是格式定义的结束标志, 缺失即表示传输中断。只需 seek 到末尾读几字节。
    """
    try:
        sz = os.path.getsize(path)
        if sz < 16:
            return False
        with open(path, "rb") as f:
            head = f.read(8)
            f.seek(max(0, sz - 32))
            tail = f.read()
        # JPEG: 尾部必须是 EOI(FFD9), 可能带少量填充, 在最后 16 字节内找
        if head[:3] == b"\xff\xd8\xff":
            return b"\xff\xd9" in tail[-16:]
        # PNG: 必须以 IEND 块结束
        if head[:8] == bytes([137, 80, 78, 71, 13, 10, 26, 10]):
            return b"IEND" in tail
        # GIF: 尾部是 0x3B
        if head[:6] in (b"GIF87a", b"GIF89a"):
            return tail[-1:] == b"\x3b"
        return True   # 其它格式不做判断
    except Exception:
        return True   # 判断不了就别动它

def _purge_corrupt_thumbs(full=True):
    """把缓存里"读不完整"的图移到归档目录(不删除, 可回滚)。

    来源: 早期版本在重采样失败时仍会把原文件落盘, 于是下载被截断的残图
    (头部完整能读出尺寸、像素数据缺失)被永久当成有效缓存 —— 卡片碎图,
    而且因为它是未缩放的巨图(实测 2560×3712 / 6.8MB), 还会被回归断言抓到。
    已修复落盘路径, 这里负责清掉历史遗留。

    检查策略(两段式, 兼顾速度与准确):
      1. 尾部标记: 读末尾几字节判断 FFD9 / IEND —— 覆盖所有尺寸的截断
      2. 体积可疑(>400KB)的再做 load() 全解码, 抓"尾部完好但数据损坏"的情况
    """
    try:
        dst = os.path.join(OUT, "_corrupt_thumbs")
        names = [f for f in os.listdir(THUMB) if f.lower().endswith((".jpg", ".png"))]
        bad = []
        for f in names:
            p = os.path.join(THUMB, f)
            try:
                if not _thumb_complete(p):
                    bad.append(f)
                    continue
                # 第二段: 体积异常的再全解码确认
                if os.path.getsize(p) > 400 * 1024:
                    from PIL import Image as _Img
                    with _Img.open(p) as _im:
                        _im.load()
            except Exception:
                bad.append(f)
        if not bad:
            return 0
        os.makedirs(dst, exist_ok=True)
        moved = 0
        for f in bad:
            try:
                os.replace(os.path.join(THUMB, f), os.path.join(dst, f))
                moved += 1
            except Exception:
                pass
        if moved:
            log_info(f"清理损坏缩略图: 归档 {moved} 个到 data/_corrupt_thumbs/ | "
                     f"Archived {moved} corrupt thumbs")
        return moved
    except Exception:
        return 0

def _purge_stale_parts():
    """清理崩溃/中断留下的 .part 临时文件(它们永远不会被当成缓存命中)。"""
    try:
        n = 0
        for f in os.listdir(THUMB):
            if f.endswith(".part"):
                try:
                    os.remove(os.path.join(THUMB, f)); n += 1
                except Exception:
                    pass
        return n
    except Exception:
        return 0

def _purge_legacy_thumbs():
    """一次性清理历史遗留的无档位后缀缩略图({pid}.jpg)。
    这些文件是"档位混乱期"的产物: 里面混着 250px 与 11MB 原图,
    无法判断属于哪个档位, 与现行缓存同目录会让用户看到新旧混杂的画质。
    移到 data/_legacy_thumbs/ 归档(不删除, 可回滚)。
    """
    try:
        legacy = [f for f in os.listdir(THUMB)
                  if os.path.isfile(os.path.join(THUMB, f))
                  and f.endswith(".jpg") and "_" not in f[:-4]]
        if not legacy:
            return 0
        dst = os.path.join(OUT, "_legacy_thumbs")
        os.makedirs(dst, exist_ok=True)
        moved = 0
        for f in legacy:
            try:
                os.replace(os.path.join(THUMB, f), os.path.join(dst, f))
                moved += 1
            except Exception:
                pass
        _log_info_safe = globals().get("log_info")
        if _log_info_safe:
            _log_info_safe(f"归档历史缩略图 {moved} 个(无档位后缀) → {dst}")
        return moved
    except Exception:
        return 0

def _thumb_quality_load():
    """启动时读回上次选的档位。"""
    global THUMB_QUALITY
    try:
        if os.path.exists(_THUMB_QUALITY_FILE):
            q = (json.load(open(_THUMB_QUALITY_FILE, encoding="utf-8")) or {}).get("quality")
            if q in THUMB_PRESETS:
                THUMB_QUALITY = q
    except Exception:
        pass
    return THUMB_QUALITY

def _thumb_quality_save(q):
    global THUMB_QUALITY
    if q not in THUMB_PRESETS:
        return False
    THUMB_QUALITY = q
    try:
        os.makedirs(APP_DATA, exist_ok=True)
        json.dump({"quality": q}, open(_THUMB_QUALITY_FILE, "w", encoding="utf-8"))
    except Exception:
        pass
    return True

def _split_pximg_url(url):
    """把 pximg URL 拆成 (目录部分, 文件名主干, 扩展名)。
    例: https://i.pximg.net/c/250x250_80_a2/img-master/img/2026/08/01/00/06/56/147861698_p0_square1200.jpg
        -> ("img-master/img/2026/08/01/00/06/56", "147861698_p0_square1200", "jpg")
    """
    try:
        after = url.split("pximg.net/", 1)[1]
        # 去掉尺寸前缀 c/xxx/
        if after.startswith("c/"):
            after = after.split("/", 2)[2]
        dirpart, fname = after.rsplit("/", 1)
        if "." in fname:
            stem, ext = fname.rsplit(".", 1)
        else:
            stem, ext = fname, "jpg"
        return dirpart, stem, ext
    except Exception:
        return None, None, None

def _quality_url_variants(url, quality):
    """按档位返回候选 URL 列表(按优先级, 失败依次回退)。"""
    if not url or "i.pximg.net" not in url:
        return [url] if url else []
    dirpart, stem, ext = _split_pximg_url(url)
    if not dirpart:
        return [url]
    # 作品ID_页码 (如 147861698_p0): 去掉 _square1200 / _custom1200 等后缀
    base = stem.rsplit("_", 1)[0] if "_" in stem else stem
    pid_p = base                    # 例 147861698_p0
    base_url = f"https://i.pximg.net/{dirpart}"
    # 原图目录: dirpart 形如 "img-master/img/2026/08/..." 或 "custom-thumb/img/...",
    # 原图在 "img-original/img/2026/08/..." → 取 "img/" 之后的路径重新拼接
    _rest = dirpart.split("img/", 1)[1] if "img/" in dirpart else dirpart
    orig_base = f"https://i.pximg.net/img-original/img/{_rest}"
    if quality == "fast":
        return [url]                                     # 原样 250
    if quality == "normal":
        return [f"https://i.pximg.net/c/600x600/{dirpart}/{stem}.{ext}", url]
    if quality == "high":
        return [f"https://i.pximg.net/c/1200x1200/{dirpart}/{stem}.{ext}",
                f"https://i.pximg.net/c/1200x1200/{dirpart}/{base}_master1200.jpg",
                f"https://i.pximg.net/c/600x600/{dirpart}/{stem}.{ext}", url]
    if quality == "original":
        # 原图: img-original/img/ 下, 同名 jpg / png 都试
        return [f"{orig_base}/{pid_p}.jpg",
                f"{orig_base}/{pid_p}.png",
                f"https://i.pximg.net/c/1200x1200/{dirpart}/{base}_master1200.jpg",
                f"https://i.pximg.net/c/1200x1200/{dirpart}/{stem}.{ext}",
                url]
    return [url]

_thumb_quality_load()

# 启动时归档"档位混乱期"的历史缩略图(无档位后缀的 {pid}.jpg)。
# 那些文件里混着 250px 与 11MB 原图, 会让用户看到新旧混杂的画质。
# 放到线程里做, 不拖慢启动。
def _startup_thumb_migration():
    try:
        n = _purge_legacy_thumbs()
        if n:
            _dbg("THUMB-MIGRATE", f"归档历史缩略图 {n} 个 → data/_legacy_thumbs/")
        p = _purge_stale_parts()
        if p:
            _dbg("THUMB-MIGRATE", f"清理残留 .part 临时文件 {p} 个")
        c = _purge_corrupt_thumbs()
        if c:
            _dbg("THUMB-MIGRATE", f"归档损坏缩略图 {c} 个 → data/_corrupt_thumbs/")
    except Exception:
        pass

threading.Thread(target=_startup_thumb_migration, daemon=True).start()

# API 限速: 每 IP 每 5 秒最多 60 次 /api/ 请求(图片代理不限, 浏览器并发拉图不误伤)
_RATE = {}
_RATE_LOCK = threading.Lock()

# ── /media/ 流式下发用的并发闸门 ───────────────────────────────────────
# 为什么需要: 线程池只有 64 条(_MAX_THREADS), 而一条视频的 Range 连接会一直挂着
# 直到用户关掉播放器 —— 它不是"请求-响应"就结束的短连接。
# 不设闸门时, 10 个 4K 视频同时播放就能把整个服务拖死(连搜索都打不开,
# 用户看到的是"应用卡死了", 根本不会联想到是自己忘了关网页)。
# 6 是被验证过的安全值: 手机端同时播放+预加载最多 2~3 条,
# 留出余量给多设备/多标签页, 又不至于吃掉线程池。
_MEDIA_MAX_STREAMS = 6
_MEDIA_SEM = threading.BoundedSemaphore(_MEDIA_MAX_STREAMS)

# 扩展名 → Content-Type。缺了 .mov 会让手机把 QuickTime 当二进制下载;
# 缺了 .webm 则 Safari/Chrome 都拒绝播放(它们不看扩展名, 只看 MIME)。
_MEDIA_MIME = {
    ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".mov": "video/quicktime",
    ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".flv": "video/x-flv", ".ts": "video/mp2t",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
    ".avif": "image/avif", ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8",
}

# 单次流式响应的读盘块大小。256KB 是权衡: 太小(syscall 多, 4K 45Mbps 撑不住),
# 太大(1MB+)会让"只读 1.9MB moov"这种请求一次吃掉整块, 首帧反而变慢。
_MEDIA_CHUNK = 256 * 1024

# token(ACCESS_KEY) → 种 Cookie 时的来源IP 绑定: 防嗅探的 Cookie 在其他IP重放。
# 手机换 IP 会误伤 → 需先做路由器 DHCP 静态保留。值为 {ip: timestamp} 便于清理。
_TOKEN_IP = {}
_TOKEN_IP_LOCK = threading.Lock()

class H(BaseHTTPRequestHandler):
    timeout = 10  # socket 超时(秒): 防慢速 DoS, 慢连接占用线程超时自动回收

    def log_message(self, *a): pass

    def _ip_ok(self):
        """来源 IP 第一道闸。

        本机回环 / 显式白名单 / 私有网段 → 通过;
        公网 IP → 拒绝。私有网段不在这里免检, 它还要过 _auth_ok 的访问密钥。
        """
        ip = self.client_address[0]
        if ip in ALLOWED_IPS:
            return True
        # 环境变量兜底(逗号分隔), 不改代码加设备
        extra = os.environ.get("PIX_ALLOW_IPS", "")
        if extra:
            for e in extra.split(","):
                if e.strip() == ip:
                    return True
        # 私有网段放行(手机/平板/另一台电脑走这条), 真正的门槛是访问密钥
        try:
            if ipaddress.ip_address(ip).is_private and not ipaddress.ip_address(ip).is_loopback:
                return True
        except Exception:
            pass
        return False

    def _host_ok(self):
        """校验 Host 头, 挡 DNS rebinding。

        只放行两类: 回环主机名, 以及"本身就是私有 IP 字面量"的 Host。
        不接受任何域名 —— 攻击者把 evil.com 解析到 127.0.0.1 时,
        浏览器发的 Host 头就是 evil.com, 这里直接拒掉。
        """
        host = self.headers.get("Host") or ""
        try:
            hn = (urllib.parse.urlsplit("//" + host).hostname or "").strip().lower()
        except Exception:
            return False
        if not hn:
            return False
        if hn in ALLOWED_HOSTS:
            return True
        # 电脑局域网 IP 会变(192.168.0.30 → 192.168.1.7), 所以不写死具体地址,
        # 只认"Shape 上合法且属于私有网段的 IP 字面量"。
        try:
            hn_ip = ipaddress.ip_address(hn)
            if hn_ip.is_loopback:
                return True
            if hn_ip.is_private:
                return True
        except ValueError:
            pass
        extra = os.environ.get("PIX_ALLOW_HOSTS", "")
        if extra:
            for e in extra.split(","):
                if e.strip().lower() == hn:
                    return True
        return False

    def _auth_ok(self):
        """非本机设备必须带访问令牌(key参数或Cookie); 本机免key"""
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):
            return True
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if (q.get("key") or [""])[0] == ACCESS_KEY:
            self._set_cookie = True
            return True
        ck = self.headers.get("Cookie") or ""
        if f"pixkey={ACCESS_KEY}" in ck:
            # token 绑定 IP: Cookie 只认种下时的来源IP, 换IP重放 → 拒绝(防嗅探)
            with _TOKEN_IP_LOCK:
                bound = _TOKEN_IP.get(ACCESS_KEY)
                if bound is None:
                    # 服务重启后首次见 Cookie: 绑定当前 IP(向后兼容, 之后固定)
                    _TOKEN_IP[ACCESS_KEY] = ip
                    bound = ip
            if bound != ip:
                return False
            return True
        return False

    def _rate_ok(self):
        """API 限速(按路径类型分桶): /api/ 60次/5s; /thumb/ 300次/5s; ?key= 30次/5s。
        分桶原因: 一页渲染 200 张缩略图会把共享桶填满, 翻页的 /api/search
        被 429 吞掉 → 页码在累积但内容不更新 → "点几下没反应然后飞页"。
        (ip, kind) 各自独立计数, 互不挤占。"""
        ip = self.client_address[0]
        # 回环地址免限流。
        # 桌面版自己就是本机客户端: 打开界面/滚动一页就要打几十个 /api/ 和 /thumb/,
        # 5 秒 60 次的窗口会被自己撑爆 —— 用户看到的现象是"点几下就白屏/转圈",
        # 而日志里是 429, 极难联想到限流。
        # 限流的对象是局域网/手机端(走真实网卡 IP), 那些照旧限制。
        if ip in ("127.0.0.1", "::1", "localhost"):
            return True
        now = time.time()
        if self.path.startswith("/media/"):
            # 视频流单独一个桶, 且容量必须比 /api/ 大。
            # 播一条视频在 8 秒内会发 3~6 个 Range(0- 拿头 / 末尾拿 moov / 65536- 拉数据),
            # 用户再拖动进度条又是好几个。挤进 /api/ 的 60次/5s 会被自己撑爆 ——
            # 这个坑在 /thumb/ 上踩过一次(翻页 429 → 页码累积 → 飞页)。
            kind, cap = "media", 200
        elif self.path.startswith("/api/"):
            kind, cap = "api", 60
        elif self.path.startswith("/thumb/"):
            kind, cap = "thumb", 300   # 一页200张+翻页余量, 全缓存时毫秒级返回
        elif self.path.startswith("/") and "key=" in self.path:
            kind, cap = "key", 30   # key 校验端点: 防暴力枚举
        else:
            return True
        key = (ip, kind)
        with _RATE_LOCK:
            t = [x for x in _RATE.get(key, []) if now - x < 5.0]
            if len(t) >= cap:
                _RATE[key] = t
                return False
            t.append(now)
            _RATE[key] = t
            # 防条目无限增长: 超过 600 个桶时清理过期条目
            if len(_RATE) > 600:
                dead = [k for k, v in _RATE.items() if not v or now - v[-1] >= 5.0]
                for k in dead:
                    _RATE.pop(k, None)
        return True

    def _body_ok(self):
        """限制请求体大小, 防内存 DoS (最大 20MB)"""
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20 * 1024 * 1024:
            return False
        return True

    def _safe_thumb_url(self, url):
        """缩略图URL域名白名单校验"""
        try:
            hn = (urllib.parse.urlsplit(url).hostname or "").lower()
        except Exception:
            return False
        return any(hn == h or hn.endswith("." + h) for h in THUMB_ALLOW_HOSTS)

    def _safe_download(self, url, timeout=15, max_bytes=5*1024*1024, proxy=False):
        """安全下载: 禁重定向(防SSRF跳内网) + 大小上限 + 图片魔数校验。
        返回 (ok, data_bytes) 或 (False, 原因)。"""
        # ① 下载前白名单复查(防止调用方漏查)
        if not self._safe_thumb_url(url):
            return False, "domain"
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
                "Referer": urllib.parse.urlsplit(url).scheme + "://" + urllib.parse.urlsplit(url).netloc + "/",
            })
            if proxy:
                ph = urllib.request.ProxyHandler({"https": "socks5://127.0.0.1:10808", "http": "socks5://127.0.0.1:10808"})
                op = urllib.request.build_opener(ph)
            else:
                # ② 禁重定向: 自定义 handler, 302/301/303/307/308 一律不跟随
                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, *a, **k):
                        return None
                op = urllib.request.build_opener(NoRedirect)
            with op.open(req, timeout=timeout) as r:
                # ③ 若上游仍返回重定向状态码, 拒绝
                if r.status in (301, 302, 303, 307, 308):
                    return False, "redirect"
                data = r.read(max_bytes + 1)  # ④ 大小上限: 多读1字节判断超限
                if len(data) > max_bytes:
                    return False, "too_big"
                # ⑤ 图片魔数校验: JPEG/PNG/GIF/WebP
                if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
                        or data[:6] in (b"GIF87a", b"GIF89a") or data[:4] == b"RIFF"):
                    return False, "not_image"
                return True, data
        except Exception as e:
            return False, repr(e)[:60]

    def _origin_ok(self):
        """Origin/Referer 校验, 挡恶意网页 CSRF/图片探测打到 localhost。
        有 Origin/Referer 且来源不在本机/私网白名单 → 拒绝(跨站请求)。
        无 Origin/Referer(curl/爬虫/直接导航) → 放行; Origin:null(file页面/沙箱iframe) → 拒绝。"""
        o = self.headers.get("Origin") or self.headers.get("Referer") or ""
        if not o:
            return True
        if o.strip().lower() == "null":
            return False
        try:
            hn = (urllib.parse.urlsplit(o).hostname or "").strip().lower()
        except Exception:
            return False
        if hn in ("127.0.0.1", "localhost", "::1"):
            return True
        if hn in ALLOWED_IPS:
            return True
        try:
            import ipaddress
            if ipaddress.ip_address(hn).is_private:
                return True
        except Exception:
            pass
        return False

    def _deny(self, code=403, msg="Forbidden: not allowed. (pix_search_server)"):
        self.send_response(code)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(msg.encode("utf-8"))

    def _rid_begin(self):
        """每个请求分配一个 rid: 写日志、进响应头、出错时回给用户。"""
        self.rid = hk.new_rid() if hk is not None else "-"
        return self.rid

    def do_HEAD(self):
        """只对 /media/ 提供 HEAD。播放器/部分代理会先探元信息再决定是否 Range。"""
        _rid = self._rid_begin()
        try:
            if not (self._ip_ok() and self._host_ok()):
                self._deny()
                return
            if not (self._origin_ok() and self._auth_ok()):
                self._deny()
                return
            u = urllib.parse.urlparse(self.path)
            if u.path.startswith("/media/"):
                return self._serve_media(u, head_only=True)
            self._deny(405, "Method Not Allowed (pix_search_server)")
        except Exception:
            try:
                self._deny(500, "Internal Error (pix_search_server)")
            except Exception:
                pass

    def do_GET(self):
        _t0 = time.time()
        _rid = self._rid_begin()
        try:
            self._handle_get()
            if debug_on():
                _dbg("HTTP", f"GET {self.path[:120]} ok={int((time.time()-_t0)*1000)}ms rid={_rid}")
        except Exception as _e:
            if debug_on():
                import traceback
                _es = str(_e)
                _noise = ("10053" in _es or "10054" in _es or "ConnectionAborted" in type(_e).__name__
                          or "RemoteDisconnected" in type(_e).__name__ or "ConnectionReset" in type(_e).__name__)
                if not _noise:
                    _dbg("HTTP-ERR", f"GET {self.path[:120]} {type(_e).__name__}: {_e}", trace=traceback.format_exc()[-1500:])
            # 以前这里一律 400「Bad Request」—— 服务端 bug 被伪装成客户端错误,
            # 用户看不出是软件的锅, 也没法报给我们。现在区分开:
            #   * 畸形请求(URL 解析失败等) → 400, 不带堆栈
            #   * 其他异常                  → 500 + rid, 堆栈进 crash/app.log
            _es = str(_e)
            _noise = ("10053" in _es or "10054" in _es
                      or "ConnectionAborted" in type(_e).__name__
                      or "RemoteDisconnected" in type(_e).__name__
                      or "ConnectionReset" in type(_e).__name__
                      or "BrokenPipe" in type(_e).__name__)
            if _noise:
                return                      # 客户端断了, 不是错误
            if isinstance(_e, (ValueError, KeyError, AttributeError)) and "Invalid" in _es:
                try:
                    self._deny(400, "Bad Request (pix_search_server)")
                except Exception:
                    pass
                return
            try:
                if hk is not None:
                    hk.get_logger().error(
                        "http rid=%s GET %s 未捕获异常: %s: %s\n%s", _rid,
                        self.path[:200], type(_e).__name__, _e,
                        traceback.format_exc()[-2000:])
                self.send_json(500, {"ok": False, "code": "internal", "rid": _rid,
                                     "error": "内部错误(%s), 请把 rid 提供给开发者" % _rid})
            except Exception:
                pass

    def _serve_media(self, u, head_only=False):
        """/media/<source>/<id> —— 从本地媒体库把文件按需流式下发(支持 Range)。

        为什么需要这个路由: /api/local/open 走 os.startfile, 那是"在服务端这台机器上
        双击" —— 手机上按一下, 电脑弹播放器, 手机什么都没有。要在手机上看, 只能由
        服务端把字节流出去。

        为什么必须支持 Range(而不是简单整个文件吐出去):
          1) 一条视频 200MB~10GB, 手机内存扛不住"先下完再播";
          2) mp4 的 moov(索引)常常在文件末尾 —— Chromium 会先发 `bytes=<末尾>-`
             只读那 1.9MB 拿到时长, 再回头拉数据。服务端不认 Range 就永远开不了播;
          3) 拖进度条 = 发一个新的 Range, 没有 Range 就只能从头再下一遍。

        安全: 只接受 id, 路径由 _resolve_local 反查(内含 safe_path 越界校验),
        前端永远拿不到绝对路径。
        """
        parts = [x for x in u.path[len("/media/"):].split("/") if x]
        if len(parts) >= 2:
            src, mid = parts[-2], parts[-1]
        else:
            src, mid = "localmedia", (parts[0] if parts else "")

        r = _resolve_local(plugin_of(src), mid)
        if isinstance(r, str) and r.startswith("ERR:"):
            return self.send_json(400, {"ok": False, "error": r[4:]})
        path = r

        try:
            size = os.path.getsize(path)
            mtime = int(os.path.getmtime(path))
        except Exception:
            return self.send_error(404)

        ext = os.path.splitext(path)[1].lower()
        ctype = _MEDIA_MIME.get(ext, "application/octet-stream")

        # ETag 用 size+mtime: 文件不变就不重传；换了文件立刻失效。
        # 不用路径做 ETag —— 那等于把本地路径泄露进响应头。
        etag = '"%x-%x"' % (size, mtime)
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return

        # ---- 解析 Range ----
        # 只支持单区间(bytes=a-b / bytes=a- / bytes=-n)。多区间(multipart/byteranges)
        # 只有极少数播放器会用, 实现成本和收益不成比例 —— 遇到就直接按整文件回 200,
        # 这是 RFC 7233 允许的行为。
        start, end = 0, size - 1
        status = 200
        rng = (self.headers.get("Range") or "").strip()
        _rng_ok = False
        if rng.startswith("bytes=") and "," not in rng:
            m = re.match(r"^bytes=(\d*)-(\d*)$", rng)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                else:
                    # bytes=-N : 最后 N 字节。Chromium 读尾部 moov 走的就是这条。
                    n = int(m.group(2))
                    if n <= 0:
                        # bytes=-0 按 RFC 7233 是不可满足的(要"最后0个字节"),
                        # 回 416 而不是偷偷变成整个文件 —— 否则一个畸形请求
                        # 就能让服务器开始推 10GB。
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.send_header("Content-Length", "0")
                        self._sec_headers(cache="private, max-age=3600")
                        self.end_headers()
                        return
                    start = max(0, size - n)
                    end = size - 1
                if start > end or start >= size:
                    # 416 必须带 Content-Range: bytes */size, 否则播放器不知道真实长度
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self._sec_headers(cache="private, max-age=3600")
                    self.end_headers()
                    return
                status = 206
                _rng_ok = True

        length = end - start + 1

        # ---- 并发闸门 ----
        # 拿不到名额说明已有 6 条流在跑(手机开了好几个页面忘了关 / 多人同时看)。
        # 回 503 + Retry-After 而不是排队等 —— 排队会把线程占死,
        # 最后表现为"整个应用没反应", 用户根本不知道是自己开太多。
        if not _MEDIA_SEM.acquire(blocking=False):
            self.send_response(503)
            self.send_header("Retry-After", "2")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", "0")
            self._sec_headers()
            self.end_headers()
            return

        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if _rng_ok:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", self.date_time_string(mtime))
            # 缓存策略交给 _sec_headers 统一发(它默认 no-store, 会把播放器的
            # 拖动缓存关掉, 所以这里显式传 private)。
            self._sec_headers(csp=False, cache="private, max-age=3600")
            self.end_headers()

            # HEAD: 只要头, 不发 body。播放器/代理有时先探一次元信息。
            if head_only:
                return

            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(_MEDIA_CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 浏览器拿到 moov 就主动断开 —— 这是**正常行为**, 不是错误。
            # 不单独捕获会让 do_GET 的异常处理把它当服务端 bug 记日志/回 500。
            return
        except (pysocket.timeout, TimeoutError):
            # 播放器暂停/切走时不再读 socket, TCP 窗口填满后写操作会卡到 timeout。
            # 这是正常的"客户端暂时不收了", 不是故障 —— 它回来会重发 Range。
            return
        except Exception as e:
            _es = str(e)
            if "10053" in _es or "10054" in _es:
                return
            log_warn(f"媒体流中断 {src}/{mid}: {type(e).__name__}: {_es}")
            return
        finally:
            try:
                _MEDIA_SEM.release()
            except Exception:
                pass

    def _handle_get(self):
        _start_t = time.time()
        if not (self._ip_ok() and self._host_ok()):
            log_warn(f"拒绝访问: IP/Host 不在白名单 | Access denied: IP/Host not in whitelist")
            self._deny()
            return
        if not self._origin_ok():
            self._deny()
            return
        if not self._auth_ok():
            self._deny()
            return
        if not self._body_ok():
            self._deny(413, "Payload Too Large (pix_search_server)")
            return
        if not self._rate_ok():
            self._deny(429, "Too Many Requests (pix_search_server)")
            return
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith("/media/"):
            # 本地媒体库流式下发(手机端能播/能看图)。必须放在最前面:
            # 下面那一长串是 elif 链, 插进去容易漏改, 也说明它是独立语义的路由。
            return self._serve_media(u)
        if u.path == "/":
            log_debug(f"GET / 首页 | GET / index page")
            if getattr(self, "_set_cookie", False):
                # key 用后即清: 已种 Cookie, 302 跳到无 key 的 URL, key 不进地址栏/历史/日志。
                #
                # ★ 这里必须自己发 Set-Cookie。历史 bug: 这条 302 分支原来只送 Location,
                #   Cookie 只在 send_html 的 200 里种 —— 而 302 之后浏览器跟的是不带 key
                #   的 "/", 于是 _auth_ok 无 key 无 Cookie 直接 403, 手机永远进不来。
                #   也就是说"带 key 访问一次就记住一年"这条链路, 一直是断的。
                self.send_response(302)
                self.send_header("Location", "/")
                self._grant_token_cookie()
                self._sec_headers()
                self.end_headers()
                return
            _idx = _read_web("index.html")
            if _idx is None:
                # 资源丢了要给出可执行的提示, 不要静默白屏
                self.send_html("<h1>前端资源缺失</h1><p>找不到 web/index.html。"
                               "<br>源码运行: 确认 web/ 目录与 pix_search_server.py 同级。"
                               "<br>打包运行: 确认 PixivFavSearch.spec 的 datas 里包含 web/。</p>")
            else:
                self.send_html(_idx)
        elif u.path == "/env.js":
            # 桌面模式标志。以前靠服务端替换 index.html 里的 '__DESKTOP__',
            # 那样 index.html 就不能是纯静态文件。现在改由这个极小的脚本注入,
            # 静态文件不带任何占位符。禁止缓存, 免得切换模式后读到旧值。
            self.send_response(200)
            self._sec_headers()
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            # 桌面模式只对本机客户端成立。手机/平板走局域网 IP 连进来时, 服务端
            # 虽然是 exe(desktop_app 在跑), 但"打开链接"必须由手机自己完成 ——
            # 否则点一张图 → 电脑浏览器弹窗, 手机上什么也没发生(v1.8.1 修)。
            _from_loopback = self.client_address[0] in ("127.0.0.1", "::1")
            _is_desk = _DESKTOP_MODE and _from_loopback
            _env = ('window.PFS_ENV={desktop:"%s"};\n' % ("1" if _is_desk else "0")).encode("utf-8")
            self.send_header("Content-Length", str(len(_env)))
            self.end_headers()
            self.wfile.write(_env)

        elif u.path in ("/app.css", "/app.js"):
            # 静态前端资源。白名单查表, 不做目录遍历。
            _name = u.path.lstrip("/")
            _mime = _WEB_ASSETS.get(_name)
            _txt = _read_web(_name) if _mime else None
            if _txt is None:
                log_debug(f"静态资源缺失: {_name} | missing asset")
                self.send_json(404, {"ok": False, "error": f"资源不存在: {_name}"})
            else:
                self.send_asset(_txt, _mime)

        elif u.path.startswith("/viewer-img/"):
            # 查看器大图: 按当前预览档位取图(与缩略图共用同一套 URL 逻辑)
            # 路径形态同 /thumb/: /viewer-img/<id> 或 /viewer-img/<source>/<id>
            _vparts = [x for x in u.path[len("/viewer-img/"):].split("/") if x]
            if len(_vparts) >= 2:
                _vsrc, pid = _vparts[-2], _vparts[-1]
            else:
                _vsrc, pid = "pixiv", (_vparts[0] if _vparts else "")
            it = next((x for x in source_items(_vsrc) if str(x["id"]) == pid), None)
            if not it:
                return self.send_error(404)
            local = viewer_img_for(it)
            if not local:
                # 有外链的插件源(18comic 这类): 服务器拿不到图, 302 回远端让浏览器自己去取。
                # 缓存命中时上面就返回了, 这条只是兜底, 不至于直接 404 让卡片变碎图。
                _tu = (it.get("thumb") or "")
                if _tu.startswith("http"):
                    self.send_response(302)
                    self.send_header("Location", _tu)
                    self.end_headers()
                    return
                return self.send_error(404)
            try:
                mtime = int(os.path.getmtime(local))
                ims = self.headers.get("If-Modified-Since")
                if ims:
                    import email.utils as _eu
                    try:
                        ims_ts = int(_eu.mktime_tz(_eu.parsedate_tz(ims)))
                        if mtime <= ims_ts:
                            self.send_response(304)
                            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                            self.end_headers()
                            return
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                with open(local, "rb") as f:
                    data = f.read()
                self.send_response(200)
                _ct = "image/png" if local.lower().endswith(".png") else "image/jpeg"
                self.send_header("Content-Type", _ct)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                return self.send_error(404)
        elif u.path.startswith("/thumb/"):
            # 两种路径形态:
            #   /thumb/<id>              → pixiv(旧链接, 必须继续可用)
            #   /thumb/<source>/<id>     → 指定来源
            _parts = [x for x in u.path[len("/thumb/"):].split("/") if x]
            if len(_parts) >= 2:
                _src, pid = _parts[-2], _parts[-1]
            else:
                _src, pid = "pixiv", (_parts[0] if _parts else "")
            it = next((x for x in source_items(_src) if str(x["id"]) == pid), None)
            if not it:
                return self.send_error(404)
            # 解析 lang 参数(demo 模式时前端用 ?lang= 切换占位文字语言, user 模式忽略)
            lang = urllib.parse.parse_qs(u.query).get("lang", ["zh"])[0]
            if lang not in ("en", "zh"):
                lang = "zh"
            local = thumb_for(it, lang)
            if not local:
                # 同 /viewer-img/: 有外链的插件源, 缓存没有就 302 回远端图。
                _tu = (it.get("thumb") or "")
                if _tu.startswith("http"):
                    self.send_response(302)
                    self.send_header("Location", _tu)
                    self.end_headers()
                    return
                return self.send_error(404)
            # 304 支持: 浏览器带 If-Modified-Since 时零传输(图片不变)
            try:
                mtime = int(os.path.getmtime(local))
                ims = self.headers.get("If-Modified-Since")
                if ims:
                    import email.utils as _eu
                    try:
                        ims_ts = int(_eu.mktime_tz(_eu.parsedate_tz(ims)))
                        if mtime <= ims_ts:
                            self.send_response(304)
                            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                            self.end_headers()
                            return
                    except Exception:
                        pass
            except Exception:
                pass
            with open(local, "rb") as f:
                body = f.read()
            is_svg = local.endswith(".svg") or local.endswith(".netsvg")
            ctype = "image/svg+xml" if is_svg else "image/jpeg"
            if not is_svg:
                # 按文件真实内容判 Content-Type, 而不是按扩展名。
                # 原图是 PNG 时重采样可能失败, 缓存里会是 "PNG 数据 + .jpg 后缀";
                # 若报 image/jpeg, 浏览器会判为碎图
                # (实测抓到 133008140_original.jpg 里其实是 PNG 数据)。
                try:
                    with open(local, "rb") as _fh:
                        _hd = _fh.read(8)
                    if _hd[:8] == bytes([137, 80, 78, 71, 13, 10, 26, 10]):
                        ctype = "image/png"
                    elif _hd[:3] == b"GIF":
                        ctype = "image/gif"
                except Exception:
                    pass
            if is_svg:
                # 占位图(SVG): 可能被真图替换(重试成功后), 不 immutable,
                # 每次用 ETag 验证, 内容变了浏览器自动拉新
                import hashlib as _hl
                etag = '"' + _hl.md5(body).hexdigest()[:16] + '"'
                inm = self.headers.get("If-None-Match")
                if inm and inm == etag:
                    self.send_response(304)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("ETag", etag)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("ETag", etag)
            else:
                # 真图(jpg): 内容永不变化, immutable 浏览器零请求
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.send_header("Last-Modified", time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(os.path.getmtime(local))))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path.startswith("/assets/"):
            # 自定义横幅/头像: /assets/banner 或 /assets/avatar
            kind = u.path[len("/assets/"):].split("?")[0]
            if kind not in ("banner", "avatar"):
                return self.send_error(404)
            local = asset_path(kind)
            if not local:
                return self.send_error(404)
            with open(local, "rb") as f:
                body = f.read()
            ext = os.path.splitext(local)[1].lower()
            ct = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "image/jpeg")
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # --- 首次使用引导 API ---
        elif u.path == "/first-run":
            """首次使用引导页(HTML, 在 web/first-run.html)"""
            _fr = _read_web("first-run.html")
            if _fr is None:
                self.send_html("<h1>引导页资源缺失</h1><p>找不到 web/first-run.html。</p>")
            else:
                self.send_html(_fr)

        elif u.path == "/tutorial":
            """新手教程页(HTML, 在 web/tutorial.html) — v1.22.16"""
            _tu = _read_web("tutorial.html")
            if _tu is None:
                self.send_html("<h1>教程页资源缺失</h1><p>找不到 web/tutorial.html。</p>")
            else:
                self.send_html(_tu)

        else:
            # 新写法: 先查 http_kit 路由表。没注册的才 404。
            # 这样迁移可以一个一个做, 不用一次性重写 870 行的 if 链。
            if hk is not None and hk.dispatch("GET", u.path, u.query, b"", self):
                return
            self.send_error(404)

    def do_POST(self):
        _t0 = time.time()
        _rid = self._rid_begin()
        try:
            self._handle_post()
            if debug_on():
                _dbg("HTTP", f"POST {self.path[:120]} ok={int((time.time()-_t0)*1000)}ms rid={_rid}")
        except Exception as _e:
            _es = str(_e)
            _noise = ("10053" in _es or "10054" in _es
                      or "ConnectionAborted" in type(_e).__name__
                      or "RemoteDisconnected" in type(_e).__name__
                      or "ConnectionReset" in type(_e).__name__
                      or "BrokenPipe" in type(_e).__name__)
            if _noise:
                return
            # 与 do_GET 同一套分流: 服务端 bug 给 500 + rid, 不再伪装成 400
            if debug_on():
                _dbg("HTTP-ERR", f"POST {self.path[:120]} {type(_e).__name__}: {_e}",
                     trace=traceback.format_exc()[-1500:])
            try:
                if hk is not None:
                    hk.get_logger().error(
                        "http rid=%s POST %s 未捕获异常: %s: %s\n%s", _rid,
                        self.path[:200], type(_e).__name__, _e,
                        traceback.format_exc()[-2000:])
                self.send_json(500, {"ok": False, "code": "internal", "rid": _rid,
                                     "error": "内部错误(%s), 请把 rid 提供给开发者" % _rid})
            except Exception:
                pass

    def _handle_post(self):
        global BOOKMARKS, BOOKMARKS_LOAD_TIME, COLTAG_MAP
        if not (self._ip_ok() and self._host_ok()):
            self._deny()
            return
        if not self._origin_ok():
            self._deny()
            return
        if not self._auth_ok():
            self._deny()
            return
        if not self._body_ok():
            self._deny(413, "Payload Too Large (pix_search_server)")
            return
        if not self._rate_ok():
            self._deny(429, "Too Many Requests (pix_search_server)")
            return
        u = urllib.parse.urlparse(self.path)

        # ---- 请求体只读一次 ----
        # 老代码里每个 POST 分支都自己 self.rfile.read(n)。如果新路由表先读一遍,
        # 后面的分支就会读到空串; 反过来老分支先读、路由表就什么都拿不到。
        # 所以这里统一读一次, 再把读到的字节塞回 self.rfile(BytesIO),
        # 老分支的 read(n) 照旧工作, 两边都不受影响。
        _raw = b""
        try:
            _clen = int(self.headers.get("Content-Length") or 0)
        except Exception:
            _clen = 0
        if _clen > 0:
            try:
                _raw = self.rfile.read(_clen) or b""
            except Exception:
                _raw = b""
            try:
                import io as _io
                self.rfile = _io.BytesIO(_raw)
            except Exception:
                pass

        # ---- 已注册到路由表的接口优先(新写法) ----
        # 迁移可以一个一个做: 注册过的走校验+统一错误出口, 没注册的继续走老 if 链。
        if os.environ.get("PFS_DEBUG_BODY"):
            print("[DBG] POST %s clen=%s rawlen=%s ct=%s" % (
                u.path, _clen, len(_raw), self.headers.get("Content-Type")), flush=True)
        if hk is not None and hk.dispatch("POST", u.path, u.query, _raw, self):
            return

        # --- 收藏标签管理 API ---
        # DELETE /api/coltags/{name} — 删除标签
        m_del = _re.match(r"^/api/coltags/([^/]+)$", u.path)
        if m_del and self.command == "DELETE":
            name = urllib.parse.unquote(m_del.group(1))
            if name not in COLTAG_MAP:
                return self.send_json(404, {"error": "标签不存在"})
            del COLTAG_MAP[name]
            try:
                raw = {}
                for tag, ids in COLTAG_MAP.items():
                    raw[tag] = list(ids)
                with open(COLTAGS, "w", encoding="utf-8") as f:
                    json.dump(raw, f, ensure_ascii=False, indent=2)
            except Exception as e:
                return self.send_json(500, {"error": f"保存失败: {e}"})
            return self.send_json(200, {"ok": True})

        # POST /api/coltags/{name}/toggle — 切换作品是否在标签中
        # GET /api/coltags/{name}/works — 获取标签下的作品
        # (已搬到 _handle_get: 此处是 POST handler, GET 请求永远进不来)

        # --- 设置 API ---
        return self.send_error(404)

    def version_string(self):
        # 隐藏 Python/版本号, 不暴露服务器实现细节
        return ""

    def _sec_headers(self, csp=True, cache="no-store"):
        """通用安全响应头: nosniff + 防缓存 + 引用策略 + 框架隔离 + 请求号

        cache: 默认 no-store(接口响应一律不缓存)。
        媒体流要传 "private, max-age=3600" —— 否则 no-store 会把播放器的
        拖动进度条缓存彻底关掉, 每拖一次都要重新从服务器拉。
        (曾经这里是写死的, 结果媒体响应里出现两个 Cache-Control 头。)
        """
        _r = getattr(self, "rid", None)
        if _r:
            # 前端报错时把这个号一起带回来, 前后端就能对上同一次请求
            self.send_header("X-Request-Id", _r)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        # same-origin-allow-popups: 允许 window.open 的弹出窗口保持 opener 引用
        # (纯 same-origin 会让 FF 把跨域导航后的窗口句柄置 null → 无法控制跳转)
        self.send_header("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", cache)
        if csp:
            # 锁死可加载来源: 仅自身 + E站缩略图直链; 禁 iframe 嵌套
            # blob: 是给前端缩略图预取缓存用的 —— app.js 把 /thumb/ 取成 Blob
            # 再 createObjectURL，<img src="blob:..."> 必须放行，否则图全被 CSP 拦掉。
            self.send_header("Content-Security-Policy",
                "default-src 'self'; "
                "img-src 'self' blob: https://ehgt.org data:; "
                "media-src 'self' blob: data:; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")

    def _grant_token_cookie(self):
        """种下会话 Cookie 并登记 token→IP 绑定(防嗅探重放)。

        注意: 不设 Secure —— 服务是 HTTP, 设了手机浏览器会直接拒收 Cookie,
        登录永远不生效(这个坑真踩过)。
        """
        self.send_header("Set-Cookie",
                         f"pixkey={ACCESS_KEY}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax")
        with _TOKEN_IP_LOCK:
            _TOKEN_IP[ACCESS_KEY] = self.client_address[0]

    def send_html(self, html):
        body = html.encode("utf-8")
        self.send_response(200)
        if getattr(self, "_set_cookie", False):
            # 手机等非本机设备首次带 key 访问时种下会话 Cookie, 之后免 key
            self._grant_token_cookie()
        self._sec_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_asset(self, text, mime):
        """发一个静态文本资源(css/js)。不走 send_html: 资源不该种 cookie。"""
        body = text.encode("utf-8")
        self.send_response(200)
        self._sec_headers()
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        """发 JSON 响应, 并返回 SENT。

        返回 SENT 是为了让路由表 handler 可以写成 `return self.send_json(...)`:
        dispatch 看到 SENT 就知道响应已发出, 不会再多发一遍 200 {ok:true}
        (多发一次会让响应体拼接、HTTP 消息损坏, 前端报 ERR_INVALID_HTTP_RESPONSE)。
        """
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._sec_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return hk.SENT if hk is not None else None


FIRST_RUN_HTML = None  # 已搬到 web/first-run.html

INDEX = None  # 已搬到 web/index.html + app.css + app.js(2026-11-28 B1 拆架构)。
# 留个 None 占位: 旧代码/外部脚本若还引用 INDEX 会立刻报错, 而不是悄悄读到一个空串。

# --- 可复用的启动/停止函数(供 desktop_app 导入调用) ---
_server = None
# --- 外部窗口回调(desktop_app 启动时注册, 避免 exe 里循环 import) ---
_OPEN_EXTERNAL_WINDOW_CB = None

def register_open_window_callback(cb):
    """desktop_app 启动时调用, 把 open_external_window 注册进来。
    /api/open-work 通过回调开新 WebView 窗口, 不直接 import desktop_app
    (exe 里它是 __main__, import 会重新加载副本导致托盘死锁)。"""
    global _OPEN_EXTERNAL_WINDOW_CB
    _OPEN_EXTERNAL_WINDOW_CB = cb

_OPEN_BROWSER_CB = None

def register_browser_callback(cb):
    """desktop_app 启动时注册: 用系统默认浏览器打开链接(默认模式)。"""
    global _OPEN_BROWSER_CB
    _OPEN_BROWSER_CB = cb

# 桌面模式标记: desktop_app 启动时置 True。
# 前端据此决定跳转方式 —— WebView2 里 window.open('', '_blank') 会弹出
# 空窗口(about:), Windows 找不到 about 协议处理器就弹"获取打开此'about'
# 链接的应用"对话框。所以桌面模式下绝不走 window.open。
_DESKTOP_MODE = False

def set_desktop_mode(on=True):
    global _DESKTOP_MODE
    _DESKTOP_MODE = bool(on)

_START_LOGIN_CB = None

def register_login_callback(cb):
    """desktop_app 启动时注册: 拉起 WebView2 登录窗口(带 CDP 9223)。"""
    global _START_LOGIN_CB
    _START_LOGIN_CB = cb

def _auto_resume_prefetch():
    """启动 8s 后自动恢复缩略图预载(还有未完成的才跑)。
    WebView2 的 HTTP 缓存不持久化(WebView2Data 为空), 重启后浏览器缓存全丢;
    靠服务器磁盘缓存 + 自动补全, 保证翻页秒开不依赖浏览器缓存。"""
    def _delayed():
        time.sleep(8)
        try:
            pending = sum(
                1 for it in BOOKMARKS
                if not _thumb_cached(str(it.get("id", "")))
                and ("i.pximg.net" in (it.get("url") or "") or "s.pximg.net" in (it.get("url") or "")))
            if pending > 20:   # 剩太多才自动跑(零星几张留给按需下载)
                started = start_thumb_prefetch()
                print(f"[预载] 检测到 {pending} 张未缓存, 自动恢复预载: {started}")
            else:
                print(f"[预载] 仅剩 {pending} 张未缓存, 走按需下载")
        except Exception as e:
            print(f"[预载] 自动恢复异常: {e}")
    threading.Thread(target=_delayed, daemon=True).start()

# ============================================================================
# 已迁移到 http_kit 路由表的接口
# ============================================================================
# 为什么迁移(而不是继续往 _handle_get 的 if 链里加):
#   1) 参数校验只写一次: Field 声明 → 自动转类型/查取值/报错, 不用每个接口
#      自己 parse_qs() + int() + if 越界 + 拼自己的错误文案;
#   2) 错误出口统一: raise hk.ApiError(code, msg) 就是业务错误, 其他异常一律
#      500 + rid, 前端永远拿到同一个 {ok, code, error, rid} 形状;
#   3) 每个请求有 rid, 用户把界面上的号码贴过来, 直接 grep 日志定位。
# 迁移清单可用 GET /api/routes 查(能看出还剩多少还挂在老 if 链里)。
if hk is not None:

    @hk.route("GET", "/api/ping")
    def api_ping(req, p):
        """存活探针: 不碰任何数据文件, 用来区分「服务没起」和「数据没加载」。"""
        return {"ok": True, "pong": True,
                "uptime_s": round(time.time() - _START_TS, 1),
                "rid": getattr(req, "rid", "-")}

    @hk.route("GET", "/api/version")
    def api_version(req, p):
        """当前版本 + 是否有新版本(启动时后台查过一次 GitHub)。"""
        v = LATEST_VER
        return {
            "current": VERSION,
            "checking": v.get("checking", False),
            "ok": v.get("ok", False),
            "latest": v.get("version"),
            "url": v.get("url"),
            "update": bool(v.get("ok") and v.get("version") and _ver_gt(v["version"], VERSION)),
            "edition": EDITION,
            # ── 运行环境自检 (v1.6.8) ──
            # 打包版在全新机器上跑, 用户看得见的问题只有"视频缩略图全是空白"。
            # 原因通常是没装 ffmpeg, 而它又不在打包范围里(单文件 212 MB)。
            # 这里把"有没有"和"在哪"如实报出来, 前端据此给出可操作的提示,
            # 而不是让用户对着一堆空白缩略图猜。
            "env": _env_report(),
        }

    def _env_report():
        """运行环境自检: ffmpeg / 数据目录 / 打包模式 / 版本。"""
        try:
            import local_media as _lm
            ff = _lm.find_ffmpeg()
        except Exception:
            ff = ""
        rep = {
            "frozen": bool(getattr(sys, "frozen", False)),
            "ffmpeg": bool(ff),
            "ffmpeg_path": ff or "",
            "app_data": APP_DATA,
            "data_dir": OUT,
            "portable": PORTABLE_MODE,
        }
        if not ff:
            rep["ffmpeg_hint"] = (
                "视频缩略图需要 ffmpeg。两种任选其一：\n"
                "· 把 ffmpeg.exe 放到程序所在目录（与 PixivFavSearch.exe 同级）\n"
                "· 或在命令行执行  winget install Gyan.FFmpeg\n"
                "放好后重启程序即可，已生成的缩略图不会重做。"
            )
        return rep

    @hk.route("GET", "/api/debug/status", query={"tail": hk.Int(1, 5000, default=50)})
    def api_debug_status(req, p):
        """DEBUG 状态 + 日志尾部。

        tail 以前是 int(parse_qs(...)[0]) 外面套一个裸 except —— 非法值静默变 50,
        用户拿不到任何提示。现在非法值直接 400 并说明取值范围。
        """
        tail = ""
        try:
            if os.path.exists(_DEBUG_FILE):
                with open(_DEBUG_FILE, encoding="utf-8") as f:
                    tail = "".join(f.readlines()[-p["tail"]:])
        except Exception as e:
            hk.get_logger().warning("debug/status 读日志失败: %r", e)
        return {"on": _DEBUG["on"], "log_file": _DEBUG_FILE, "tail": tail}

    @hk.route("POST", "/api/client-error",
              body={"msg":   hk.Str(default="", maxlen=2000),
                    "stack": hk.Str(default="", maxlen=8000),
                    "url":   hk.Str(default="", maxlen=500),
                    "rid":   hk.Str(default="", maxlen=40)})
    def api_client_error(req, p):
        """前端崩溃/未捕获错误回流。

        没有这条通道的时候, 用户说「点了没反应」, 我们手上只有服务端日志 ——
        而错误其实发生在前端。有了它, window.onerror / unhandledrejection 会带
        同一个 rid 一起落到 app.log, 前后端能对上号。
        """
        hk.get_logger().error(
            "client-error in_rid=%s srv_rid=%s url=%s\n    msg=%s\n    stack=%s",
            p["rid"] or "-", getattr(req, "rid", "-"),
            p["url"][:200], p["msg"][:500], p["stack"][:2000])
        return {"ok": True}

    @hk.route("GET", "/api/coltags")
    def api_coltags(req, p):
        """返回用户自建收藏标签（带数量），供前端下拉。

        ★ v1.14.0 起多返回 r18 计数：安全模式下前端需要知道
        「这个分组里有几张能看」。实测：「狩」58 条全 R-18，安全模式下
        一张都显示不出来，只给总数会让人以为搜坏了。
        只需一次遍历 BOOKMARKS 建索引，不增加额外开销。"""
        reload_pixiv_if_changed()
        # ★ 判断标准必须和 _pub() 完全一致，否则下拉告诉用户"14 张可见"
        # 实际进去只有 9 张 —— 实测差 5 张就是这么来的。
        # _pub 里 isR18 = xRestrict>0 or sl>=6 or 标签含 r-18
        _R18_TAGS = {"r-18", "r-18g", "r18", "r18g"}
        def _is_r18(it):
            if it.get("xRestrict", 0) > 0:
                return True
            if it.get("sl", 0) >= 6:
                return True
            for t in it.get("tags") or []:
                if str(t).strip().lower() in _R18_TAGS:
                    return True
            return False
        def _is_masked(it):
            """和 _pub() 里 isMasked 的判断保持一致。
            实测：「爽」分组 75 条里有 19 条不是 R-18，但那 19 条的封面
            全是 limit_unknown_360.png（画早已取不到）—— 只按 R18 算
            会告诉用户"19 张可见"，点进去却一片空白。"""
            u = it.get("url", "")
            return bool(it.get("isMasked", False)) or ("limit_" in u) \
                or ("common/images/" in u) or (not u)
        r18_map = {}
        dead_map = {}
        hid_map = {}
        for it in BOOKMARKS:
            _id = str(it.get("id", ""))
            if _id:
                r18_map[_id] = _is_r18(it)
                dead_map[_id] = _is_masked(it)
                hid_map[_id] = _hid_key("pixiv", _id) in _HIDDEN_IDS
        # ?work=<id> —— 前端"加入收藏"弹层要显示"这个分组里有没有它"。
        # 不传就不算, 免得每次拉列表都多做一遍集合查询。
        _work = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query).get("work", [""])[0].strip()
        ct = []
        for k, v in sorted(COLTAG_MAP.items(), key=lambda x: -len(x[1])):
            n_r18 = sum(1 for i in v if r18_map.get(str(i)))
            n_dead = sum(1 for i in v if dead_map.get(str(i)))
            n_hid = sum(1 for i in v if hid_map.get(str(i)))
            _row = {"tag": k, "count": len(v), "r18": n_r18,
                    "masked": n_dead, "manHidden": n_hid}
            if _work:
                _row["has"] = _work in v
            ct.append(_row)
        return {"total": len(ct), "tags": ct}

    @hk.route("GET", "/api/plugins")
    def api_plugins(req, p):
        """插件列表(供设置页渲染开关 + 目录编辑)。"""
        if is_lite():
            # v1.22.17 方案A 内测: 只回 Pixiv(其它四源的 config 里有用户本地路径, 不外发)
            return {"plugins": [], "active": list(real_sources()), "edition": EDITION,
                    "lite": True}
        out = []
        for p in PLUGIN_LIST:
            q = _copy.deepcopy(p)
            q["count"] = len(PLUGIN_DATA.get(q.get("id"), []))
            if q.get("id") in PLUGIN_ERR:
                q["error"] = PLUGIN_ERR[q["id"]]
            if q.get("id") in PLUGIN_STATS:
                q["stats"] = PLUGIN_STATS[q["id"]]
            out.append(q)
        return {"plugins": out, "active": list(real_sources()), "edition": EDITION}

    @hk.route("GET", "/api/plugins/reload")
    def api_plugins_reload(req, p):
        """手动重载全部插件。"""
        if _lite_deny(req, "数据源重载"):
            return hk.SENT
        load_plugin_config()
        load_plugins()
        return {"ok": True,
                                    "counts": {k: len(v) for k, v in PLUGIN_DATA.items()},
                                    "active": list(real_sources())}

    @hk.route("GET", "/api/thumb-quality")
    def api_thumb_quality(req, p):
        # GET: 读取当前档位与可选档位(写入走 _handle_post)
        return {"quality": THUMB_QUALITY,
                             "presets": {k: {"label": v["label"], "desc": v["desc"],
                                             "size": v["size"]} for k, v in THUMB_PRESETS.items()}}

    @hk.route("GET", "/api/thumb-prefetch/status")
    def api_prefetch_status(req, p):
        """预载进度查询"""
        p = dict(_PREFETCH)
        p["pending"] = max(0, p["total"] - p["done"])
        if p["running"] and p["done"] > 0 and p["t_start"]:
            rate = p["done"] / max(0.1, time.time() - p["t_start"])
            p["eta_s"] = int(p["pending"] / max(0.01, rate)) if rate > 0 else -1
        else:
            p["eta_s"] = -1
        # 本地缓存总量
        try:
            p["cached"] = sum(1 for f in os.listdir(THUMB) if f.endswith(".jpg"))
        except Exception:
            p["cached"] = -1
        return p

    @hk.route("GET", "/api/import-status")
    def api_import_status(req, p):
        return import_status()

    @hk.route("GET", "/api/local/stats", query={"pid": hk.Str(default="localmedia", maxlen=40)})
    def api_local_stats(req, p):
        """本地媒体库统计: 总数 / 总大小 / 0字节数 / 扩展名分布。"""
        if _lite_deny(req, "本地媒体库统计"):
            return hk.SENT
        pid = p["pid"]
        st = PLUGIN_STATS.get(pid) or {}
        return {
            "ok": True, "pid": pid,
            "stats": st,
            "error": PLUGIN_ERR.get(pid, ""),
            "enabled": bool(plugin_of(pid) and plugin_of(pid).get("enabled")),
        }

    @hk.route("GET", "/api/local/diagnose", query={"pid": hk.Str(default="localmedia", maxlen=40)})
    def api_local_diagnose(req, p):
        """本地媒体库"为什么有问题"的诊断汇总 —— 给前端顶部红条提供数据。

        为什么放服务端而不是前端自己算:
          浏览器一页只拿 200 条, 而 0 字节文件可能落在任意页。前端要算
          "有几个 / 集中在哪一批" 就得把 2586 条全拉下来, 等于翻 13 页。
          这批文件是**同一时刻批量失败**的(实测 56/58 集中在 2026-10-31 那
          一分钟), 那种"批次特征"只有全量数据在手才看得出来 —— 而这正是
          能帮用户判断成因的关键信息, 不是数字本身。

        返回:
          zero_count / zero_bytes   全是 0 字节的文件数
          batches                   按 (年-月-日 时:分) 归组的 0 字节文件
          unpreviewable             浏览器打不开但文件本身没坏的(压缩包/pdf/exe…)
          tiny_video_count          非空但 <64KB 的视频(疑似下载中断)
        """
        if _lite_deny(req, "本地媒体库诊断"):
            return hk.SENT
        pid = p["pid"]
        items = PLUGIN_DATA.get(pid) or []
        # 浏览器没有任何内建查看器的扩展名。.txt/.log 在 v1.10.0 起内嵌显示了,
        # 所以从"打不开"里挪出来 —— 否则诊断条会告诉用户"7 个 txt 打不开",
        # 而实际上 viewer 里已经能看。
        UNPREVIEWABLE = {".rar", ".zip", ".7z", ".pdf", ".exe", ".swf", ".url",
                         ".001", ".002", ".003", ".004", ".005", ".006"}

        zeros = [x for x in items if x.get("zero")]
        by_batch = {}
        zero_ext = {}
        for x in zeros:
            # 同一分钟落盘的归成一批。用 mtime 而不是文件名里的时间:
            # 文件名是 Telegram 的"消息时间", mtime 才是真正写盘时刻,
            # 批量失败看的是写盘时刻集不集中。
            mt = int(x.get("mtime") or 0)
            label = time.strftime("%Y-%m-%d %H:%M", time.localtime(mt)) if mt else "未知时间"
            b = by_batch.setdefault(label, {"label": label, "count": 0, "bytes": 0, "exts": {}})
            b["count"] += 1
            b["bytes"] += int(x.get("size") or 0)
            e = (x.get("ext") or "").lower() or "(无扩展名)"
            b["exts"][e] = b["exts"].get(e, 0) + 1
            zero_ext[e] = zero_ext.get(e, 0) + 1
        batches = sorted(by_batch.values(), key=lambda b: (-b["count"], b["label"]))
        # 再按"天"聚合一次。为什么需要两级:
        #   按分钟分组能看出"同一分钟批量失败", 但一批下载可能横跨好几分钟
        #   (实测 56 个 0 字节 mp4 散在 00:21~00:25 这 5 分钟里)。
        #   只报"最大的那分钟 31 个 = 53%"反而弱化了结论 —— 按天看是
        #   56/58 = 96.5%, 那才是一眼能判断"就是那一次下载炸了"的数字。
        by_day = {}
        for x in zeros:
            mt = int(x.get("mtime") or 0)
            day = time.strftime("%Y-%m-%d", time.localtime(mt)) if mt else "未知日期"
            d = by_day.setdefault(day, {"day": day, "count": 0, "first": None, "last": None})
            d["count"] += 1
            if mt:
                if d["first"] is None or mt < d["first"]:
                    d["first"] = mt
                if d["last"] is None or mt > d["last"]:
                    d["last"] = mt
        days = []
        for d in sorted(by_day.values(), key=lambda v: -v["count"]):
            span = ""
            if d["first"] and d["last"]:
                f = time.strftime("%H:%M", time.localtime(d["first"]))
                l = time.strftime("%H:%M", time.localtime(d["last"]))
                span = f if f == l else ("%s ~ %s" % (f, l))
            days.append({"day": d["day"], "count": d["count"], "span": span})

        unprev = [x for x in items
                  if not x.get("zero") and (x.get("ext") or "").lower() in UNPREVIEWABLE]
        unprev_ext = {}
        for x in unprev:
            e = (x.get("ext") or "").lower()
            unprev_ext[e] = unprev_ext.get(e, 0) + 1

        # 非空但内容坏(下载中断留下半截)。没法静态判断内容,
        # 只给一个可疑阈值: 视频 < 64KB 基本必然是坏的。
        # 命名写 "疑似", 不让用户当成确切结论。
        tiny_video = [x for x in items
                      if x.get("kind") == "video" and 0 < int(x.get("size") or 0) < 65536]
        return {
            "ok": True, "pid": pid,
            "total": len(items),
            "zero_count": len(zeros),
            "zero_bytes": sum(int(x.get("size") or 0) for x in zeros),
            "zero_exts": zero_ext,
            "batches": batches[:8],
            "days": days[:5],
            "unpreviewable_count": len(unprev),
            "unpreviewable_exts": unprev_ext,
            "tiny_video_count": len(tiny_video),
            "sample_zero": [x.get("title") or "" for x in zeros[:5]],
        }

    @hk.route("GET", "/api/routes")
    def api_routes(req, p):
        """已迁移接口清单(B1 进度表)。"""
        items = [{"method": r.method, "path": r.path, "doc": r.doc[:80]}
                 for r in sorted(hk.ROUTES.values(), key=lambda x: (x.path, x.method))]
        return {"ok": True, "count": len(items), "items": items}

    @hk.route("GET", "/api/coltags/<name>/works")
    def api_coltag_works(req, _q):
        """取某个收藏标签下的作品(limit 可选)"""
        _u = urllib.parse.urlparse(req.path)
        # GET /api/coltags/{name}/works — 获取标签下的作品
        # (此路由曾在 _handle_post 里但条件是 GET, 永远匹配不到 → 收藏夹点不进去)
        #
        # ★ 必须用 _u.path 而不是 req.path 做正则。前端请求带 ?limit=60,
        #   而正则以 $ 锚定结尾 → 带 query 就永远匹配不上 → .match() 返回 None
        #   → .group(1) 直接 AttributeError, 表现为"点任何收藏标签都 500"。
        _m = _re.match(r"^/api/coltags/([^/]+)/works$", _u.path)
        if not _m:
            return req.send_json(400, {"error": "路径不匹配", "path": req.path})
        name = urllib.parse.unquote(_m.group(1))
        if name not in COLTAG_MAP:
            return req.send_json(404, {"error": "标签不存在"})
        ids = COLTAG_MAP[name]
        items = [_pub(it, []) for it in BOOKMARKS if str(it.get("id")) in ids]
        # limit 参数(收藏夹封面只需要最新几张, 不用全量拉)
        try:
            lim = int(urllib.parse.parse_qs(_u.query).get("limit", [0])[0])
        except Exception:
            lim = 0
        if lim > 0:
            items = items[:lim]
        req.send_json(200, {"total": len(COLTAG_MAP[name]), "tag": name, "items": items})

        return hk.SENT

    @hk.route("GET", "/api/import")
    def api_import_get(req, _q):
        """查询 Pixiv 收藏导入进度(POST 启动走 api_import_start)"""
        return import_status()

    @hk.route("GET", "/api/first-run/status")
    def api_firstrun_status(req, _q):
        """首跑状态: cookie / uid / Edge CDP 可用性"""
        """返回首次使用状态"""
        import pixiv_export as _pe
        cookies_exist = os.path.exists(_pe.COOKIE_FILE)
        uid = ""
        count = 0
        if cookies_exist:
            try:
                _c = json.load(open(_pe.COOKIE_FILE, "r", encoding="utf-8"))
                count = len(_c)
                uid = _pe._detect_uid(_c)
            except Exception:
                pass
        # 检查 Edge CDP 是否可用
        edge_available = False
        try:
            import http.client
            _ec = http.client.HTTPConnection("127.0.0.1", 9222, timeout=2)
            _ec.request("GET", "/json")
            _er = _ec.getresponse()
            _et = json.loads(_er.read())
            _ec.close()
            edge_available = any(t.get("type") == "page" for t in _et)
        except Exception:
            pass
        req.send_json(200, {
            "first_run": not cookies_exist,
            "cookies_exist": cookies_exist,
            "cookie_count": count,
            "uid": uid,
            "edge_available": edge_available,
            # v1.22.17: 前端据此显示「已登录 — 点击导入收藏」; 之前缺 ready 导致提示永远走不到
            "ready": bool(cookies_exist and uid),
            "edition": EDITION,
        })

        return hk.SENT

    @hk.route("POST", "/api/coltags/<name>/toggle")
    def api_coltag_toggle(req, _q):
        """切换某作品是否在某个收藏标签里"""
        _m = _re.match(r"^/api/coltags/([^/]+)/toggle$", req.path)
        name = urllib.parse.unquote(_m.group(1))
        name = urllib.parse.unquote(_m.group(1))
        if name not in COLTAG_MAP:
            return req.send_json(404, {"error": "标签不存在"})
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        work_id = str(data.get("work_id", ""))
        if not work_id:
            return req.send_json(400, {"error": "缺少 work_id"})
        added = False
        if work_id in COLTAG_MAP[name]:
            COLTAG_MAP[name].discard(work_id)
        else:
            COLTAG_MAP[name].add(work_id)
            added = True
        try:
            _save_coltags()
        except Exception as e:
            return req.send_json(500, {"error": f"保存失败: {e}"})
        return req.send_json(200, {"ok": True, "added": added, "count": len(COLTAG_MAP[name])})

        return hk.SENT

    @hk.route("GET", "/api/hidden")
    def api_hidden(req, _q):
        """手动隐藏清单。可选 ?source=pixiv 只看某个源。"""
        _u = urllib.parse.urlparse(req.path)
        _src = urllib.parse.parse_qs(_u.query).get("source", [""])[0].strip()
        ids = sorted(_HIDDEN_IDS)
        if _src:
            ids = [i for i in ids if i.startswith(_src + ":")]
        return {"ok": True, "count": len(ids), "ids": ids}

    @hk.route("POST", "/api/hidden/set")
    def api_hidden_set(req, _q):
        """批量标记"安全模式不可见"。

        body: {"items":[{"id":"123","source":"pixiv"}], "hidden":true}
        hidden=false 就是取消标记(恢复可见)。
        返回 changed = 真正发生变化的条数 —— 重复点同一个不会虚报。
        """
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        items = data.get("items") or []
        if not isinstance(items, list) or not items:
            return req.send_json(400, {"error": "缺少 items"})
        want = bool(data.get("hidden", True))
        keys = []
        for it in items:
            if isinstance(it, dict):
                _i = str(it.get("id", "")).strip()
                _s = str(it.get("source") or "pixiv").strip() or "pixiv"
            else:
                _i, _s = str(it).strip(), "pixiv"
            if _i:
                keys.append(_hid_key(_s, _i))
        if not keys:
            return req.send_json(400, {"error": "没有合法的 id"})
        changed = 0
        for k in keys:
            if want:
                if k not in _HIDDEN_IDS:
                    _HIDDEN_IDS.add(k)
                    changed += 1
            else:
                if k in _HIDDEN_IDS:
                    _HIDDEN_IDS.discard(k)
                    changed += 1
        if changed and not save_safe_hidden():
            return req.send_json(500, {"error": "保存失败"})
        log_debug(f"手动隐藏: hidden={want} changed={changed} total={len(_HIDDEN_IDS)}")
        return {"ok": True, "changed": changed, "hidden": want, "count": len(_HIDDEN_IDS)}

    # ---------------- 手工标签 ----------------
    @hk.route("GET", "/api/mtags")
    def api_mtags(req, p):
        """所有手工标签 + 各挂了几条, 供「加标签」弹层与搜索建议用。"""
        tags = [{"name": t, "count": len(keys)} for t, keys in _MTAG_INDEX.items()]
        tags.sort(key=lambda x: (-x["count"], x["name"]))
        return {"ok": True, "tags": tags, "tagged": len(_MTAG_BY_KEY),
                "total": sum(len(v) for v in _MTAG_INDEX.values())}

    @hk.route("POST", "/api/mtags/apply")
    def api_mtags_apply(req, _q):
        """批量打标签 / 去标签。

        body: {"items":[{"id":"1","source":"pixiv"}], "tags":["巨乳","黑丝"],
               "action":"add"|"remove"|"set"}
        add = 并上这些标签; remove = 摘掉这些标签; set = 整组替换成这些标签。
        changed 只算真正发生变化(条目,标签)对, 重复提交不会虚报。
        """
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        items = data.get("items") or []
        if not isinstance(items, list) or not items:
            return req.send_json(400, {"error": "缺少 items"})
        action = str(data.get("action") or "add").lower()
        if action not in ("add", "remove", "set"):
            return req.send_json(400, {"error": "action 只能是 add/remove/set"})
        raw_tags = data.get("tags") or []
        if not isinstance(raw_tags, list):
            raw_tags = [raw_tags]
        tags = []
        for t in raw_tags:
            nm = _mtag_norm(t)
            if nm and nm not in tags:
                tags.append(nm)
        if action == "add" and not tags:
            return req.send_json(400, {"error": "没有有效标签"})
        # action=set 允许空 tags —— 那是"把这批的标签全清空", 合法操作
        keys = []
        for it in items:
            if isinstance(it, dict):
                _i = str(it.get("id", "")).strip()
                _s = str(it.get("source") or "pixiv").strip() or "pixiv"
            else:
                _i, _s = str(it).strip(), "pixiv"
            if _i:
                keys.append(_hid_key(_s, _i))
        if not keys:
            return req.send_json(400, {"error": "没有合法的 id"})
        changed = 0
        for k in keys:
            cur = list(_MTAG_BY_KEY.get(k) or [])
            if action == "set":
                for t in cur:
                    if t not in tags:
                        _mtag_index_del(k, t)
                        changed += 1
                for t in tags:
                    if t not in (_MTAG_BY_KEY.get(k) or []):
                        if len(_MTAG_BY_KEY.get(k) or []) >= _MTAG_MAX_PER_ITEM:
                            break
                        _mtag_index_add(k, t)
                        changed += 1
            elif action == "add":
                for t in tags:
                    if t not in (_MTAG_BY_KEY.get(k) or []):
                        if len(_MTAG_BY_KEY.get(k) or []) >= _MTAG_MAX_PER_ITEM:
                            break
                        _mtag_index_add(k, t)
                        changed += 1
            else:  # remove
                for t in tags:
                    if t in (_MTAG_BY_KEY.get(k) or []):
                        _mtag_index_del(k, t)
                        changed += 1
        if changed and not save_manual_tags():
            return req.send_json(500, {"error": "保存失败"})
        log_debug("手工标签: action=%s items=%d tags=%d changed=%d" % (action, len(keys), len(tags), changed))
        # 顺带回新的条目标签, 前端不用再问一次
        return {"ok": True, "changed": changed, "tags": tags,
                "items": {k: list(_MTAG_BY_KEY.get(k) or []) for k in keys}}

    @hk.route("POST", "/api/mtags/delete")
    def api_mtags_delete(req, _q):
        """整块删掉一个标签(从所有条目上摘掉)。body: {"name":"巨乳"}"""
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        nm = _mtag_norm(data.get("name"))
        if not nm:
            return req.send_json(400, {"error": "缺少 name"})
        keys = list(_MTAG_INDEX.get(nm) or [])
        if not keys:
            return {"ok": True, "changed": 0}
        for k in keys:
            _mtag_index_del(k, nm)
        if not save_manual_tags():
            return req.send_json(500, {"error": "保存失败"})
        return {"ok": True, "changed": len(keys)}

    @hk.route("POST", "/api/coltags/<name>/batch")
    def api_coltag_batch(req, _q):
        """批量加入 / 移出收藏分组。

        body: {"work_ids":["1","2"], "action":"add"|"remove"}
        多选管理一次提交就走了, 不用前端循环打 N 次 toggle。
        """
        _m = _re.match(r"^/api/coltags/([^/]+)/batch$", req.path)
        if not _m:
            return req.send_json(400, {"error": "路径不合法"})
        name = urllib.parse.unquote(_m.group(1))
        if name not in COLTAG_MAP:
            return req.send_json(404, {"error": "标签不存在"})
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        ids = data.get("work_ids") or []
        if not isinstance(ids, list) or not ids:
            return req.send_json(400, {"error": "缺少 work_ids"})
        action = str(data.get("action") or "add").lower()
        if action not in ("add", "remove"):
            return req.send_json(400, {"error": "action 只能是 add / remove"})
        cur = COLTAG_MAP[name]
        if isinstance(cur, list):
            cur = set(cur)
            COLTAG_MAP[name] = cur
        changed = 0
        for w in ids:
            w = str(w).strip()
            if not w:
                continue
            if action == "add":
                if w not in cur:
                    cur.add(w)
                    changed += 1
            else:
                if w in cur:
                    cur.discard(w)
                    changed += 1
        if changed:
            try:
                _save_coltags()
            except Exception as e:
                return req.send_json(500, {"error": f"保存失败: {e}"})
        log_debug(f"收藏批量: {name} {action} {changed}/{len(ids)}")
        return {"ok": True, "changed": changed, "action": action,
                "count": len(COLTAG_MAP[name])}

    @hk.route("POST", "/api/asset/<kind>")
    def api_asset_upload(req, _q):
        """上传横幅/头像图片(Content-Type 定扩展名, 原样落盘)"""
        kind = _q["kind"]
        if kind not in ("banner", "avatar"):
            raise hk.ApiError("bad_path", "未知素材类型: %s" % kind, 400)
        kind = m.group(1)
        log_debug(f"POST /api/asset/{kind} 上传封面 | POST /api/asset/{kind} upload cover")
        ct = (req.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        ext = ASSET_EXT.get(ct)
        if not ext:
            return req.send_json(400, {"error": "不支持的图片类型: " + (ct or "空")})
        n = int(req.headers.get("Content-Length") or 0)
        body = req.rfile.read(n) if n > 0 else b""
        if len(body) < 100:
            return req.send_json(400, {"error": "图片数据为空或过小"})
        # 删掉旧的同名资源(不同扩展名)
        for f in os.listdir(ASSETS):
            if f.startswith(kind + "."):
                try: os.remove(os.path.join(ASSETS, f))
                except OSError: pass
        with open(os.path.join(ASSETS, kind + ext), "wb") as f:
            f.write(body)
        return req.send_json(200, {"ok": True, "kind": kind, "ext": ext})
        return hk.SENT

    @hk.route("POST", "/api/thumb-quality")
    def api_thumb_quality_post(req, _q):
        """预览清晰度档位写入: {quality: fast|normal|high|original, clear: bool}"""
        try:
            n = int(req.headers.get("Content-Length") or 0)
            body = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        q = body.get("quality")
        if not _thumb_quality_save(q):
            return req.send_json(400, {"ok": False, "error": f"未知档位: {q}"})
        log_info(f"预览清晰度切换为 {q} | Thumb quality set to {q}")
        # 切换档位后已缓存的旧清晰度文件与新档位不符 → 可选清空
        removed = 0
        # clear 必须严格是布尔真。之前用宽松真值, 传字符串 "yes"
        # 也会触发清空(实测误删 7620 个缓存文件) —— 这种破坏性操作的
        # 入参不能靠 Python 的真值语义兜底。
        if body.get("clear") is True:
            try:
                for f in os.listdir(THUMB):
                    if f.lower().endswith((".jpg", ".png")):
                        try:
                            os.remove(os.path.join(THUMB, f)); removed += 1
                        except Exception:
                            pass
                # 查看器缓存同样按档位存(viewer/{pid}_{quality}.{ext}), 一并清掉
                _vdir = os.path.join(APP_DATA, "viewer")
                if os.path.isdir(_vdir):
                    for f in os.listdir(_vdir):
                        if f.lower().endswith((".jpg", ".png")):
                            try:
                                os.remove(os.path.join(_vdir, f)); removed += 1
                            except Exception:
                                pass
                log_info(f"已清空 {removed} 张旧清晰度缓存 | Cleared {removed} cached thumbs")
            except Exception as e:
                log_error(f"清空缩略图缓存失败: {e}")
            _thumb_url_cache.clear()
        return req.send_json(200, {"ok": True, "quality": THUMB_QUALITY, "removed": removed})

        return hk.SENT

    @hk.route("POST", "/api/first-run/edge")
    def api_firstrun_edge(req, _q):
        """从 Edge CDP 抓取 Pixiv cookie。
        新机器上 Edge 默认不开调试端口 → 先自动用调试端口拉起
        独立 Edge 实例(不动用户日常 Edge), 用户在里面登录即可。"""
        import pixiv_export as _pe
        cookies = _pe.grab_cookies_from_edge()
        if not cookies:
            # CDP 不通: 自动启动独立 Edge 调试实例
            ok, msg = _pe.launch_edge_for_login()
            if not ok:
                return req.send_json(400, {"ok": False, "error": f"无法启动 Edge: {msg}"})
            # 已拉起登录页, 等用户登录(前端轮询 check)
            return req.send_json(200, {"ok": True, "launched": True, "msg": "已打开 Edge 登录页, 登录后点【我已登录】按钮"})
        # 校验登录态: 匿名 PHPSESSID(登录页自己种的)没有 uid → 不算登录成功
        uid_probe = _pe._detect_uid(cookies)
        if not uid_probe:
            return req.send_json(400, {"ok": False, "error": "检测到的是未登录状态(匿名 cookie)。请在打开的 Edge 里登录 Pixiv 后再点一次"})
        ok, uid, count = _pe.save_cookies(cookies)
        if ok:
            log_info(f"首次引导: 从 Edge 抓取 {count} 个 cookie, uid={uid}")
            return req.send_json(200, {"ok": True, "uid": uid, "count": count})
        else:
            return req.send_json(500, {"ok": False, "error": "保存 cookie 失败"})

        return hk.SENT

    @hk.route("POST", "/api/first-run/webview")
    def api_firstrun_webview(req, _q):
        """从 WebView2 CDP 抓取 Pixiv cookie"""
        import pixiv_export as _pe
        cookies = _pe.grab_cookies_from_webview()
        if not cookies:
            return req.send_json(400, {"ok": False, "error": "WebView2 未登录 Pixiv 或未启动"})
        ok, uid, count = _pe.save_cookies(cookies)
        if ok:
            log_info(f"首次引导: 从 WebView2 抓取 {count} 个 cookie, uid={uid}")
            return req.send_json(200, {"ok": True, "uid": uid, "count": count})
        else:
            return req.send_json(500, {"ok": False, "error": "保存 cookie 失败"})

        return hk.SENT

    @hk.route("POST", "/api/first-run/launch-login")
    def api_firstrun_launch_login(req, _q):
        """导航 WebView2 到登录页（通过 CDP 9223）"""
        # 桌面模式: 走 desktop_app 回调拉起带 CDP 9223 的登录窗口(纯服务器模式无回调, 走下方 CDP 导航)
        _login_cb = globals().get("_START_LOGIN_CB")
        if _login_cb:
            try:
                if _login_cb():
                    return req.send_json(200, {"ok": True, "mode": "window"})
            except Exception:
                pass
        try:
            import http.client
            import websocket
            import random

            # 连接 CDP
            conn = http.client.HTTPConnection("127.0.0.1", 9223, timeout=3)
            conn.request("GET", "/json")
            resp = conn.getresponse()
            targets = json.loads(resp.read())
            conn.close()

            page = next((t for t in targets if t.get("type") == "page"), None)
            if not page:
                return req.send_json(500, {"ok": False, "error": "WebView2 未启动"})

            ws_url = page.get("webSocketDebuggerUrl")
            if not ws_url:
                return req.send_json(500, {"ok": False, "error": "无法获取 WebView2 WebSocket URL"})

            ws = websocket.create_connection(ws_url, timeout=10,
                http_proxy_host=None, http_proxy_port=None, http_no_proxy=["*"])

            # 导航到登录页
            mid = random.randint(1, 999999)
            ws.send(json.dumps({"id": mid, "method": "Page.navigate", "params": {"url": "https://www.pixiv.net/login.php"}}))

            # 等待响应
            while True:
                r = json.loads(ws.recv())
                if r.get("id") == mid:
                    break

            ws.close()
            log_info("首次引导: 已导航 WebView2 到登录页")
            return req.send_json(200, {"ok": True})

        except Exception as e:
            log_error(f"首次引导: 导航 WebView2 失败: {e}")
            return req.send_json(500, {"ok": False, "error": str(e)})

        return hk.SENT

    @hk.route("POST", "/api/first-run/resume")
    def api_firstrun_resume(req, _q):
        """重新运行引导: 清除 skip 标记(下次启动/立即跳转都能回引导页)"""
        try:
            _skip_marker = os.path.join(APP_DATA, ".skip_first_run")
            if os.path.exists(_skip_marker):
                os.remove(_skip_marker)
            return req.send_json(200, {"ok": True})
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": str(e)})

        return hk.SENT

    @hk.route("POST", "/api/first-run/skip")
    def api_firstrun_skip(req, _q):
        """跳过首跑引导(写标记文件, 不再自动弹引导页)"""
        try:
            _skip_marker = os.path.join(APP_DATA, ".skip_first_run")
            with open(_skip_marker, "w") as f:
                f.write("1")
            return req.send_json(200, {"ok": True})
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": str(e)})

        return hk.SENT

    @hk.route("POST", "/api/debug/toggle")
    def api_debug_toggle(req, _q):
        """开关 DEBUG 模式(实时详细日志)。body: {"on": true/false} 或空=切换"""
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        on, path = toggle_debug(data.get("on"))
        log_info(f"DEBUG 模式: {'开启' if on else '关闭'} | Debug mode: {'on' if on else 'off'}")
        req.send_json(200, {"ok": True, "on": on, "log_file": path})

        return hk.SENT

    @hk.route("POST", "/api/plugin/thumbs")
    def api_plugin_thumbs(req, _q):
        """把浏览器抓来的封面图(base64)落进缩略图缓存。

        为什么要有这个端点: 有 Cloudflare 的站点(18comic)连图片都是 403,
        服务器和本机代理都拿不到, 只有用户浏览器(带 cf_clearance)能取。
        所以图由浏览器抓, 这里只做校验(必须是真图片) + 原子落盘。
        """
        if req.command != "POST":
            return req.send_json(405, {"ok": False, "error": "只接受 POST"})
        if _lite_deny(req, "插件缩略图"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "请求体不是合法 JSON"})
        pid = (data.get("pid") or "").strip()
        p = plugin_of(pid)
        if not p:
            return req.send_json(404, {"ok": False, "error": "插件不存在: %s" % pid})
        items = data.get("items")
        if not isinstance(items, list) or not items:
            return req.send_json(400, {"ok": False, "error": "items 必须是非空数组"})
        import base64 as _b64
        tdir = os.path.join(THUMB, "plugins")
        try:
            os.makedirs(tdir, exist_ok=True)
        except Exception:
            return req.send_json(500, {"ok": False, "error": "无法创建缩略图目录"})
        saved, skipped = 0, 0
        for it in items:
            if not isinstance(it, dict):
                skipped += 1
                continue
            iid = str(it.get("id") or "").strip()
            raw = it.get("b64") or ""
            if not iid or not raw:
                skipped += 1
                continue
            if raw.startswith("data:") and "," in raw:
                raw = raw.split(",", 1)[1]
            try:
                blob = _b64.b64decode(raw)
            except Exception:
                skipped += 1
                continue
            # 只收真图片: 别把 403 的 HTML 存成 .jpg 让卡片显示成碎图
            if blob[:8] == b"\x89PNG\r\n\x1a\n":
                ext = ".png"
            elif blob[:2] == b"\xff\xd8":
                ext = ".jpg"
            elif blob[:3] == b"GIF":
                ext = ".gif"
            else:
                skipped += 1
                continue
            if len(blob) < 300:
                skipped += 1
                continue
            dst = os.path.join(tdir, "%s_%s%s" % (pid, iid, ext))
            try:
                tmp = dst + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(blob)
                os.replace(tmp, dst)
                saved += 1
            except Exception:
                skipped += 1
        return req.send_json(200, {"ok": True, "saved": saved, "skipped": skipped})
        return hk.SENT

    @hk.route("POST", "/api/plugin/import")
    def api_plugin_import(req, _q):
        """把外部抓来的条目灌进一个 local 型插件的数据文件。

        为什么走这条路而不是让服务器去抓: 18comic.vip 有 Cloudflare,
        本机(以及本机代理节点)的出口 IP 直接被拒(403 Attention Required)。
        用户自己能打开的浏览器才有登录态和通行 IP —— 所以由浏览器脚本
        导出 JSON, 这里只负责校验 + 落盘 + 重载。
        """
        if req.command != "POST":
            return req.send_json(405, {"ok": False, "error": "只接受 POST"})
        if _lite_deny(req, "插件导入"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "请求体不是合法 JSON"})
        pid = (data.get("pid") or "").strip()
        p = plugin_of(pid)
        if not p:
            return req.send_json(404, {"ok": False, "error": "插件不存在: %s" % pid})
        _stype = (p.get("search_type") or "")
        if _stype not in ("local", "builtin"):
            return req.send_json(400, {"ok": False,
                                        "error": "该插件不是文件型(local/builtin), 不能导入"})
        items = data.get("items")
        if isinstance(items, str):
            try:
                items = json.loads(items)
            except Exception:
                return req.send_json(400, {"ok": False, "error": "items 不是合法 JSON"})
        if not isinstance(items, list):
            return req.send_json(400, {"ok": False, "error": "items 必须是数组"})
        # 校验 + 去重(同 id 后出现的覆盖前面的): 脏数据宁可不收,
        # 也不要把一条坏记录写进数据文件让整个源加载失败。
        clean = []
        seen = {}
        bad = 0
        for it in items:
            if not isinstance(it, dict):
                bad += 1
                continue
            iid = str(it.get("id") or "").strip()
            if not iid:
                bad += 1
                continue
            rec = {
                "id": iid,
                "title": str(it.get("title") or "").strip()[:300],
                "author": str(it.get("author") or it.get("user") or "").strip()[:120],
                "thumb": str(it.get("thumb") or "").strip(),
                "url": str(it.get("url") or "").strip(),
                "tags": it.get("tags") if isinstance(it.get("tags"), list) else [],
                "desc": str(it.get("desc") or "")[:500],
                "isR18": bool(it.get("isR18", True)),
                "mtime": int(it.get("mtime") or 0),
            }
            if iid in seen:
                clean[seen[iid]] = rec
            else:
                seen[iid] = len(clean)
                clean.append(rec)
        if not clean:
            return req.send_json(400, {"ok": False,
                                        "error": "没有一条可用条目(每条都要有 id)"})
        fn = ((p.get("config") or {}).get("data_file") or "").strip() or (pid + ".json")
        path = fn if os.path.isabs(fn) else os.path.join(OUT, fn)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        # v1.22.16: nhentai / iwara 的数据文件是「纯列表」原生格式(_load_nhentai_data /
        # _load_iwara_data 只认 list) —— 不能套 18comic 那种 {source,items} 包装。
        if pid in ("nhentai", "iwara"):
            native = []
            for it in clean:
                rec = {"id": it["id"], "title": it["title"], "thumb": it["thumb"],
                       "url": it["url"]}
                if pid == "nhentai":
                    rec["lang"] = str(it.get("lang") or "")
                else:
                    rec["user"] = it.get("author") or ""
                    rec["slug"] = str(it.get("slug") or "")
                    for k in ("views", "likes", "duration", "userUrl"):
                        if k in it:
                            rec[k] = it.get(k)
                native.append(rec)
            payload = native
        else:
            payload = {"source": pid, "updated": int(time.time()),
                       "favorite_url": p.get("favorite_url") or "",
                       "items": clean}
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)    # 原子替换: 写一半断电也不会留下坏文件
        if not p.get("enabled"):
            p["enabled"] = True
            save_plugin_config(PLUGIN_LIST, reason="import:%s" % pid)
        r = _load_plugin(p)
        return req.send_json(200, {
            "ok": "error" not in r,
            "imported": len(clean), "skipped": bad,
            "total": r.get("count", 0), "error": r.get("error", ""),
            "file": os.path.basename(path),
        })
        return hk.SENT

    @hk.route("POST", "/api/plugins/save")
    def api_plugins_save(req, _q):
        """插件配置写入：开关 / 目录增删 / 递归开关。改完立即重载该插件。"""
        if _lite_deny(req, "添加/移除数据源"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "bad json"})
        pid = (data.get("id") or "").strip()
        p = plugin_of(pid)
        if not p:
            return req.send_json(404, {"ok": False, "error": "插件不存在"})
        if "enabled" in data:
            p["enabled"] = bool(data.get("enabled"))
        if isinstance(data.get("roots"), list):
            roots = []
            for r in data.get("roots"):
                # 元素可以是 "路径", 也可以是 {path, recursive, max_depth}:
                # 后者用于"每个作品一个子目录"的库(Steam 壁纸), 只下钻一层。
                if isinstance(r, str) and r.strip():
                    opt = {}
                elif isinstance(r, dict) and str(r.get("path") or "").strip():
                    opt = {k: r[k] for k in ("recursive", "max_depth") if k in r}
                    r = r.get("path")
                else:
                    continue
                # 只接受真实存在的目录, 防手滑填错路径后静默 0 条
                rr = os.path.abspath(os.path.expanduser(str(r).strip()))
                if not os.path.isdir(rr):
                    continue
                if opt:
                    ent = {"path": rr}
                    if "recursive" in opt:
                        ent["recursive"] = bool(opt.get("recursive"))
                    if "max_depth" in opt:
                        try:
                            ent["max_depth"] = int(opt.get("max_depth"))
                        except (TypeError, ValueError):
                            pass
                    roots.append(ent)
                else:
                    roots.append(rr)
            p.setdefault("config", {})["roots"] = roots
        if "recursive" in data:
            p.setdefault("config", {})["recursive"] = bool(data.get("recursive"))
        save_plugin_config(PLUGIN_LIST, reason="API:%s" % (data.get("id") or "?"))
        # 只用该插件重载, 不打扰其他源
        if p.get("enabled"):
            r = _load_plugin(p)
        else:
            PLUGIN_DATA.pop(pid, None)
            PLUGIN_ERR.pop(pid, None)
            r = {"count": 0}
        return req.send_json(200, {"ok": "error" not in r, "count": r.get("count", 0),
                                    "error": r.get("error", ""),
                                    "plugin": p})
        return hk.SENT

    @hk.route("POST", "/api/local/open")
    def api_local_open(req, _q):
        """打开本地文件(双击效果)。前端只传 id, 路径由后端索引反查 —— 
        前端能传路径就等于开放任意文件执行, 这是硬红线。

        dry_run=true 时只做路径解析校验、绝不真的打开(给回归脚本用)。
        故意不返回路径本身: 前端拿不到路径这条红线不能被排障口子破坏。
        """
        if _lite_deny(req, "本地媒体库"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "bad json"})
        r = _resolve_local(plugin_of(data.get("pid") or ""), data.get("id") or "")
        if isinstance(r, str) and r.startswith("ERR:"):
            return req.send_json(400, {"ok": False, "error": r[4:]})
        if data.get("dry_run"):
            return req.send_json(200, {"ok": True, "dry_run": True})

        # 非本机客户端(手机/平板走局域网)根本没有"这台机器的资源管理器"可用:
        # os.startfile 会在服务端电脑上弹播放器, 手机上什么都不会发生 ——
        # 用户看到的就是"点了没反应"。这里直接说清原因, 并告诉他该走哪条路。
        _cli = req.client_address[0]
        _remote = _cli not in ("127.0.0.1", "::1")
        if _remote:
            ext = os.path.splitext(r)[1].lower()
            if ext in _MEDIA_MIME and _MEDIA_MIME[ext].startswith(("video/", "image/", "audio/")):
                return req.send_json(200, {"ok": True, "opened": False, "mode": "stream",
                                           "reason": "remote-client",
                                           "hint": "手机端请直接在查看器里播放/查看"})
            # 压缩包 / PDF / exe / swf 这类没有浏览器内建查看器,
            # 硬塞给浏览器只会变成一次下载(还可能被当成危险文件拦掉)。
            return req.send_json(200, {"ok": True, "opened": False, "mode": "unsupported",
                                       "reason": "remote-client",
                                       "hint": "这类文件手机端无法打开，只能在电脑上用资源管理器定位"})

        try:
            os.startfile(r)   # Windows: 等同于双击
            return req.send_json(200, {"ok": True})
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": repr(e)[:150]})
        return hk.SENT

    @hk.route("POST", "/api/clipboard")
    def api_clipboard(req, _q):
        """把文本写进系统剪贴板。

        为什么不在前端用 navigator.clipboard: 这个应用是 WebView2 里的页面,
        Chromium 的剪贴板写入需要 document 处于 focus 且拿到用户激活 ——
        实测按钮点了 writeText/execCommand 双双返回 False, 表现就是"复制了但
        粘贴出来是上次的内容"。服务端和界面在同一台机器上, 直接写系统剪贴板
        最可靠, 也顺带解决了"必须 https"这些前提。
        """
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "JSON 解析失败"})
        text = data.get("text")
        if not isinstance(text, str) or not text:
            return req.send_json(400, {"ok": False, "error": "缺少 text"})
        if len(text) > 2 * 1024 * 1024:
            return req.send_json(400, {"ok": False, "error": "内容太长"})
        # 远端客户端: 改了也是改"服务端那台电脑"的剪贴板, 对它没用, 要说明白
        if req.client_address[0] not in ("127.0.0.1", "::1"):
            return req.send_json(200, {"ok": False, "reason": "remote-client",
                                       "hint": "只能在电脑上复制到剪贴板"})
        ok = _set_windows_clipboard(text)
        return {"ok": bool(ok), "chars": len(text)}

    @hk.route("POST", "/api/export/selection")
    def api_export_selection(req, _q):
        """把多选的作品清单写成 txt, 落在固定目录里并顺手定位。

        为什么不在前端做 Blob 下载: WebView2 的下载会走系统保存对话框,
        用户点了没反应还以为坏了。服务端写盘 + explorer /select 一步到位。

        body: {"items":[{"id","source","title","author","url"}], "fmt":"md"|"txt"}
        只接受必要字段, 写进 <APP_DATA>/export/, 文件名带时间戳, 不做覆盖。
        """
        try:
            _n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(_n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "JSON 解析失败"})
        items = data.get("items") or []
        if not isinstance(items, list) or not items:
            return req.send_json(400, {"ok": False, "error": "没有作品"})
        if len(items) > 5000:
            return req.send_json(400, {"ok": False, "error": "一次最多 5000 条"})
        fmt = str(data.get("fmt") or "md").lower()
        if fmt not in ("md", "txt"):
            fmt = "md"
        title = str(data.get("title") or "选中作品")[:40]
        # 文件名只留安全字符: 这些字符串来自网页, 绝不能让它们拼出 ../ 之类
        safe_t = "".join(ch for ch in title if ch not in '\\/:*?"<>|\r\n').strip() or "选中作品"
        ts = time.strftime("%Y%m%d-%H%M%S")
        out_dir = os.path.join(APP_DATA, "export")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": repr(e)[:120]})
        path = os.path.join(out_dir, "%s-%s.%s" % (safe_t, ts, fmt))
        lines = []
        if fmt == "md":
            lines.append("# %s\n" % title)
            lines.append("- 导出时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
            lines.append("- 数量：%d\n" % len(items))
            for i, it in enumerate(items, 1):
                _id = str(it.get("id") or "")
                _t = str(it.get("title") or "").replace("\n", " ").strip()
                _a = str(it.get("author") or "").replace("\n", " ").strip()
                _u = str(it.get("url") or "").strip()
                head = "%d. %s" % (i, _t or ("作品 " + _id))
                if _a:
                    head += " — %s" % _a
                lines.append(head)
                if _u:
                    lines.append("   <%s>" % _u)
        else:
            lines.append("数量：%d\t%s" % (len(items), time.strftime("%Y-%m-%d %H:%M:%S")))
            for i, it in enumerate(items, 1):
                _id = str(it.get("id") or "")
                _t = str(it.get("title") or "").replace("\n", " ").strip()
                _a = str(it.get("author") or "").replace("\n", " ").strip()
                _u = str(it.get("url") or "").strip()
                lines.append("%d\t%s\t%s\t%s" % (i, _t or _id, _a, _u))
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": repr(e)[:120]})
        revealed = False
        if req.client_address[0] in ("127.0.0.1", "::1"):
            try:
                subprocess.Popen(["explorer", "/select,", path])
                revealed = True
            except Exception:
                pass
        return {"ok": True, "path": path, "count": len(items), "revealed": revealed}

    @hk.route("GET", "/api/local/tree")
    def api_local_tree(req, _q):
        """按目录浏览本地媒体库。

        参数: dir=<目录id>（空 = 顶层，显示配置的根目录）
        返回: {ok, dir:{id,name,files,count,bytes}, children:[{id,name,files,count,bytes,cover}],
               crumbs:[{id,name}], total}

        不含任何绝对路径 —— 目录 id 是 sha1(路径)[:16]，和文件 id 同一套规则。
        """
        if _lite_deny(req, "本地媒体库目录"):
            return hk.SENT
        _u = urllib.parse.urlparse(req.path)
        _id = (urllib.parse.parse_qs(_u.query).get("dir", [""])[0] or "").strip()
        try:
            nodes, key = _lm_tree_lookup(_id)
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": repr(e)[:150]})
        if key is None:
            # 目录 id 失效(重扫后目录没了 / 手改 URL): 退回顶层, 不要 404 白屏
            return req.send_json(200, {"ok": True, "dir": {"id": "", "name": "全部"},
                                       "children": [], "crumbs": [], "total": 0,
                                       "stale": True,
                                       "hint": "这个目录已经不在库里了，已回到顶层"})
        node = nodes[key]
        kids = [n for k, n in nodes.items() if k and n["parent"] == key]
        kids.sort(key=lambda n: (-n["count"], n["name"].lower()))
        crumbs = []
        cur = nodes.get(node["parent"] or "")
        guard = 0
        while cur is not None and guard < 32:
            crumbs.append({"id": cur["id"], "name": cur["name"] or "全部"})
            if not cur["parent"]:
                break
            cur = nodes.get(cur["parent"])
            guard += 1
        crumbs.reverse()
        total = nodes[""]["count"]
        # 库里多少条在前端要能对上: 直属 + 子目录递归都给了, 数字不会互相打架
        return {"ok": True, "total": total,
                "dir": {"id": node["id"], "name": node["name"] or "全部",
                        "files": node["files"], "count": node["count"], "bytes": node["bytes"]},
                "children": [{"id": n["id"], "name": n["name"], "files": n["files"],
                              "count": n["count"], "bytes": n["bytes"], "cover": n["cover"]}
                             for n in kids],
                "crumbs": crumbs}

    @hk.route("POST", "/api/local/reveal")
    def api_local_reveal(req, _q):
        """在资源管理器里定位并选中该文件。"""
        if _lite_deny(req, "本地媒体库"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "bad json"})
        r = _resolve_local(plugin_of(data.get("pid") or ""), data.get("id") or "")
        if isinstance(r, str) and r.startswith("ERR:"):
            return req.send_json(400, {"ok": False, "error": r[4:]})
        # 手机/平板点"定位"没有意义 —— 那是在服务端电脑上弹资源管理器。
        # 不回 ok:true 让前端以为成功然后什么都不发生, 要说清楚。
        if req.client_address[0] not in ("127.0.0.1", "::1"):
            return req.send_json(200, {"ok": True, "revealed": False, "reason": "remote-client",
                                       "hint": "只能在电脑上定位文件"})
        try:
            subprocess.Popen(["explorer", "/select,", r])
            return req.send_json(200, {"ok": True})
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": repr(e)[:150]})
        return hk.SENT

    @hk.route("POST", "/api/local/trash")
    def api_local_trash(req, _q):
        """清理 0 字节文件 —— 必须带 /api/local/trash-preview 下发的一次性 token,
        并且只处理 size==0 的文件; 一律移入回收站, 绝不永久删除。"""
        if _lite_deny(req, "本地媒体库清理"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "bad json"})
        pid = (data.get("pid") or "localmedia").strip()
        tok = (data.get("token") or "").strip()
        got = _TRASH_TOKENS.pop(tok, None)
        if not got:
            return req.send_json(403, {"ok": False, "error": "确认令牌无效或已过期，请重新预览"})
        tpid, exp = got
        if tpid != pid or time.time() > exp:
            return req.send_json(403, {"ok": False, "error": "确认令牌已过期"})
        all_zero = bool(data.get("all_zero"))
        ids = data.get("ids") or []
        if not all_zero and (not isinstance(ids, list) or not ids):
            return req.send_json(400, {"ok": False, "error": "未指定要清理的文件"})
        want = set() if all_zero else set(str(x) for x in ids)
        targets = []
        for it in (PLUGIN_DATA.get(pid) or []):
            if (all_zero or str(it.get("id")) in want) and it.get("zero") and it.get("_path"):
                # 再核一次真实大小 —— 不信任前端, 也防扫描后文件被改动
                try:
                    if os.path.isfile(it["_path"]) and os.path.getsize(it["_path"]) == 0:
                        targets.append(it["_path"])
                except Exception:
                    pass
        if not targets:
            return req.send_json(400, {"ok": False, "error": "没有符合条件的 0 字节文件"})
        try:
            import local_media as _lm
        except Exception as e:
            return req.send_json(500, {"ok": False, "error": "local_media 不可用: %r" % (e,)})
        ok_list, fail_list = _lm.to_recycle(targets)
        # 清理成功后重扫, 让界面数字立刻准确
        p = plugin_of(pid)
        if p and p.get("enabled"):
            _load_plugin(p)
        return req.send_json(200, {"ok": True, "moved": len(ok_list), "failed": len(fail_list),
                                    "fail_detail": [f.get("err", "") for f in fail_list[:5]],
                                    "stats": PLUGIN_STATS.get(pid, {})})
        return hk.SENT

    @hk.route("POST", "/api/open-work")
    def api_open_work(req, _q):
        """前端跳转 pixiv: 通知 desktop_app 开新 WebView 窗口(关掉即回主应用)。
        纯浏览器模式(8897 直开)没有 desktop_app, 前端会兜底 window.open。"""
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"ok": False, "error": "bad json"})
        url = data.get("url", "")
        mode = data.get("mode", "browser")   # browser=系统默认浏览器(默认) / inner=应用内窗口(备选)
        # 非本机客户端(手机/平板/局域网其它设备)一律不代开: 这个接口只服务于
        # 桌面 WebView2。手机点链接却让电脑浏览器弹窗, 是 v1.8.0 的真机 bug。
        # 这里返回 opened=False, 前端(哪怕是旧缓存页)会退回自己跳转。
        if req.client_address[0] not in ("127.0.0.1", "::1"):
            return req.send_json(200, {"ok": True, "opened": False, "mode": mode,
                                       "reason": "remote-client"})
        # 只允许白名单域名(防开放跳转)
        # nhentai 是 v1.4.0 新增的来源, 加进来时必须**精确到域名**,
        # 不能放宽成"包含 nhentai 字样"(那样 https://evil.com/?nhentai 也能过)
        _ALLOWED_PREFIX = (
            "https://www.pixiv.net/",
            "https://nhentai.net/",
            "https://www.iwara.tv/",
        )
        if not url.startswith(_ALLOWED_PREFIX):
            return req.send_json(400, {"ok": False, "error": "domain"})
        opened = False
        try:
            # 回调模式(exe 里 desktop_app 是 __main__, 不能直接 import):
            # browser → webbrowser.open + 托盘气泡(点图标回主应用)
            # inner   → 应用内 WebView 窗口(关掉即回)
            if mode == "inner":
                _cb = globals().get("_OPEN_EXTERNAL_WINDOW_CB")
                if _cb:
                    opened = bool(_cb(url))
            else:
                _cb = globals().get("_OPEN_BROWSER_CB")
                if _cb:
                    opened = bool(_cb(url))
        except Exception:
            pass
        return req.send_json(200, {"ok": True, "opened": opened, "mode": mode})

        return hk.SENT

    @hk.route("POST", "/api/thumb-prefetch")
    def api_thumb_prefetch(req, _q):
        """启动/停止缩略图全量预载(最新→最旧)"""
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        if data.get("stop"):
            stop_thumb_prefetch()
            return req.send_json(200, {"ok": True, "stopping": True})
        started = start_thumb_prefetch()
        return req.send_json(200, {"ok": True, "started": started,
                                    "running": _PREFETCH["running"]})

        return hk.SENT

    @hk.route("POST", "/api/import")
    def api_import_start(req, _q):
        """启动 Pixiv 收藏导入"""
        # 从 Pixiv 抓取最新收藏(CDP)。启动导入线程, 返回是否已启动
        log_info("POST /api/import 触发导入 | POST /api/import triggered")
        started = start_import()
        req.send_json(200, {"ok": True, "started": started})
        return
        return hk.SENT

    @hk.route("POST", "/api/asset-pos")
    def api_asset_pos_post(req, _q):
        """保存横幅/头像位置"""
        # 保存横幅/头像的显示位置 {banner:{x,y,s}, avatar:{x,y,s}}
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        old = {}
        if os.path.exists(POS_FILE):
            try: old = json.load(open(POS_FILE, encoding="utf-8"))
            except Exception: pass
        for k in ("banner", "avatar"):
            if k in data and isinstance(data[k], dict):
                old[k] = {kk: float(data[k].get(kk, 0)) for kk in ("x", "y", "s")}
        with open(POS_FILE, "w", encoding="utf-8") as f:
            json.dump(old, f, ensure_ascii=False)
        return req.send_json(200, {"ok": True})

        return hk.SENT

    @hk.route("POST", "/api/coltags")
    def api_coltags_post(req, _q):
        """收藏标签增删改"""
        # 创建新收藏标签
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        name = (data.get("name") or "").strip()
        if not name:
            return req.send_json(400, {"error": "标签名不能为空"})
        if name in COLTAG_MAP:
            return req.send_json(400, {"error": "标签已存在"})
        COLTAG_MAP[name] = set()
        COLTAG_ORDER[name] = []
        # 持久化
        try:
            _save_coltags()
        except Exception as e:
            return req.send_json(500, {"error": f"保存失败: {e}"})
        return req.send_json(200, {"ok": True, "tag": name, "count": 0})

        return hk.SENT

    @hk.route("POST", "/api/settings")
    def api_settings_post(req, _q):
        """保存配置"""
        # 更新配置
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        cfg = load_config()
        if "proxy" in data:
            cfg["proxy"] = data["proxy"]
        if save_config(cfg):
            return req.send_json(200, {"ok": True})
        return req.send_json(500, {"error": "保存配置失败"})
        return hk.SENT

    @hk.route("POST", "/api/settings/draft")
    def api_settings_draft_post(req, _q):
        """保存草稿设置"""
        # 保存草稿设置 (不立即应用)
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        _save_draft_settings(data)
        return req.send_json(200, {"ok": True})
        return hk.SENT

    @hk.route("POST", "/api/settings/draft/apply")
    def api_settings_draft_apply(req, _q):
        """应用草稿设置"""
        # 应用草稿设置
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return req.send_json(400, {"error": "JSON 解析失败"})
        cfg = load_config()
        allowed = {"proxy"}
        for k in allowed:
            if k in data:
                cfg[k] = data[k]
        if save_config(cfg):
            _clear_draft_settings()
            return req.send_json(200, {"ok": True})
        return req.send_json(500, {"error": "应用失败"})
        return hk.SENT

    @hk.route("POST", "/api/settings/draft/cancel")
    def api_settings_draft_cancel(req, _q):
        """取消草稿设置"""
        # 取消草稿 (不保存)
        _clear_draft_settings()
        return req.send_json(200, {"ok": True})

        return hk.SENT

    @hk.route("POST", "/api/settings/clear-cookies")
    def api_settings_clear_cookies(req, _q):
        """清除 Pixiv cookie"""
        # 清除 cookie
        import pixiv_export as _pe
        if os.path.exists(_pe.COOKIE_FILE):
            try:
                os.remove(_pe.COOKIE_FILE)
                return req.send_json(200, {"ok": True})
            except Exception as e:
                return req.send_json(500, {"error": str(e)})
        return req.send_json(200, {"ok": True})

        return hk.SENT

    @hk.route("POST", "/api/settings/clear-data")
    def api_settings_clear_data(req, _q):
        """清空收藏数据"""
        # 清除所有收藏数据(只删 bookmarks.json + coltags.json; 删前先备份到 backup/)
        try:
            import shutil as _sh
            os.makedirs(BACKUP_DIR, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            saved = []
            for _f in (DATA, COLTAGS):
                if os.path.exists(_f):
                    _dst = os.path.join(BACKUP_DIR, os.path.basename(_f) + "." + ts + ".pre-clear")
                    _sh.copy2(_f, _dst)
                    saved.append(_dst)
            if os.path.exists(DATA):
                os.remove(DATA)
            if os.path.exists(COLTAGS):
                os.remove(COLTAGS)
            with PIXIV_LOCK:
                BOOKMARKS = []
                BOOKMARKS_LOAD_TIME = 0.0
                COLTAG_MAP = {}
            return req.send_json(200, {"ok": True, "backup": saved,
                                       "kept": ["manual_tags.json", "插件数据", "缩略图缓存", "safe_hidden.json", "plugins.json", "cookies.json"]})
        except Exception as e:
            return req.send_json(500, {"error": str(e)})

        return hk.SENT

    @hk.route("GET", "/api/search")
    def api_search(req, _q):
        """搜索(单源/全局合并)"""
        _u = urllib.parse.urlparse(req.path)
        mode = urllib.parse.parse_qs(_u.query).get("mode", ["pixiv"])[0].strip()
        q = urllib.parse.parse_qs(_u.query).get("q", [""])[0].strip()
        tagf = urllib.parse.parse_qs(_u.query).get("tag", [""])[0].strip().lower()
        colt = urllib.parse.parse_qs(_u.query).get("coltag", [""])[0].strip()
        # 手工标签筛选: ?mtag=巨乳,黑丝 (多个 = AND) 或搜索词里写 #巨乳
        # 注意 #词 只在"这个标签真的存在"时才当标签用 —— 否则本地媒体库标题里
        # 那些 #萌白酱 / #PastaPaprika 之类的话题标签就搜不出来了(会被当成空标签过滤)。
        mtags_f = []
        def _mtag_push(name):
            _nm = _mtag_norm(name)
            if _nm and _nm not in mtags_f:
                mtags_f.append(_nm)
        for _x in urllib.parse.parse_qs(_u.query).get("mtag", []):
            for _t in str(_x).split(","):
                if _t.strip():
                    _mtag_push(_t)
        if "#" in q or "tag:" in q.lower():
            _keep = []
            for _tok in q.split():
                if _tok.startswith("#") and len(_tok) > 1 and _mtag_norm(_tok) in _MTAG_INDEX:
                    _mtag_push(_tok)
                elif _tok.lower().startswith("tag:") and len(_tok) > 4 and _mtag_norm(_tok[4:]) in _MTAG_INDEX:
                    _mtag_push(_tok[4:])
                else:
                    _keep.append(_tok)
            q = " ".join(_keep)
        # 来源选择: 前端来源标签页传 source=nhentai; 缺省 pixiv(旧前端/旧链接照旧工作)
        src_param = urllib.parse.parse_qs(_u.query).get("source", ["pixiv"])[0].strip().lower()
        if src_param not in active_sources():
            # v1.22.16: 插件可以被移除。对「曾经存在但现在未添加」的源(或全局),
            # 绝不能静默回退成 pixiv —— 否则前端旧标签/旧链接点进来, 抬头写着 nhentai
            # 看到的却是 pixiv 的作品(串味)。明确 400, 前端 loadSources 会自己把
            # currentSource 收回到 pixiv。
            if src_param == GLOBAL_SOURCE or plugin_of(src_param) is not None:
                return req.send_json(400, {"ok": False, "source": src_param,
                                            "error": "该数据源未添加或已被移除"})
            src_param = "pixiv"   # 未知/垃圾参数: 保持老行为, 旧链接照旧可用
        # 统计面板专用筛选参数(精确匹配, 不走模糊搜索):
        #   author=作者名 / year=年份 / tag2=标签(与 tag 等价但不受 latin-1 转码影响)
        f_author = urllib.parse.parse_qs(_u.query).get("author", [""])[0].strip()
        f_year = urllib.parse.parse_qs(_u.query).get("year", [""])[0].strip()
        f_tag2 = urllib.parse.parse_qs(_u.query).get("tag2", [""])[0].strip()
        if f_tag2:
            tagf = f_tag2.lower()
        # 确保中文标签正确解码
        try:
            tagf = tagf.encode('latin-1').decode('utf-8') if tagf else ""
        except:
            pass
        # ---- 高级搜索语法解析: 空格=AND, | =OR, -词=排除, 支持括号 ----
        # 例: "和服 浴衣 -R18" / "(和服|浴衣) 蓝色" / "-触手"
        def _parse_bool_query(query):
            """返回 (must_terms, or_groups, not_terms)
            must_terms: 必须全部命中的词(AND)
            or_groups: 每组是 OR 列表, 组内任一命中即可(组间 AND)
            not_terms: 任一命中即排除(NOT)"""
            must, ors, nots = [], [], []
            # 按括号分组提取: (a|b) 作为一个 or_group
            import re as _re2
            parens = _re2.findall(r'\(([^()]+)\)', query)
            rest = _re2.sub(r'\([^()]+\)', ' ', query)
            for p in parens:
                grp = [w for w in _re2.split(r'[|,，/]', p) if w.strip()]
                grp = [w.strip() for w in grp if w.strip()]
                if grp:
                    ors.append(grp)
            for tok in rest.split():
                if tok.startswith('-') and len(tok) > 1:
                    nots.append(tok[1:].lower())
                elif '|' in tok or '，' in tok:
                    grp = [w.strip() for w in _re2.split(r'[|,，]', tok) if w.strip()]
                    if len(grp) > 1:
                        ors.append(grp)
                    elif grp:
                        must.append(grp[0].lower())
                else:
                    must.append(tok.lower())
            return must, ors, nots
        adv_must, adv_ors, adv_nots = _parse_bool_query(q)
        has_adv_syntax = bool(adv_ors or adv_nots) or (len(adv_must) > 1 and ' ' in q)
        q_lower = q.lower()
        # 搜索词脱敏: 只记长度不记内容(防隐私泄露到日志)
        log_debug(f"搜索: 关键词长度={len(q)}, 标签={tagf or '-'}, 收藏标签={colt or '-'} | Search: q_len={len(q)}, tag={tagf or '-'}, coltag={colt or '-'}")
        reload_pixiv_if_changed()  # pixiv 数据热重载(增量更新后免重启)
        reload_nhentai_if_changed()  # nhentai 同理
        reload_iwara_if_changed()    # iwara 同理
        if src_param == GLOBAL_SOURCE:
            _pool = merge_pool_for_global()
        else:
            _pool = source_items(src_param)  # 本次查询的作品池(按来源标签页)
        q_rom = romanize(q).lower()
        q_norm = _norm_cjk(q).lower()
        q_py = _pinyin(q).lower()
        aliases = [a for k, v in NH_ALIAS.items() if k in q for a in v]
        words = [w for w in q.split() if w]
        # 高级语法: 评分/高亮阶段用净化词(去掉 -/|/() 等语法符号), 布尔粗筛已在上面完成
        if has_adv_syntax:
            import re as _re3
            if adv_must:
                # 有 AND 词: 用 must 词评分(OR 组已在布尔层放行)
                clean_q = ' '.join(adv_must)
                q = clean_q
                q_lower = q.lower()
                words = [w for w in q.split() if w]
            elif adv_ors:
                # 纯 OR 查询: 用第一组的第一个词评分(保证 _match_score 能命中),
                # 其余 OR 组的命中由布尔层保证 —— 评分只影响排序不影响筛选
                q = adv_ors[0][0]
                q_lower = q.lower()
                words = [q]
            else:
                # 纯排除词(如 "-触手"): 浏览模式, 布尔粗筛已过滤
                q_lower = ""
                words = []
        seg_words = _seg_query(q_lower)
        homophones = _get_homophones(q_lower)
        # 单一分析器: 词级归一化只算一次(词数), 不在"词×条目"的双重循环里算
        ana_must = _analyze_terms(adv_must)
        ana_nots = _analyze_terms(adv_nots)
        ana_ors = [_analyze_terms(g) for g in adv_ors]
        # 评分用的词级分析: 有高级语法时评的是 must 词(与预筛同源), 否则是原始词
        term_anas = ana_must if ana_must else _analyze_terms(words)
        # 选中的收藏标签允许的作品id集
        coltag_ids = COLTAG_MAP.get(colt) if colt else None
        # 空关键词:进入浏览模式(仅按标签过滤,输词才做匹配)。仅当有力选标签或确实无词全览时
        scored = []
        merged = []
        for it in _pool:
            # 限定收藏标签(coltag):作品必须属于该收藏标签
            if coltag_ids is not None and str(it.get("id")) not in coltag_ids:
                continue
            # 统计面板专用精确筛选: 作者/年份(不走模糊评分, 直接匹配)
            if f_author and (it.get("userName") or "") != f_author:
                continue
            if f_year and not ((it.get("createDate") or "").startswith(f_year)):
                continue
            # 限定作品标签过滤:作品的所有标签中要有一个等于 tagf
            tagset = { (t.get("tag") if isinstance(t, dict) else str(t)).lower() for t in (it.get("tags") or []) }
            tagset -= {""}
            if tagf and tagf not in tagset:
                continue
            # ---- 高级语法布尔过滤(在评分前粗筛) ----
            # 这里曾经是"另一个匹配器": 只拿**原文**去比 _search/_search_rom/_search_py,
            # 完全没有归一化域。于是「間桐桜 制服」这种"异体词 + 普通词"在预筛就全灭,
            # 而单词搜「間桐桜」却能中 —— 同一查询两套规则。
            # 现在统一走 _analyze_terms 分析出来的 (原文, 归一形), 与评分层同源。
            if has_adv_syntax:
                if any(_pre_hit(it, a) for a in ana_nots):
                    continue
                if ana_must and not all(_pre_hit(it, a) for a in ana_must):
                    continue
                if adv_ors and not all(any(_pre_hit(it, a) for a in grp) for grp in ana_ors):
                    continue
            if not words:
                # 空搜索: 不排序, 保持收藏原始顺序(不进入 scored)
                merged.append(_pub(it, []))
                continue
            res = _match_score(it, q_lower, q_norm, q_rom, q_py, words, aliases, None,
                               seg_words, homophones, term_anas)
            if res:
                score, hitsrc, hl = res
                scored.append((score, hitsrc, it, hl))
            elif has_adv_syntax:
                # 高级语法: 布尔层已判定命中(如 OR 组里非首词命中的作品),
                # 评分函数对不上不代表不匹配 —— 保留, 给低分
                scored.append((1, "bool-pass", it, []))
        # 按相关度排序(同分保持收藏顺序稳定)
        scored.sort(key=lambda x: (-x[0], x[2].get("id", "")))
        merged += [_pub(it, hl) for _, _, it, hl in scored]
        # 过滤失效作品（始终过滤）
        merged = [m for m in merged if not m.get("isMasked")]
        # 安全模式过滤 R-18（在分页前）
        safe_param = urllib.parse.parse_qs(_u.query).get("safe", ["0"])[0]
        safe_mode = safe_param in ("1", "true", "on")
        if safe_mode:
            # R18 和"手动隐藏"都在安全模式下不可见。
            # 手动隐藏写在 R18 之后判: 数据里可能是安全作品, 只是用户自己不想看到。
            merged = [m for m in merged if not m.get("isR18") and not m.get("manHidden")
                    and not m.get("srcSafeHidden")]
        log_debug(f"安全模式: {safe_mode}, 过滤后: {len(merged)}")
        # 手工标签过滤: 多个标签取交集(AND)。放在分页前, 否则页码会对不上。
        if mtags_f:
            _ok_keys = None
            for _nm in mtags_f:
                _ks = _MTAG_INDEX.get(_nm) or set()
                _ok_keys = _ks if _ok_keys is None else (_ok_keys & _ks)
            _ok_keys = _ok_keys or set()
            merged = [m for m in merged
                      if _hid_key(m.get("source") or src_param, m.get("id", "")) in _ok_keys]
            log_debug("手工标签: %s -> %d 条" % (",".join(mtags_f), len(merged)))
        # ---- 插件源(本地媒体库)专用筛选: 类型 / 只看0字节 / 大小下限 ----
        # 放在分页之前, 否则页码会和筛选结果对不上。
        # 全局不是插件源 —— 否则本地库那套 kind/zero/minsize 筛选会套到全局视图上,
        # 把 pixiv/nhentai/iwara 的作品全按"没有 kind 字段"过滤掉。
        _is_plugin_src = src_param not in ("pixiv", "nhentai", "iwara", GLOBAL_SOURCE)
        if _is_plugin_src:
            _q2 = urllib.parse.parse_qs(_u.query)
            _k = _q2.get("kind", [""])[0].strip().lower()
            _z = _q2.get("zero", ["0"])[0] in ("1", "true", "on")
            try:
                _ms = int(_q2.get("minsize", ["0"])[0] or 0)
            except Exception:
                _ms = 0
            if _k in ("video", "image", "other"):
                merged = [m for m in merged if (m.get("kind") or "") == _k]
            if _z:
                merged = [m for m in merged if m.get("zero")]
            # nowall=1: 不看壁纸(排除 Steam 创意工坊 origin=wallpaper), 只看自己的收藏/下载
            if _q2.get("nowall", ["0"])[0] in ("1", "true", "on"):
                merged = [m for m in merged if (m.get("origin") or "") != "wallpaper"]
            # nobad=1: 隐藏"抽不出首帧 / 打不开"的坏文件 (清单见 reload_local_bad)
            if _q2.get("nobad", ["0"])[0] in ("1", "true", "on"):
                reload_local_bad()
                if _LM_BAD_IDS:
                    merged = [m for m in merged if str(m.get("id")) not in _LM_BAD_IDS]
            # origin=wallpaper: 只看壁纸工坊来的条目(与 kind/zero 叠加, 是 AND)
            _og = _q2.get("origin", [""])[0].strip().lower()
            if _og:
                merged = [m for m in merged if (m.get("origin") or "") == _og]
            if _ms > 0:
                merged = [m for m in merged if int(m.get("size") or 0) >= _ms]
            # dir=<目录id>: 只看这一层(直属文件)。和上面几个筛选是 AND 关系。
            # 为什么按"直属"而不是"含子目录": 目录树已经能给每一层单独点了,
            # 包含子目录会让父目录和子目录的条数重复计, 用户对不上账。
            _d = _q2.get("dir", [""])[0].strip()
            if _d:
                try:
                    _dmap = _lm_dirs_under()
                    _dp = _dmap.get(_d)
                    if _dp:
                        # 注意: merged 里的条目已经被 _pub() 洗过, 拿不到 _path。
                        # 所以先回索引里把"属于这一层"的 id 捞出来, 再按 id 过滤。
                        _dk = os.path.normcase(_dp)
                        _ids = set()
                        for _it in (PLUGIN_DATA.get("localmedia") or []):
                            _pth = _it.get("_path") or ""
                            if not _pth:
                                continue
                            if os.path.normcase(os.path.dirname(os.path.abspath(_pth))) == _dk:
                                _ids.add(str(_it.get("id")))
                        merged = [m for m in merged if str(m.get("id")) in _ids]
                    else:
                        merged = []      # 目录 id 失效: 回空, 不要假装成功
                except Exception as _e:
                    _dbg("DIR", "dir 筛选失败: %r" % (_e,))
                    merged = []
            # 插件源按真实字段排序(没有 bookmarkId, 通用排序对它无效)
            _sp = _q2.get("sort", ["new"])[0].strip()
            if _sp == "name":
                merged.sort(key=lambda m: (m.get("title") or "").lower())
            elif _sp == "size":
                merged.sort(key=lambda m: int(m.get("size") or 0), reverse=True)
            elif _sp == "old":
                # 最早收藏优先: 有收藏时间的按时间正序在前, 没记录的(壁纸等)按 mtime 正序垫后
                merged.sort(key=lambda m: (0 - _lm_sort_ts(m)[0], _lm_sort_ts(m)[1]))
            elif _sp == "file":
                # 按文件时间(下载/更新时间), 与收藏无关 —— 看壁纸更新用这个
                merged.sort(key=lambda m: _lm_sort_mtime(m), reverse=True)
            elif _sp == "random":
                import random as _rnd2
                _rnd2.shuffle(merged)
            else:  # new: 最新收藏优先(有收藏时间的在前, 没记录的在后面)
                merged.sort(key=lambda m: (0 - _lm_sort_ts(m)[0], -_lm_sort_ts(m)[1]))
        # ---- 排序选项: new(默认=最新收藏,按bookmarkId收藏时间) / old / relevance(搜索相关度,手动选) / author / random ----
        # 注意: createDate 是作品发布日期, 不是收藏时间; bookmarkId 才随收藏单调递增
        sort_param = urllib.parse.parse_qs(_u.query).get("sort", ["new"])[0].strip()
        if _is_plugin_src:
            pass   # 插件源已按 mtime/name/size 排好, 不再用 bookmarkId 覆盖
        elif src_param == GLOBAL_SOURCE:
            # 各源 id 体系不同(数字/字母混排), 拿 bookmarkId 排序等于随机。
            # 只支持 random 打散, 其余保持交错顺序。
            if sort_param == "random":
                import random as _rndg
                _rndg.shuffle(merged)
        elif sort_param == "new":
            merged.sort(key=lambda m: int(m.get("bookmarkId") or 0), reverse=True)
        elif sort_param == "old":
            merged.sort(key=lambda m: int(m.get("bookmarkId") or 0))
        elif sort_param == "author":
            merged.sort(key=lambda m: ((m.get("userName") or "").lower(), m.get("id", "")))
        elif sort_param == "random":
            import random as _rnd
            _rnd.shuffle(merged)
        # relevance / 默认: 保持上面的相关度序

        # ---- 全局浏览模式: 过滤之后再按源轮转 ----
        # 为什么必须放在过滤之后: 安全模式会滤掉大量 R18, pixiv 的可见条目
        # 集中在列表后段。若按"合并前"的交错取页, 首屏会几乎全是 iwara ——
        # 看起来像 pixiv 没进来。这里按源把所有可见条目重新轮转一遍,
        # 保证每一屏各源都露脸。
        # 只对"空搜索浏览"生效: 有搜索词时相关度优先, 打散会毁掉排序。
        if src_param == GLOBAL_SOURCE and not words and sort_param != "random":
            _buckets = {}
            for _m in merged:
                _buckets.setdefault(_m.get("source") or "pixiv", []).append(_m)
            _order = [x for x in global_sources() if x in _buckets]
            _rot = []
            _i = 0
            while True:
                _added = False
                for _s in _order:
                    _b = _buckets[_s]
                    if _i < len(_b):
                        _rot.append(_b[_i])
                        _added = True
                if not _added:
                    break
                _i += 1
            merged = _rot
        # 分页支持
        offset = int(urllib.parse.parse_qs(_u.query).get("offset", [0])[0])
        limit = int(urllib.parse.parse_qs(_u.query).get("limit", [200])[0])
        total = len(merged)
        items = merged[offset:offset+limit]
        if debug_on():
            _dbg("SEARCH", f"q_len={len(q)} tag={tagf[:20] or '-'} coltag={colt[:16] or '-'} sort={urllib.parse.parse_qs(_u.query).get('sort',['new'])[0]} safe={safe_mode} total={total} offset={offset} ret={len(items)}")
        req.send_json(200, {"total": total, "items": items, "offset": offset, "limit": limit})
        return hk.SENT

    @hk.route("GET", "/api/sources")
    def api_sources(req, _q):
        _u = urllib.parse.urlparse(req.path)
        """来源列表: 前端据此渲染来源标签页(名称/条数/是否可用)。"""
        reload_nhentai_if_changed()
        reload_iwara_if_changed()
        out = []
        _real = real_sources()
        # 全局行的条数 = 各源**可见**条数之和。
        # 为什么强调可见: pixiv 有一批作品已失效(isMasked), /api/search 会
        # 无条件过滤掉。若这里按原始条数相加, 标签页写 11716、点进去只有
        # 10765 —— 用户会以为全局丢数据了。数字必须和实际能翻到的一致。
        # 安全模式会过滤 R18 —— 标签页条数必须跟着变, 否则标签写 10764、
        # 开安全模式只翻到 2129, 用户会以为全局坏了。
        # 这里直接复用 _pub()(搜索用的是同一套判定), 保证两个数字永远一致。
        _safe_q = urllib.parse.parse_qs(_u.query).get("safe", ["0"])[0]
        _safe_now = _safe_q in ("1", "true", "on")

        def _visible_count(_src):
            _n = 0
            for _it in source_items(_src):
                _o = _pub(_it, [])
                if _o.get("isMasked"):
                    continue
                if _safe_now and (_o.get("isR18") or _o.get("manHidden")
                                     or _o.get("srcSafeHidden")):
                    continue
                _n += 1
            return _n
        _all_count = sum(_visible_count(x) for x in global_sources())
        for _s in active_sources():
            if _s == GLOBAL_SOURCE:
                out.append({
                    "key": GLOBAL_SOURCE,
                    "label": GLOBAL_LABEL,
                    "count": _all_count,
                    "available": True,
                    "icon": "🌐",
                    "merged": list(global_sources()),
                })
                continue
            _items = source_items(_s)
            # 数据文件不存在 = 该源未启用(不是错误, 界面上显示"未导入")
            _f = SOURCE_FILE.get(_s)
            _avail = True if _f is None else os.path.exists(_f)
            _row = {
                "key": _s,
                "label": source_label_of(_s),
                # available=False(数据文件缺失)时保留原始 0/条数, 前端显示"未导入"
                "count": _visible_count(_s) if _avail else len(_items),
                "available": _avail,
            }
            _ic = source_icon_of(_s)
            if _ic:
                _row["icon"] = _ic
            # dirscan = 文件型插件(本地媒体库)。前端靠这个标记决定要不要显示
            # 「只看 0 字节 / 大小不限 / 重扫」那套筛选条 —— 18comic 这种
            # 数据文件型插件没有文件大小概念, 显示出来只会是一排 0 B。
            # 整源被安全模式隐藏(前端据此显示提示条; 不只是"0 条")
            if _safe_now and _s in SAFE_HIDDEN_SOURCES:
                _row["safeHidden"] = True
            _pp = plugin_of(_s)
            if _pp and (_pp.get("search_type") or "") == "dirscan":
                _row["dirscan"] = True
            if _s in PLUGIN_ERR:
                _row["error"] = PLUGIN_ERR[_s]
            out.append(_row)
        return req.send_json(200, {"sources": out, "current": "pixiv"})



        return hk.SENT

    # ===== v1.22.16 插件半自动抓取(B 档) =====
    @hk.route("POST", "/api/plugin/open-browser")
    def api_plugin_open_browser(req, _q):
        """① 打开独立 Edge(不碰用户日常浏览器)到该源的收藏页, 让用户在里面登录。"""
        if _lite_deny(req, "插件浏览器登录"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        pid = (data.get("pid") or "").strip()
        if _pf is None:
            return req.send_json(500, {"ok": False, "error": "抓取器不可用"})
        if pid not in _pf.SPEC:
            return req.send_json(400, {"ok": False, "error": "该插件不支持浏览器抓取"})
        ok, msg = _pf.open_edge(pid, os.path.join(APP_DATA, "plugin_edge"))
        return req.send_json(200, {"ok": ok, "msg": msg, "url": _pf.SPEC[pid]["url"]})
        return hk.SENT

    @hk.route("POST", "/api/plugin/fetch")
    def api_plugin_fetch(req, _q):
        """② 开始抓取: 先看登录态, 已登录则后台线程翻页抓取。"""
        if _lite_deny(req, "插件抓取"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        pid = (data.get("pid") or "").strip()
        if _pf is None:
            return req.send_json(500, {"ok": False, "error": "抓取器不可用"})
        if pid not in _pf.SPEC:
            return req.send_json(400, {"ok": False, "error": "该插件不支持浏览器抓取"})
        if not _pf.cdp_up():
            return req.send_json(200, {"ok": False, "need_login": True,
                                        "error": "还没打开浏览器 — 先点「① 打开浏览器登录」"})
        st, msg = _pf.check_login(pid)
        if st == "need_login":
            return req.send_json(200, {"ok": False, "need_login": True, "error": msg})
        if st == "error":
            return req.send_json(200, {"ok": False, "error": msg})
        ok, msg2 = _pf.start_fetch(pid)
        return req.send_json(200, {"ok": ok, "msg": msg2, "error": "" if ok else msg2})
        return hk.SENT

    @hk.route("GET", "/api/plugin/fetch-state")
    def api_plugin_fetch_state(req, _q):
        """抓取进度: {state: running|done|need_login|error|cancelled, page, total, msg}"""
        if _lite_deny(req, "插件抓取进度"):
            return hk.SENT
        _u = urllib.parse.urlparse(req.path)
        pid = urllib.parse.parse_qs(_u.query).get("pid", [""])[0].strip()
        if _pf is None:
            return req.send_json(500, {"ok": False, "error": "抓取器不可用"})
        st = dict(_pf.FETCH_STATE.get(pid) or {"state": "idle", "msg": ""})
        st["ok"] = True
        st["pid"] = pid
        return req.send_json(200, st)

    @hk.route("POST", "/api/plugin/fetch-cancel")
    def api_plugin_fetch_cancel(req, _q):
        if _lite_deny(req, "插件抓取"):
            return hk.SENT
        try:
            n = int(req.headers.get("Content-Length") or 0)
            data = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        pid = (data.get("pid") or "").strip()
        if _pf is not None:
            _pf.cancel_fetch(pid)
        return req.send_json(200, {"ok": True})
        return hk.SENT

    @hk.route("POST", "/api/local/pick-folder")
    def api_local_pick_folder(req, _q):
        """弹 Windows 的「选择文件夹」对话框(独立 powershell 进程, STA)。
        返回 {ok, path} ; 用户取消 → ok=False, cancelled=True。"""
        if _lite_deny(req, "本地媒体库目录选择"):
            return hk.SENT
        import base64 as _b64
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
            "$d.Description='选择要搜索的文件夹';$d.ShowNewFolderButton=$false;"
            "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;$o.StartPosition='CenterScreen';"
            "$o.WindowState='Minimized';$o.ShowInTaskbar=$false;$o.Show();"
            "$r=$d.ShowDialog($o);$o.Close();"
            "if($r -eq [System.Windows.Forms.DialogResult]::OK){[Console]::Out.Write($d.SelectedPath)}"
        )
        enc = _b64.b64encode(ps.encode("utf-16le")).decode("ascii")
        try:
            cp = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-EncodedCommand", enc],
                                capture_output=True, timeout=300)
            out = (cp.stdout or b"").decode("utf-8", "replace").strip()
        except subprocess.TimeoutExpired:
            return req.send_json(200, {"ok": False, "cancelled": True, "error": "对话框超时"})
        except Exception as e:
            return req.send_json(200, {"ok": False, "error": repr(e)[:120]})
        if not out:
            return req.send_json(200, {"ok": False, "cancelled": True})
        if not os.path.isdir(out):
            return req.send_json(200, {"ok": False, "error": "选择的不是有效目录"})
        return req.send_json(200, {"ok": True, "path": out})
        return hk.SENT

    @hk.route("GET", "/api/plugin/snippet")
    def api_plugin_snippet(req, _q):
        _u = urllib.parse.urlparse(req.path)
        """返回在浏览器里跑的收藏抓取脚本(GET; 用户复制到控制台执行)。"""
        if _lite_deny(req, "插件抓取脚本"):
            return hk.SENT
        pid = urllib.parse.parse_qs(_u.query).get("pid", ["18comic"])[0].strip()
        p = plugin_of(pid)
        if not p:
            return req.send_json(404, {"ok": False, "error": "插件不存在"})
        # v1.22.16: 按源分派抓取脚本(nhentai / iwara 的数据格式与 18comic 不同)
        _snip = {"nhentai": _snippet_nhentai, "iwara": _snippet_iwara}.get(pid)
        _code = _snip() if _snip else _favorite_snippet(p.get("favorite_url") or "")
        return req.send_json(200, {"ok": True, "pid": pid,
                                    "url": p.get("favorite_url") or "",
                                    "snippet": _code})
        return hk.SENT

    @hk.route("GET", "/api/local/rescan")
    def api_local_rescan(req, _q):
        _u = urllib.parse.urlparse(req.path)
        """重新扫描本地目录(改了目录/新增文件后手动触发)。"""
        if _lite_deny(req, "本地媒体库重扫"):
            return hk.SENT
        pid = urllib.parse.parse_qs(_u.query).get("pid", ["localmedia"])[0]
        p = plugin_of(pid)
        if not p:
            return req.send_json(404, {"ok": False, "error": "插件不存在"})
        if not p.get("enabled"):
            return req.send_json(400, {"ok": False, "error": "插件未启用"})
        r = _load_plugin(p)
        return req.send_json(200, {"ok": "error" not in r, "count": r.get("count", 0),
                                    "error": r.get("error", ""),
                                    "stats": PLUGIN_STATS.get(pid, {})})
        return hk.SENT

    @hk.route("GET", "/api/local/trash-preview")
    def api_local_trash_preview(req, _q):
        _u = urllib.parse.urlparse(req.path)
        """清理 0 字节前的预检: 返回将要删除的文件清单 + 一次性确认 token。"""
        if _lite_deny(req, "本地媒体库清理"):
            return hk.SENT
        pid = urllib.parse.parse_qs(_u.query).get("pid", ["localmedia"])[0]
        items = PLUGIN_DATA.get(pid) or []
        zeros = [x for x in items if x.get("zero") and x.get("_path")]
        total = sum(int(x.get("size") or 0) for x in zeros)
        tok = "%08x" % (random.getrandbits(32))
        _TRASH_TOKENS[tok] = (pid, time.time() + 300)  # 5 分钟有效
        return req.send_json(200, {
            "ok": True, "count": len(zeros), "bytes": total,
            "token": tok, "expires_in": 300,
            "sample": [x.get("title", "") for x in zeros[:10]],
        })
        return hk.SENT

    @hk.route("GET", "/api/stats")
    def api_stats(req, _q):
        """收藏统计: 作者排行/标签排行/年度趋势/R18比例, 供统计面板"""
        reload_pixiv_if_changed()
        from collections import Counter
        author_cnt = Counter()
        tag_cnt = Counter()
        year_cnt = Counter()
        n_total = len(BOOKMARKS)
        n_r18 = 0
        n_masked = 0
        for it in BOOKMARKS:
            un = it.get("userName") or ""
            if un and un != "-----":
                author_cnt[un] += 1
            for t in (it.get("tags") or []):
                tg = t.get("tag") if isinstance(t, dict) else str(t)
                if tg:
                    tag_cnt[tg] += 1
            cd = it.get("createDate") or ""
            if cd[:4].isdigit() and cd[:4] not in ("1970",):
                year_cnt[cd[:4]] += 1
            xr = it.get("xRestrict")
            if xr in (1, 2) or (it.get("sl") or 0) >= 6:
                n_r18 += 1
            if it.get("isMasked"):
                n_masked += 1
        req.send_json(200, {
            "total": n_total,
            "r18": n_r18,
            "masked": n_masked,
            "safe": max(0, n_total - n_r18 - n_masked),
            "top_authors": [{"name": k, "count": v} for k, v in author_cnt.most_common(20)],
            "top_tags": [{"tag": k, "count": v} for k, v in tag_cnt.most_common(50)],
            "by_year": [{"year": y, "count": c} for y, c in sorted(year_cnt.items())],
        })
        return hk.SENT

    @hk.route("GET", "/api/authors")
    def api_authors(req, _q):
        """作者聚合视图: 收藏里的画师 + 作品数 + 最新一张封面。

        为什么不在前端算: 8841 条的作者统计每次打开都要重算一遍, 还得分页。
        服务端一次遍历就好, 和 /api/stats 用的是同一套字段。

        参数:
          q      名字模糊过滤(小写包含, 拼音也能命中? 不 —— 只比原文和小写)
          limit  最多返回多少个作者(默认 200, 上限 2000)
          min    最少作品数(默认 1)
          safe=1 时把"全是 R18 的作者"排到后面(不是过滤, 过滤会造成
                 安全模式里作者数突然缩水, 用户以为数据丢了)
        """
        reload_pixiv_if_changed()
        _u = urllib.parse.urlparse(req.path)
        _q2 = urllib.parse.parse_qs(_u.query)
        _kw = (_q2.get("q", [""])[0] or "").strip().lower()
        try:
            _lim = int(_q2.get("limit", ["200"])[0])
        except Exception:
            _lim = 200
        _lim = max(1, min(_lim, 2000))
        try:
            _min = int(_q2.get("min", ["1"])[0])
        except Exception:
            _min = 1

        _R18_TAGS = {"r-18", "r-18g", "r18", "r18g"}
        agg = {}
        for it in BOOKMARKS:
            _n = (it.get("userName") or it.get("author") or it.get("user") or "").strip()
            if not _n or _n == "-----":
                continue
            if _kw and _kw not in _n.lower():
                continue
            _r = agg.get(_n)
            if _r is None:
                _r = agg[_n] = {"name": _n, "count": 0, "r18": 0,
                                "cover": "", "_bid": -1}
            _r["count"] += 1
            _tags = [(t.get("tag") if isinstance(t, dict) else str(t) or "").lower()
                     for t in (it.get("tags") or [])]
            _is_r18 = (it.get("xRestrict", 0) or 0) > 0 or (it.get("sl") or 0) >= 6 \
                or any(t in _R18_TAGS for t in _tags)
            if _is_r18:
                _r["r18"] += 1
            try:
                _bid = int(it.get("bookmarkId") or 0)
            except Exception:
                _bid = 0
            if _bid > _r["_bid"] and not it.get("isMasked"):
                _r["_bid"] = _bid
                _r["cover"] = str(it.get("id") or "")

        items = [v for v in agg.values() if v["count"] >= _min]
        # 安全模式下"有安全作品"的作者排前面, 全 R18 的排后面但**不隐藏** ——
        # 隐藏会让作者总数跟着安全模式跳变, 用户以为收藏少了。
        _safe_mode = (_q2.get("safe", ["0"])[0] in ("1", "true", "on"))
        items.sort(key=lambda v: ((v["r18"] >= v["count"]) if _safe_mode else False,
                                  -v["count"], v["name"]))
        for v in items:
            v.pop("_bid", None)
        return {"ok": True, "total": len(items), "items": items[:_lim]}

    @hk.route("GET", "/api/health")
    def api_health(req, _q):
        """健康检查: 数据/缓存/磁盘/端口状态, 供诊断用(只读)"""
        def _dir_ok(d):
            try:
                os.makedirs(d, exist_ok=True)
                t = os.path.join(d, ".healthcheck")
                open(t, "w").write("ok")
                os.remove(t)
                return True
            except Exception:
                return False
        try:
            import shutil as _sh
            _du = _sh.disk_usage(APP_DATA)
            disk_free_gb = round(_du.free / (1024**3), 2)
        except Exception:
            disk_free_gb = -1
        n_bookmarks = len(BOOKMARKS)
        n_coltags = sum(len(v) for v in COLTAG_MAP.values())
        n_thumbs = len(os.listdir(THUMB)) if os.path.isdir(THUMB) else 0
        thumb_size_mb = -1
        try:
            thumb_size_mb = round(sum(
                os.path.getsize(os.path.join(THUMB, f))
                for f in os.listdir(THUMB) if os.path.isfile(os.path.join(THUMB, f))
            ) / (1024**2), 1)
        except Exception:
            pass
        n_backups = len(os.listdir(BACKUP_DIR)) if os.path.isdir(BACKUP_DIR) else 0
        uptime_s = round(_time_mod.time() - _START_TS, 0)
        req.send_json(200, {
            "ok": True,
            "version": VERSION,
            "uptime_s": uptime_s,
            "data": {
                "bookmarks": n_bookmarks,
                "coltag_items": n_coltags,
                "coltag_groups": len(COLTAG_MAP),
                "data_writable": _dir_ok(OUT),
                "thumb_writable": _dir_ok(THUMB),
            },
            "cache": {"thumbs": n_thumbs, "thumbs_mb": thumb_size_mb},
            "disk": {"free_gb": disk_free_gb},
            "backup": {"files": n_backups},
            "import": dict(_import_state),
            # 网络熔断状态: 无代理/代理没开时界面要能提示用户
            "net": net_status(),
        })

        return hk.SENT

    @hk.route("GET", "/api/settings")
    def api_settings_get(req, _q):
        """读取当前配置与清晰度档位"""
        # 返回当前配置(proxy 等) + 预览清晰度档位
        cfg = load_config()
        req.send_json(200, {
            "proxy": (cfg.get("proxy") or ""),
            "thumb_quality": THUMB_QUALITY,
            "thumb_presets": {k: {"label": v["label"], "desc": v["desc"], "size": v["size"]}
                              for k, v in THUMB_PRESETS.items()},
        })

        return hk.SENT

    @hk.route("GET", "/api/settings/draft")
    def api_settings_draft_get(req, _q):
        """读取草稿设置"""
        # 返回草稿设置
        draft = _get_draft_settings()
        req.send_json(200, draft)
        return hk.SENT

    @hk.route("GET", "/api/about")
    def api_about(req, _q):
        """版本与更新信息"""
        # 返回版本信息
        v = LATEST_VER
        req.send_json(200, {
            "version": VERSION,
            "github": "https://github.com/Hzm66647/PixivFavSearch",
            "checking": v.get("checking", False),
            "ok": v.get("ok", False),
            "latest": v.get("version"),
            "url": v.get("url"),
            "update": bool(v.get("ok") and v.get("version") and _ver_gt(v["version"], VERSION)),
        })
        return hk.SENT

    @hk.route("GET", "/api/autostart")
    def api_autostart_get(req, _q):
        """开机自启动状态。enabled = 注册表里有值 且 没被任务管理器禁用。"""
        req.send_json(200, _autostart_status())
        return hk.SENT

    @hk.route("POST", "/api/autostart")
    def api_autostart_set(req, _q):
        """开关开机自启动。只写 HKCU\\...\\Run，不需要管理员。"""
        try:
            n = int(req.headers.get("Content-Length") or 0)
            body = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        if "enabled" not in body:
            req.send_json(400, {"ok": False, "error": "缺少 enabled"})
            return hk.SENT
        req.send_json(200, _autostart_set(bool(body.get("enabled"))))
        return hk.SENT

    @hk.route("GET", "/api/update/state")
    def api_update_state(req, _q):
        """就地更新的准备情况: 已下载哪个文件、能不能装、当前/最新版本。"""
        nx = _update_new_exe_path()
        good, why = _looks_like_exe(nx)
        v = LATEST_VER or {}
        req.send_json(200, {
            "ok": True,
            "current": VERSION,
            "latest": v.get("version"),
            "update": bool(v.get("ok") and v.get("version") and _ver_gt(v["version"], VERSION)),
            "downloadUrl": v.get("url"),
            "changelog": v.get("changelog") or "",
            "checkTime": v.get("time") or "",
            "downloaded": bool(good),
            "downloadedPath": nx if good else "",
            "downloadedBytes": (os.path.getsize(nx) if good else 0),
            "reason": why,
            "canApply": bool(good and getattr(sys, "frozen", False)),
            "frozen": bool(getattr(sys, "frozen", False)),
        })

    @hk.route("POST", "/api/update/apply")
    def api_update_apply(req, _q):
        """装已下载的新版并重启。

        不接受任何路径参数 —— 只用固定的 %TEMP%/PixivFavSearch_Update/PixivFavSearch_new.exe。
        让前端能指定"要覆盖哪个文件"等于给了一个任意文件写入的口子。
        """
        res = apply_update()
        req.send_json(200 if res.get("ok") else 400, res)
        if res.get("ok"):
            # 让前端有时间把响应读完, 再退出让出 exe 的文件锁
            def _bye():
                import time as _t
                _t.sleep(0.8)
                os._exit(0)
            threading.Thread(target=_bye, daemon=True).start()
        return hk.SENT

    @hk.route("GET", "/api/update/check")
    def api_update_check(req, _q):
        """检查是否有新版本"""
        result = check_update()
        req.send_json(200, result)
        return hk.SENT

    @hk.route("POST", "/api/update/download")   # 前端用 POST: 要把下载地址放 body
    @hk.route("GET", "/api/update/download")    # 兼容旧调用(地址走默认值)
    def api_update_download(req, _q):
        """下载更新到 %TEMP%\\PixivFavSearch_Update\\PixivFavSearch_new.exe

        下载完立刻校验 MZ 头 + 体积 —— 被劫持时"下载成功"可能是 HTML 错误页。
        """
        try:
            n = int(req.headers.get("Content-Length") or 0)
            body = json.loads(req.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        download_url = body.get("url", UPDATE_DOWNLOAD_URL)
        result = download_update(download_url)
        req.send_json(200, result)
        return hk.SENT

    @hk.route("GET", "/api/tags")
    def api_tags(req, _q):
        """收藏标签汇总"""
        # 返回用户所有收藏标签(去重+词频),供前端下拉
        c = {}
        for it in BOOKMARKS:
            for t in (it.get("tags") or []):
                tag = (t.get("tag") if isinstance(t, dict) else str(t)).strip()
                if not tag: continue
                c[tag] = c.get(tag, 0) + 1
        tags = [{"tag": k, "count": v} for k, v in sorted(c.items(), key=lambda x: -x[1])]
        req.send_json(200, {"total": len(tags), "tags": tags})
        return hk.SENT

    @hk.route("GET", "/api/asset-pos")
    def api_asset_pos_get(req, _q):
        """读取素材位置"""
        d = {}
        if os.path.exists(POS_FILE):
            try: d = json.load(open(POS_FILE, encoding="utf-8"))
            except Exception: pass
        req.send_json(200, d)
        return hk.SENT


    @hk.route("GET", "/api/mobile/info")
    def api_mobile_info(req, _q):
        """手机连接信息: 局域网地址 + 访问密钥 + 二维码。

        密钥只对"本机请求"下发 —— 手机自己不需要看这个面板,
        而把密钥回给非本机请求等于扩大泄露面(手机中毒就全没了)。
        """
        _ip = req.client_address[0]
        is_local = _ip in ("127.0.0.1", "::1")
        ips = _lan_ipv4_list()
        out = {
            "ok": True,
            "is_local": is_local,
            "port": PORT,
            "lan_ips": ips,
            "key_persisted": os.path.exists(SECRET_FILE),
            # 不带密钥的地址: 任何设备都能看(自己拼 ?key= 才有用)
            "base_urls": ["http://%s:%d" % (i, PORT) for i in ips],
        }
        if is_local:
            # 带密钥的完整链接只回给本机 —— 连 urls 字段本身都不能给非本机,
            # 否则"隐藏 access_key 却把密钥塞在 urls 里"等于白藏。
            out["access_key"] = ACCESS_KEY
            out["urls"] = [{"ip": i,
                            "url": "http://%s:%d/?key=%s" % (i, PORT, ACCESS_KEY)}
                           for i in ips]
            out["qr_svg"] = _qr_svg(out["urls"][0]["url"]) if out["urls"] else ""
            out["short_url"] = out["base_urls"][0] if out["base_urls"] else ""
            out["secret_file"] = SECRET_FILE
        return out

    @hk.route("POST", "/api/mobile/reset-key", body={"confirm": hk.Bool(default=False)})
    def api_mobile_reset_key(req, p):
        """重置访问密钥。已连的手机全部掉线, 必须显式 confirm=true。"""
        if req.client_address[0] not in ("127.0.0.1", "::1"):
            raise hk.ApiError("forbidden", "只有本机能重置访问密钥", 403)
        if not p["confirm"]:
            raise hk.ApiError(
                "need_confirm",
                "重置会让已经连上的设备全部掉线, 需要在请求体里带 confirm=true", 400)
        new_key = _rotate_access_key()
        log_info("访问密钥已重置 | access key rotated (all device tokens invalidated)")
        ips = _lan_ipv4_list()
        return {"ok": True, "access_key": new_key,
                "urls": [{"ip": i, "url": "http://%s:%d/?key=%s" % (i, PORT, new_key)}
                         for i in ips],
                "qr_svg": _qr_svg("http://%s:%d/?key=%s" % (ips[0], PORT, new_key)) if ips else ""}


def start_server(host="127.0.0.1", port=None, daemon=True):
    global _server
    if _server is not None and _server._serving_thread and _server._serving_thread.is_alive():
        return _server
    port = port or PORT
    # 提高连接排队容量: 默认 request_queue_size=5, 浏览器并发拉图/多设备访问时会拒连
    ThreadingHTTPServer.request_queue_size = 128
    # 线程上限: 防瞬时并发/慢速 DoS 耗尽线程
    import threading as _th
    _MAX_THREADS = 64   # 缩略图洪峰(200/页)+搜索并发, 32 会饿死 search
    _THREAD_SEM = _th.BoundedSemaphore(_MAX_THREADS)
    _orig_process = ThreadingHTTPServer.process_request
    def _limited_process(self, request, client_address):
        if not _THREAD_SEM.acquire(blocking=False):
            # 线程满时不能静默 close: 客户端只会看到 ERR_CONNECTION_RESET /
            # "远程主机强迫关闭了一个现有的连接", 无从知道是"服务忙"。
            # 回一个 503 + Retry-After, 前端就能显示"稍后重试"而不是白屏。
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                                b"Retry-After: 1\r\n"
                                b"Content-Type: text/plain; charset=utf-8\r\n"
                                b"Content-Length: 12\r\n"
                                b"Connection: close\r\n\r\n"
                                b"server busy\n")
            except Exception:
                pass
            try: request.close()
            except Exception: pass
            return
        return _orig_process(self, request, client_address)
    ThreadingHTTPServer.process_request = _limited_process
    _orig_thread = ThreadingHTTPServer.process_request_thread
    def _release_thread(self, request, client_address):
        try:
            _orig_thread(self, request, client_address)
        finally:
            _THREAD_SEM.release()
    ThreadingHTTPServer.process_request_thread = _release_thread

    srv = ThreadingHTTPServer((host, port), H)
    _server = srv
    t = threading.Thread(target=srv.serve_forever, daemon=daemon)
    srv._serving_thread = t
    t.start()
    log_info(f"服务已启动 http://{host}:{port} | Server started at http://{host}:{port}")
    # 自动恢复缩略图预载(桌面 exe import 启动 / 命令行直跑 都走这里)
    _auto_resume_prefetch()
    return srv

def stop_server():
    global _server
    if _server is not None:
        try: _server.shutdown()
        except Exception: pass
        try: _server.server_close()
        except Exception: pass
        log_info("服务已停止 | Server stopped")
        _server = None

if __name__ == "__main__":
    # 命令行直接运行: 前台绑定 0.0.0.0 供局域网访问, 阻塞等待
    srv = start_server(host="0.0.0.0", daemon=False)
    print(f"[OK] Started: http://127.0.0.1:{PORT}/ (whitelist={sorted(ALLOWED_IPS)})")
    _dbg("SYS", f"服务启动 port={PORT} version={VERSION} python={sys.version.split()[0]}")
    try:
        while srv._serving_thread.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        stop_server()