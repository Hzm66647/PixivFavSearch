# -*- coding: utf-8 -*-
"""插件抓取器(半自动 B 档): 用独立 Edge 实例(不碰用户日常 Edge)完成外站收藏抓取。

流程(用户视角):
  1) 在设置/引导页点「打开浏览器登录」→ 启动本模块的 Edge(独立 user-data-dir, CDP 端口 9231)
     打开该源的收藏页; 用户在里面登录一次(登录态留在这个独立 profile 里)。
  2) 回来点「开始抓取」→ 本模块连 CDP, 在页面里翻页读收藏, 进度写入 FETCH_STATE。
  3) 抓完写数据文件(nhentai.json / iwara.json / 18comic.json 各自原生格式), 调 reload 回调重载插件。

设计约束:
  - 只连/只启本模块自己的 Edge 实例(独立 profile + 独立端口), **绝不杀/不碰**用户浏览器进程。
  - 登录判定 = 收藏页 DOM 里有没有内容节点; 没登录 → 返回 need_login, 绝不当成「0 条」落盘。
  - 全程手动触发, 失败即停(不自动重试), 进度可查、可被取消(cancel 标志)。
  - 每页之间必须有 sleep(nhentai 12s / iwara 8s / 18comic 2s), 这是站点限流实测值, 不要调小。
"""
import json, os, time, threading, subprocess, urllib.request

CDP_PORT = 9231
_EDGE_EXE_CANDIDATES = [
    os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
]

# 每个源的抓取参数。sleep=页间等待(秒); max_pages 上限防跑飞。
SPEC = {
    "nhentai": {"url": "https://nhentai.net/user/favorites/", "page_param": "page",
                 "sleep": 12, "max_pages": 80, "ready_js": "document.querySelectorAll('.gallery').length"},
    "iwara": {"url": "https://www.iwara.tv/favorites/videos", "page_param": "page",
               "sleep": 8, "max_pages": 60, "ready_js": "document.querySelectorAll('.videoTeaser').length"},
    "18comic": {"url": "https://18comic.vip/user/<你的用户名>/favorite/albums", "page_param": "page",
                 "sleep": 2, "max_pages": 200, "ready_js": "document.querySelectorAll('a[href*=\"/album/\"]').length"},
}

# 页面内抽取脚本(每页跑一次)。返回 JSON 字符串的数组。
EXTRACT_JS = {
    "nhentai": r"""
(()=>{const out=[];document.querySelectorAll('.gallery').forEach(g=>{
 const a=g.querySelector('a.cover');if(!a)return;
 const m=(a.getAttribute('href')||'').match(/\/g\/(\d+)/);if(!m)return;
 const img=g.querySelector('img');
 const alt=img?(img.getAttribute('alt')||''):'';
 const tit=(alt||((g.querySelector('.caption')||{}).textContent)||'').trim();
 const cls=g.className||'';const lm=cls.match(/lang-([a-z]+)/);
 let th=img?(img.getAttribute('data-src')||img.getAttribute('src')||''):'';
 if(th.startsWith('//'))th='https:'+th;
 out.push({id:m[1],title:tit,thumb:th,url:'https://nhentai.net/g/'+m[1]+'/',lang:lm?lm[1]:''});
});return JSON.stringify(out);})()
""",
    "iwara": r"""
(()=>{const out=[];document.querySelectorAll('.videoTeaser').forEach(c=>{
 const a=c.querySelector('a[href*="/video/"]');if(!a)return;
 const m=a.href.match(/\/video\/([^/]+)(?:\/([^/]+))?/);if(!m)return;
 const img=c.querySelector('img');
 const te=c.querySelector('.videoTeaser__title');
 const ue=c.querySelector('.username');
 const vw=c.querySelector('.views .text--tiny');
 const lk=c.querySelector('.likes .text--tiny');
 const du=c.querySelector('.duration .text--tiny');
 let th=img?(img.src||''):'';if(th.startsWith('//'))th='https:'+th;
 out.push({id:m[1],slug:m[2]||'',title:te?(te.getAttribute('title')||te.innerText||'').trim():'',
   user:ue?(ue.getAttribute('title')||ue.innerText||'').trim():'',userUrl:ue?ue.href:'',
   thumb:th,views:vw?vw.innerText.trim():'',likes:lk?lk.innerText.trim():'',duration:du?du.innerText.trim():''});
});return JSON.stringify(out);})()
""",
    "18comic": r"""
(()=>{const all=new Map();document.querySelectorAll('a[href*="/album/"]').forEach(a=>{
 const m=(a.getAttribute('href')||'').match(/\/album\/(\d+)/);if(!m)return;
 const img=a.querySelector('img');
 const t=(a.getAttribute('title')||a.textContent||'').replace(/刪除\s*$/,'').replace(/\s+/g,' ').trim();
 let th=img?(img.getAttribute('data-original')||img.getAttribute('data-src')||img.getAttribute('src')||''):'';
 all.set(m[1],{id:m[1],title:t,url:'https://18comic.vip/album/'+m[1]+'/',thumb:th});
});return JSON.stringify([...all.values()]);})()
""",
}

FETCH_STATE = {}   # {pid: {state, page, total, msg, done_at, cancelled}}
_LOCKS = {}
_STOP = {}


def _lock(pid):
    if pid not in _LOCKS:
        _LOCKS[pid] = threading.Lock()
    return _LOCKS[pid]


def _edge_exe():
    for c in _EDGE_EXE_CANDIDATES:
        if c and os.path.exists(c):
            return c
    return None


def cdp_up(port=CDP_PORT):
    try:
        s = socket_connect(port)
        s.close()
        return True
    except Exception:
        return False


def socket_connect(port, timeout=2):
    import socket
    s = socket.create_connection(("127.0.0.1", int(port)), timeout=timeout)
    return s


def open_edge(pid, profile_dir, port=CDP_PORT):
    """启动/复用本模块的独立 Edge 实例并打开该源收藏页。

    Returns: (ok, msg)
    """
    spec = SPEC.get(pid)
    if not spec:
        return False, "未知插件: %s" % pid
    url = spec["url"]
    if cdp_up(port):
        # 已在运行: 新开一个标签页指过去
        try:
            import websocket
            tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=3).read())
            t = next((x for x in tabs if x.get("type") == "page"), None)
            if t:
                ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=5)
                ws.send(json.dumps({"id": 1, "method": "Page.navigate", "params": {"url": url}}))
                ws.close()
                return True, "已在该浏览器里打开收藏页"
            return True, "浏览器已在运行"
        except Exception as e:
            return True, "浏览器已在运行(%r)" % (e,)
    exe = _edge_exe()
    if not exe:
        return False, "未找到 Microsoft Edge"
    os.makedirs(profile_dir, exist_ok=True)
    try:
        subprocess.Popen([exe, "--remote-debugging-port=%d" % port,
                          "--user-data-dir=%s" % profile_dir,
                          "--no-first-run", "--no-default-browser-check", "--new-window", url],
                         close_fds=True)
    except Exception as e:
        return False, repr(e)[:100]
    for _ in range(30):
        time.sleep(0.5)
        if cdp_up(port):
            return True, "已启动独立 Edge(登录状态会保存在这个专用浏览器里)"
    return False, "Edge 启动超时"


class _CDP:
    """极简 CDP 客户端(python 侧驱动页面)。"""
    def __init__(self, port=CDP_PORT, url_match=None):
        import websocket
        tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=3).read())
        cand = [t for t in tabs if t.get("type") == "page"]
        if url_match:
            m = [t for t in cand if url_match in (t.get("url") or "")]
            if m:
                cand = m
        if not cand:
            raise RuntimeError("没有可用的标签页")
        self.page = cand[0]
        self.ws = websocket.create_connection(self.page["webSocketDebuggerUrl"], timeout=60)
        self.ws.settimeout(60)
        self.i = 0

    def cmd(self, method, params=None):
        self.i += 1
        cid = self.i
        self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            r = json.loads(self.ws.recv())
            if r.get("id") == cid:
                if "error" in r:
                    raise RuntimeError(str(r["error"])[:200])
                return r.get("result", {})

    def js(self, expr, await_promise=True):
        r = self.cmd("Runtime.evaluate", {"expression": expr, "awaitPromise": await_promise,
                                          "returnByValue": True})
        if "exceptionDetails" in r:
            raise RuntimeError(str(r["exceptionDetails"])[:240])
        return r.get("result", {}).get("value")

    def goto(self, url):
        self.cmd("Page.enable")
        self.cmd("Page.navigate", {"url": url})

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def _wait_ready(c, js_expr, timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = c.js("(function(){try{return %s||0}catch(e){return 0}})()" % js_expr, await_promise=False)
            if v and int(v) > 0:
                return int(v)
        except Exception:
            pass
        time.sleep(0.8)
    return 0


def check_login(pid, port=CDP_PORT):
    """在已打开的 Edge 里看一眼收藏页有没有内容。Returns: ('ok'|'need_login'|'error', msg)"""
    spec = SPEC.get(pid)
    if not spec:
        return "error", "未知插件"
    try:
        c = _CDP(port, url_match=pid if pid == "iwara" else None)
    except Exception:
        return "error", "CDP 未连接(先在第一步打开浏览器登录)"
    try:
        cur = (c.page.get("url") or "")
        host_keys = {"nhentai": "nhentai.net", "iwara": "iwara.tv", "18comic": "18comic"}
        if host_keys[pid] not in cur:
            c.goto(spec["url"])
            time.sleep(4.5)
            c = _CDP(port)
        n = _wait_ready(c, spec["ready_js"], timeout=18)
        url_now = ""
        try:
            url_now = c.js("location.href", await_promise=False) or ""
        except Exception:
            pass
        if n > 0:
            return "ok", "已登录(首屏 %d 条)" % n
        body = ""
        try:
            body = (c.js("document.body.innerText.slice(0,400)", await_promise=False) or "").lower()
        except Exception:
            pass
        if ("login" in (url_now or "").lower()) or ("登录" in body) or ("log in" in body):
            return "need_login", "未登录: 请在打开的浏览器窗口里登录后再点抓取"
        return "need_login", "没看到收藏内容(可能未登录或页面未加载完)"
    finally:
        try:
            c.close()
        except Exception:
            pass


def start_fetch(pid, port=CDP_PORT):
    """后台线程抓取。返回 (ok, msg)。已在进行中 → 拒绝启动。"""
    spec = SPEC.get(pid)
    if not spec:
        return False, "未知插件: %s" % pid
    if FETCH_STATE.get(pid, {}).get("state") == "running":
        return False, "已经在抓取了"
    FETCH_STATE[pid] = {"state": "running", "page": 0, "total": 0, "msg": "准备中…", "done_at": 0}
    _STOP[pid] = False
    t = threading.Thread(target=_worker, args=(pid, port), daemon=True)
    t.start()
    return True, "已开始抓取"


def cancel_fetch(pid):
    _STOP[pid] = True
    st = FETCH_STATE.get(pid)
    if st and st.get("state") == "running":
        st["msg"] = "正在停止…"
    return True


def _worker(pid, port):
    spec = SPEC[pid]
    st = FETCH_STATE[pid]
    all_items = []
    seen = set()
    try:
        c = _CDP(port)
        try:
            base = spec["url"]
            page_n0 = _wait_ready(c, spec["ready_js"], timeout=15)
            if page_n0 == 0:
                c.goto(base)
                time.sleep(4.5)
                page_n0 = _wait_ready(c, spec["ready_js"], timeout=20)
            if page_n0 == 0:
                st.update(state="need_login", msg="收藏页没内容: 请先在浏览器里登录")
                return
            # 第 1 页 = 当前页
            items = json.loads(c.js(EXTRACT_JS[pid]) or "[]")
            for it in items:
                if it.get("id") and it["id"] not in seen:
                    seen.add(it["id"]); all_items.append(it)
            st.update(page=1, total=len(all_items), msg="第 1 页 · %d 条" % len(all_items))
            empty = 0
            for pno in range(2, int(spec["max_pages"]) + 1):
                if _STOP.get(pid):
                    st.update(state="cancelled", msg="已取消(已抓 %d 条, 未落盘)" % len(all_items))
                    return
                before = len(all_items)
                try:
                    c.goto(base + ("&" if "?" in base else "?") + "%s=%d" % (spec["page_param"], pno))
                except Exception:
                    break
                time.sleep(spec["sleep"])
                _wait_ready(c, spec["ready_js"], timeout=15)
                try:
                    items = json.loads(c.js(EXTRACT_JS[pid]) or "[]")
                except Exception:
                    items = []
                for it in items:
                    if it.get("id") and it["id"] not in seen:
                        seen.add(it["id"]); all_items.append(it)
                st.update(page=pno, total=len(all_items),
                          msg="第 %d 页 · 累计 %d 条" % (pno, len(all_items)))
                if len(all_items) == before:
                    empty += 1
                    if empty >= 2:
                        break
                else:
                    empty = 0
        finally:
            try:
                c.close()
            except Exception:
                pass
        # 回到第 1 页, 让用户看到的是自己的收藏列表
        try:
            c2 = _CDP(port); c2.goto(base); c2.close()
        except Exception:
            pass
        if not all_items:
            st.update(state="error", msg="一条都没抓到")
            return
        ok, msg = save_items(pid, all_items)
        if ok:
            st.update(state="done", msg="已导入 %d 条" % len(all_items), done_at=int(time.time()))
        else:
            st.update(state="error", msg=msg)
    except Exception as e:
        st.update(state="error", msg=("抓取异常: %r" % (e,))[:180])


def save_items(pid, items):
    """把抓到的条目按该源原生格式落盘。返回 (ok,msg)。"""
    try:
        path = _DATA_FILE[pid]
    except Exception:
        return False, "没有数据文件配置"
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception as e:
        return False, "写文件失败: %r" % (e,)
    try:
        if _RELOAD_CB:
            _RELOAD_CB(pid)
    except Exception:
        pass
    return True, "ok"


_DATA_FILE = {}
_RELOAD_CB = None


def configure(data_files, reload_cb):
    """由主服务在启动时注入: pid -> 数据文件绝对路径; reload_cb(pid) 重新加载该插件。"""
    global _RELOAD_CB
    _DATA_FILE.update(data_files or {})
    _RELOAD_CB = reload_cb
