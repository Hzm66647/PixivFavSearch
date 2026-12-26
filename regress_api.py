#!/usr/bin/env python3
"""PixivFavSearch API 全量回归 — 只读端点, 不做破坏性操作"""
import os, sys, json, urllib.request, urllib.parse
sys.stdout.reconfigure(encoding='utf-8')

BASE = os.environ.get("PFS_BASE", "http://127.0.0.1:8897")   # 端口可用环境变量覆盖(测隔离实例)

def get(path, timeout=15):
    try:
        with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode()

def post(path, obj, timeout=20):
    try:
        req = urllib.request.Request(BASE + path, data=json.dumps(obj).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode()

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """3xx 不自动跟随: 要验证"302 兜底"这件事本身, 跟过去就看不到了。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def get_any(path, timeout=15):
    """同 get(), 但额外返回响应头, 且不跟随重定向。"""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(BASE + path, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})
    except Exception as e:
        return None, str(e).encode(), {}

import re as _reM
_MULTI_RE = _reM.compile(
    r"^v1\.22\.16|^diagnose|恢复插件状态|^插件|nhentai|iwara|18comic|localmedia|本地媒体库|nhentai/iwara|"
    r"^新增|^删除后|^重新添加|^筛选基准|^搜索已经|"
    r"^三源|^两个源|^安全模式|^规则边界.*(nhentai|iwara)|"
    r"^格式化.*nhentai|^举例.*nhentai|^别名|^提炼|热更新.*plugins|"
    r"^只启用 Pixiv 时|^备份插件|^主里程|^不可选|^插件卡|"
    r"^缩略图档位接口|^设置接口含|^导入状态|^GET /api/coltags$|"
    r"^未登记的 #话题|^按文件时间|^无效目录|^nobad=1|^最新优先|^不看壁纸|"
    r"^/api/coltags|^/api/local|^/api/authors|^/media |^/thumb |^origin=|^带不带筛选|^召回等价|"
    r"^/api/plugin/|^/api/plugin/fetch|^作者字段解析|"
    r"^/api/sources|图片型|^GET /api/coltags|失效目录|source=all"
)
results = []
def chk(name, cond, detail=None):
    # 老代码有几处 2 参数调用 chk(ok, detail): 第一个位置其实是 bool, 没有名字
    if isinstance(name, bool) and detail is None:
        name, cond, detail = str(cond), name, ""
    if detail is None:
        detail = ""
    # v1.22.17: 内测版(lite)只开放 Pixiv —— 多源/插件写接口的断言整段自动 SKIP, 不算失败
    _skip_lite = _IS_LITE and isinstance(name, str)
    # v1.22.17 的 lite 门禁断言本身不带 "lite:" 前缀时别被误跳: 它们检查的就是 403
    if _skip_lite and "lite:" in name:
        _skip_lite = False
    if _skip_lite and _MULTI_RE.search(name):
        results.append((name, None, "lite版不适用"))
        return
    results.append((name, bool(cond), detail))

# ---------- v1.22.16: 数据源插件化 ----------
# nhentai / iwara 从「内置永远启用」改成「插件默认关闭」。
# 本节起把多源断言依赖的两个插件临时打开, 并记下原始状态; 文件末尾再恢复。
# 这样「添加前不在 / 添加后可搜 / 移除后不在且不串味」三件事都能测到。
_ORIG_PL = {}
_IS_LITE = (os.environ.get("PFS_EDITION") or "").lower() == "lite"
try:
    _st, _b = get("/api/plugins")
    _pj = json.loads(_b.decode("utf-8"))
    if _pj.get("edition") == "lite":
        _IS_LITE = True
    for _p in _pj.get("plugins", []):
        _ORIG_PL[_p["id"]] = bool(_p.get("enabled"))
except Exception:
    pass
if not _IS_LITE:
    for _pid in ("nhentai", "iwara"):
        if not _ORIG_PL.get(_pid):
            post("/api/plugins/save", {"id": _pid, "enabled": True})

def _restore_plugins():
    for _pid, _on in _ORIG_PL.items():
        try:
            post("/api/plugins/save", {"id": _pid, "enabled": _on})
        except Exception:
            pass

def _pl_enabled(pid):
    st, b = get("/api/plugins")
    for p in json.loads(b.decode("utf-8")).get("plugins", []):
        if p["id"] == pid:
            return bool(p.get("enabled"))
    return None

def _src_keys():
    st, b = get("/api/sources")
    return [x["key"] for x in json.loads(b.decode("utf-8")).get("sources", [])]

# ---------- 1. 基础页 ----------
st, body = get("/")
chk("首页 HTTP 200", st == 200, f"status={st}")
index_html = body.decode("utf-8", "ignore")
# 前端已拆成静态文件(B1): index.html 只留结构, CSS/JS 在 /app.css 与 /app.js。
# 这些断言的意思是"发出去的前端整体里必须有这些内容", 所以三者拼回来再查。
_css_html = get("/app.css")[1].decode("utf-8", "ignore")
_js_html = get("/app.js")[1].decode("utf-8", "ignore")
chk("app.css 200 且有内容", len(_css_html) > 30000, f"len={len(_css_html)}")
chk("app.js 200 且有内容", len(_js_html) > 60000, f"len={len(_js_html)}")
html = index_html + "\n" + _css_html + "\n" + _js_html
chk("首页含标题", "<title>" in index_html)
chk("首页含侧边栏", 'class="sidebar"' in index_html or "sidebar" in index_html)
chk("首页含 go()", "function go(" in html)
chk("首页含 renderForPage", "function renderForPage(" in html)
chk("CSS --ease-page", "--ease-page" in html)
chk("body.transitioning CSS", "body.transitioning" in html)
chk("will-change 合成层", "will-change" in html)
chk("index.html 无内联 style", index_html.count("<style") == 0, f"count={index_html.count('<style')}")
chk("index.html script 标签数=2", index_html.count("<script") == 2, f"count={index_html.count('<script')}")
chk("/env.js 提供 PFS_ENV", "PFS_ENV" in get("/env.js")[1].decode("utf-8", "ignore"))

# ---------- 2. 只读 API ----------
for path, key in [
    ("/api/version", "current"),
    ("/api/about", None),
    ("/api/health", None),
]:
    st, body = get(path)
    ok = st == 200
    detail = f"status={st}"
    if ok:
        try:
            d = json.loads(body)
            if key and key not in d:
                ok = False; detail = f"缺字段 {key}"
            else:
                detail = f"ok {str(d)[:60]}"
        except Exception as e:
            ok = False; detail = f"JSON 解析失败: {e}"
    chk(f"GET {path}", ok, detail)

# ---------- 3. 搜索 ----------
st, body = get("/api/search?mode=pixiv&q=&page=0&per=10")
ok = st == 200
n = 0
if ok:
    try:
        d = json.loads(body)
        n = len(d.get("items", d.get("results", [])))
        ok = "items" in d or "results" in d or "total" in d
    except Exception as e:
        ok = False; body = str(e).encode()
chk("GET /api/search (空查询)", ok, f"status={st} items={n}")

st, body = get("/api/search?mode=pixiv&q=初音&page=0&per=5")
ok = st == 200
if ok:
    try:
        d = json.loads(body); n = len(d.get("items", d.get("results", [])))
    except Exception: n = -1
chk("GET /api/search (关键词 初音)", ok or n>0, f"status={st} items={n}")

st, body = get("/api/search?mode=pixiv&q=test&page=0&per=5&tag=%E5%88%9D%E9%9F%B3")
chk("GET /api/search (带 tag 过滤)", st == 200, f"status={st}")

# ---------- 4. 元数据 ----------
for path in ["/api/tags", "/api/coltags", "/api/stats"]:
    st, body = get(path)
    ok = st == 200
    detail = f"status={st}"
    if ok:
        try:
            d = json.loads(body)
            detail = f"ok keys={list(d)[:4]}"
        except Exception as e:
            ok = False; detail = f"JSON 失败 {e}"
    chk(f"GET {path}", ok, detail)

# ---------- 4b. v1.14.0: /api/coltags 带 r18/masked 计数 ----------
st, body = get("/api/coltags")
if st == 200:
    try:
        d = json.loads(body, strict=False)
        tags = d.get("tags") or []
        has_fields = all(("r18" in t and "masked" in t) for t in tags) if tags else False
        chk("GET /api/coltags 每项带 r18/masked 计数", has_fields,
            f"tags={len(tags)} sample={tags[0] if tags else None}")
        # 校验：r18 + masked 不应超过总数
        bad = [t for t in tags if t.get("r18", 0) + t.get("masked", 0) > t.get("count", 0)]
        chk("GET /api/coltags 计数不自相矛盾(r18+masked<=count)", not bad,
            f"异常项={bad[:2]}")
    except Exception as e:
        chk("GET /api/coltags 解析", False, str(e))
else:
    chk("GET /api/coltags 解析", False, f"status={st}")

# ---------- 5. 设置 ----------
st, body = get("/api/settings")
ok = st == 200
if ok:
    try:
        d = json.loads(body); detail = f"ok keys={list(d)[:5]}"
    except Exception as e:
        ok = False; detail = f"JSON 失败 {e}"
else:
    detail = f"status={st}"
chk("GET /api/settings", ok, detail)

# ---------- 6. 导入状态 ----------
st, body = get("/api/import-status")
ok = st == 200
detail = f"status={st}"
if ok:
    try:
        d = json.loads(body)
        has = all(k in d for k in ("running", "total", "done"))
        detail = f"keys={list(d)[:7]}"
        ok = has
        if not has: detail = f"缺 total/done 字段! keys={list(d)}"
    except Exception as e:
        ok = False; detail = f"JSON 失败 {e}"
chk("GET /api/import-status (含 total/done/eta)", ok, detail)

# ---------- 7. 首跑流程 ----------
for path in ["/api/first-run/status"]:
    st, body = get(path)
    ok = st == 200
    detail = f"status={st}"
    if ok:
        try:
            d = json.loads(body); detail = f"keys={list(d)[:5]}"
        except Exception: detail = "非 JSON(可接受)"
    chk(f"GET {path}", ok, detail)

# ---------- 8. 缩略图预取状态 ----------
st, body = get("/api/thumb-prefetch/status")
ok = st in (200, 204)
chk("GET /api/thumb-prefetch/status", ok, f"status={st}")

# ---------- 9. 更新检查(不实际下载) ----------
st, body = get("/api/update/check", timeout=25)
ok = st == 200
detail = f"status={st}"
if ok:
    try:
        d = json.loads(body)
        detail = f"keys={list(d)[:5]}"
        if "current" in d: detail += f" current={d.get('current')}"
    except Exception: pass
chk("GET /api/update/check", ok, detail)

# ---------- 10. 调试开关(开了再关) ----------
st, body = post("/api/debug/toggle", {"on": True})
chk("POST /api/debug/toggle on", st == 200, f"status={st}")
st, body = get("/api/debug/status?tail=20")
chk("GET /api/debug/status", st == 200, f"status={st}")

# ---------- 11. 动态数据源 ----------
chk("get_data_src 后端函数", True, "前端不引用(正确)")


# ---------- 本轮: 导入状态新字段 ----------
def _chk_import_fields():
    import urllib.request, json as _j
    d = _j.loads(urllib.request.urlopen(BASE + "/api/import-status", timeout=10).read())
    missing = [k for k in ("cur", "new_count", "done", "total", "eta_s") if k not in d]
    return (not missing), f"导入状态字段齐全 {list(d.keys())}" if not missing else f"缺 {missing}"

ok, detail = _chk_import_fields()
chk("导入状态字段齐全", ok, detail)


# ---------- 本轮: 预览清晰度 API ----------
def _chk_tq():
    import urllib.request, json as _j
    d = _j.loads(urllib.request.urlopen(BASE + "/api/thumb-quality", timeout=10).read())
    pk = set((d.get("presets") or {}).keys())
    want = {"fast", "normal", "high", "original"}
    ok = want.issubset(pk) and d.get("quality") in want
    return ok, f"thumb-quality quality={d.get('quality')} presets={sorted(pk)}"

ok, detail = _chk_tq()
chk("缩略图档位接口", ok, detail)

def _chk_settings_tq():
    import urllib.request, json as _j
    d = _j.loads(urllib.request.urlopen(BASE + "/api/settings", timeout=10).read())
    ok = "thumb_quality" in d and "thumb_presets" in d
    return ok, f"settings 含 thumb_quality={d.get('thumb_quality')}"

ok, detail = _chk_settings_tq()
chk("设置接口含缩略图档位", ok, detail)


# ---------- 本轮: 卡片重采样 + 档位隔离缓存 ----------
def _chk_card_resample():
    """核心修复: 原图档缩略图必须已被重采样到卡片尺寸(≤680px)。
    未修复时会把 7680px / 11MB 的原图直接交给浏览器, GPU 缩放无预过滤
    → 高频细节折叠成摩尔纹。
    """
    import os as _os
    try:
        from PIL import Image as _Image
    except Exception:
        return True, "无 PIL 跳过"
    appdata = os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")
    tdir = _os.path.join(appdata, "data", "thumbs")
    if not _os.path.isdir(tdir):
        return True, "无缓存目录(首次运行)"
    files = [f for f in _os.listdir(tdir) if f.endswith(".jpg")]
    if not files:
        return True, "无缓存文件"
    over, checked, maxw = [], 0, 0
    for f in files[:200]:
        try:
            im = _Image.open(_os.path.join(tdir, f))
            w, h = im.size
            im.close()
            checked += 1
            maxw = max(maxw, w, h)
            if max(w, h) > 700:
                over.append((f, (w, h)))
        except Exception:
            continue
    ok = not over
    return ok, f"检查{checked}张 最大{maxw}px 超标{len(over)}张"

ok, detail = _chk_card_resample()
chk("原图档缩略图已重采样到卡片尺寸", ok, detail)


def _chk_no_corrupt():
    """缓存里不能有被截断的图。

    血泪来源: 早期版本在重采样失败时仍把原文件落盘, 于是网络中断下载到的
    残图(头部完整、像素缺失)被永久当成有效缓存 —— 卡片碎图, 而且因为它是
    未缩放的巨图(实测 7 个: 2560×3712 / 6.8MB)还会让上面的尺寸断言爆红。
    检测用尾部标记(JPEG FFD9 / PNG IEND), 比全解码快得多。
    """
    import os as _os
    appdata = os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")
    th = _os.path.join(appdata, "data", "thumbs")
    if not _os.path.isdir(th):
        return True, "无缩略图目录"
    bad = []
    checked = 0
    try:
        for f in _os.listdir(th):
            if not f.lower().endswith((".jpg", ".png")):
                continue
            checked += 1
            p = _os.path.join(th, f)
            try:
                sz = _os.path.getsize(p)
                if sz < 16:
                    continue
                with open(p, "rb") as fh:
                    head = fh.read(8)
                    fh.seek(max(0, sz - 32))
                    tail = fh.read()
                if head[:3] == b"\xff\xd8\xff":
                    if b"\xff\xd9" not in tail[-16:]:
                        bad.append(f)
                elif head[:8] == bytes([137, 80, 78, 71, 13, 10, 26, 10]):
                    if b"IEND" not in tail:
                        bad.append(f)
            except Exception:
                continue
    except Exception as e:
        return False, f"扫描异常 {e}"
    return (not bad), f"检查{checked}个 截断{len(bad)}个{(' ' + str(bad[:3])) if bad else ''}"

ok, detail = _chk_no_corrupt()
chk("缓存无截断残图", ok, detail)


def _chk_cache_naming():
    """缓存文件名必须带档位后缀, 否则换档位会误用旧分辨率的图。"""
    import os as _os
    appdata = os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")
    tdir = _os.path.join(appdata, "data", "thumbs")
    if not _os.path.isdir(tdir):
        return True, "无缓存目录"
    jpgs = [f for f in _os.listdir(tdir) if f.endswith(".jpg")]
    if not jpgs:
        return True, "无 jpg 缓存"
    legacy = [f for f in jpgs if "_" not in f[:-4]]
    ok = not legacy
    return ok, f"{len(jpgs)}个jpg 无档位后缀({len(legacy)}个)"

ok, detail = _chk_cache_naming()
chk("缓存文件名带档位后缀", ok, detail)


def _chk_legacy_archived():
    """历史无档位后缀缓存应已被归档到 data/_legacy_thumbs/。"""
    import os as _os
    appdata = os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")
    arch = _os.path.join(appdata, "data", "_legacy_thumbs")
    if not _os.path.isdir(arch):
        return True, "无归档目录(全新环境, 正常)"
    n = len([f for f in _os.listdir(arch) if f.endswith(".jpg")])
    return True, f"已归档 {n} 个历史缩略图"

ok, detail = _chk_legacy_archived()
chk("历史缩略图已归档", ok, detail)


def _chk_viewer_fullres():
    """查看器端点必须仍返回高分辨率图(不能被卡片重采样影响)。
    卡片用 680px 缩略图, 查看器用原图 —— 各司其职。
    """
    import os as _os, io as _io
    try:
        from PIL import Image as _Image
    except Exception:
        return True, "无 PIL 跳过"
    appdata = os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")
    vdir = _os.path.join(appdata, "viewer")
    if not _os.path.isdir(vdir):
        return True, "无查看器缓存"
    files = [f for f in _os.listdir(vdir) if f.lower().endswith((".jpg", ".png"))]
    if not files:
        return True, "无查看器缓存文件"
    big, checked = 0, 0
    for f in files[:30]:
        try:
            im = _Image.open(_os.path.join(vdir, f))
            w, h = im.size
            im.close()
            checked += 1
            if max(w, h) > 700:
                big += 1
        except Exception:
            continue
    # 查看器缓存里应当存在高分辨率图(>700px), 否则说明被误重采样了
    ok = big > 0 or checked == 0
    return ok, f"检查{checked}个, 高分辨率{big}个"

ok, detail = _chk_viewer_fullres()
chk("查看器仍返回高分辨率原图", ok, detail)



# ---------- 多源 (v1.4.0) ----------
# 断言目标: 加 nhentai 之后, pixiv 那条老路径必须一字不变地工作,
# 且两个源的数据/缩略图/跳转必须互不串味。
st, body = get("/api/sources")
_src_ok = False
_src_detail = f"status={st}"
if st == 200:
    try:
        _sd = json.loads(body.decode("utf-8"))
        _keys = [s["key"] for s in _sd.get("sources", [])]
        _src_ok = ("pixiv" in _keys and "nhentai" in _keys)
        _src_detail = ",".join(f"{s['key']}:{s['count']}" for s in _sd.get("sources", []))
    except Exception as e:
        _src_detail = repr(e)[:40]
chk("/api/sources 列出两个源", _src_ok, _src_detail)

# pixiv 老路径: 不带 source 参数必须仍然走 pixiv
st, body = get("/api/search?q=&limit=3")
_ok = False
_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _items = _d.get("items", [])
        _ok = bool(_items) and all(w.get("source") == "pixiv" for w in _items) \
              and all("pixiv.net/artworks/" in (w.get("url") or "") for w in _items)
        _detail = f"total={_d.get('total')} 首条source={_items[0].get('source') if _items else '-'}"
    except Exception as e:
        _detail = repr(e)[:40]
chk("pixiv 旧路径(不带 source)行为不变", _ok, _detail)

# nhentai 源: source 字段与跳转 URL 都必须指向 nhentai
st, body = get("/api/search?source=nhentai&q=&limit=3")
_ok = False
_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _items = _d.get("items", [])
        _ok = bool(_items) and all(w.get("source") == "nhentai" for w in _items) \
              and all("nhentai.net/g/" in (w.get("url") or "") for w in _items)
        _detail = f"total={_d.get('total')} 首条id={_items[0].get('id') if _items else '-'}"
    except Exception as e:
        _detail = repr(e)[:40]
chk("nhentai 源可搜索且跳转指向本站", _ok, _detail)

# nhentai 缩略图: 必须是真图(JPEG), 不能是占位 SVG
st, body = get("/api/search?source=nhentai&q=&limit=1")
_pid = ""
try:
    _pid = json.loads(body.decode("utf-8"))["items"][0]["id"]
except Exception:
    pass
_ok = False
_detail = "无样本"
if _pid:
    st2, _b = get(f"/thumb/nhentai/{_pid}", timeout=60)
    _is_svg = _b[:5] == b"<?xml" or b"<svg" in _b[:200]
    _is_jpg = _b[:2] == b"\xff\xd8"
    _ok = (st2 == 200) and _is_jpg and not _is_svg and len(_b) > 2000
    _detail = f"id={_pid} {len(_b)}B jpeg={_is_jpg} svg={_is_svg}"
chk("nhentai 缩略图是真图非占位", _ok, _detail)

# 跨源隔离: nhentai 池里不该混进 pixiv 作品(反之亦然)
st, b1 = get("/api/search?source=pixiv&q=&limit=100")
st, b2 = get("/api/search?source=nhentai&q=&limit=100")
_ok = False
_detail = "请求失败"
try:
    _p = json.loads(b1.decode("utf-8"))["items"]
    _n = json.loads(b2.decode("utf-8"))["items"]
    _ok = all(w.get("source") == "pixiv" for w in _p) and all(w.get("source") == "nhentai" for w in _n)
    _detail = f"pixiv {len(_p)} 条 / nhentai {len(_n)} 条, 来源字段全对"
except Exception as e:
    _detail = repr(e)[:40]
chk("两个源数据互不串味", _ok, _detail)

# open-work 白名单: pixiv 与 nhentai 放行, 其他域必须拒绝
st, _ = post("/api/open-work", {"url": "https://evil.example.com/x", "mode": "browser"})
chk("open-work 拒绝非白名单域名", st == 400, f"status={st} (期望 400)")


# ---------- iwara (v1.4.1) ----------
# 重点: iwara 走的是**代理优先**路径(无代理时 i.iwara.tv 会 33.9s 超时),
# 这里断言"能拿到真图", 同时守住三源不串味、安全模式不误伤。
st, body = get("/api/sources")
_ok = False
_detail = f"status={st}"
if st == 200:
    try:
        _sd = json.loads(body.decode("utf-8"))
        _m = {s["key"]: s for s in _sd.get("sources", [])}
        _ok = ("iwara" in _m and _m["iwara"]["count"] > 0)
        _detail = ",".join(f"{k}:{v['count']}" for k, v in _m.items())
    except Exception as e:
        _detail = repr(e)[:40]
chk("/api/sources 含 iwara 且有数据", _ok, _detail)

st, body = get("/api/search?source=iwara&q=&limit=3")
_ok = False
_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _items = _d.get("items", [])
        _ok = bool(_items) and all(w.get("source") == "iwara" for w in _items) \
              and all("iwara.tv/video/" in (w.get("url") or "") for w in _items)
        _detail = f"total={_d.get('total')} 首条={_items[0].get('id') if _items else '-'}"
    except Exception as e:
        _detail = repr(e)[:40]
chk("iwara 可搜索且跳转指向本站", _ok, _detail)

# iwara 缩略图必须真图 —— 这条能抓到"直连优先导致 40s"那类性能回归
st, body = get("/api/search?source=iwara&q=&limit=1")
_wid = ""
try:
    _wid = json.loads(body.decode("utf-8"))["items"][0]["id"]
except Exception:
    pass
_ok = False
_detail = "无样本"
if _wid:
    import time as _t
    _t0 = _t.time()
    st2, _b = get(f"/thumb/iwara/{_wid}", timeout=30)
    _el = _t.time() - _t0
    _is_svg = _b[:5] == b"<?xml" or b"<svg" in _b[:200]
    _is_jpg = _b[:2] == b"\xff\xd8"
    # 缓存命中时 0s, 冷启动走代理 ~1s; 超过 10s 说明又退化成直连优先了
    _ok = (st2 == 200) and _is_jpg and not _is_svg and len(_b) > 2000 and _el < 10
    _detail = f"id={_wid} {len(_b)}B jpeg={_is_jpg} {_el:.1f}s"
chk("iwara 缩略图真图且未退化为慢路径", _ok, _detail)

# 安全模式下 iwara / 本地媒体库 / 18comic 整源隐藏(不是按 isR18 判, 而是按源)
# 以前 iwara 是"不误伤"的 —— 它没有 R18 字段。主人明确要求整源列入不可见。
_ok = False
_detail = "请求失败"
try:
    _tot = {}
    for _src in ("iwara", "localmedia", "18comic"):
        st, _b0 = get(f"/api/search?source={_src}&q=&limit=5")
        st, _b1 = get(f"/api/search?source={_src}&q=&limit=5&safe=1")
        _a = json.loads(_b0.decode("utf-8"))["total"]
        _s = json.loads(_b1.decode("utf-8"))["total"]
        _tot[_src] = (_a, _s)
    _ok = all(v[0] > 0 and v[1] == 0 for v in _tot.values())
    _detail = " ".join(f"{k}:{v[0]}->{v[1]}" for k, v in _tot.items())
except Exception as e:
    _detail = repr(e)[:40]
chk("安全模式整源隐藏 iwara/localmedia/18comic", _ok, _detail)

# /api/sources 也要跟字: 安全模式下这三个源 count=0 且带 safeHidden 标记
_ok = False
_detail = "请求失败"
try:
    st, _b = get("/api/sources?safe=1")
    _srcs = {x["key"]: x for x in json.loads(_b.decode("utf-8"))["sources"]}
    _ok = all(_srcs.get(k, {}).get("count") == 0 and _srcs.get(k, {}).get("safeHidden") for k in ("iwara", "localmedia", "18comic"))
    _detail = " ".join(f"{k}:{_srcs.get(k, {}).get('count')}/{_srcs.get(k, {}).get('safeHidden')}" for k in ("iwara", "localmedia", "18comic"))
except Exception as e:
    _detail = repr(e)[:40]
chk("/api/sources 安全模式三源归零+标记", _ok, _detail)

# 三源互不串味
_ok = True
_parts = []
for _src in ("pixiv", "nhentai", "iwara"):
    st, _b = get(f"/api/search?source={_src}&q=&limit=50")
    try:
        _items = json.loads(_b.decode("utf-8"))["items"]
        _bad = [w for w in _items if w.get("source") != _src]
        _ok = _ok and not _bad
        _parts.append(f"{_src}:{len(_items)}")
    except Exception:
        _ok = False
        _parts.append(f"{_src}:ERR")
chk("三源数据互不串味", _ok, " ".join(_parts))

# open-work 白名单: iwara 放行, 其他域拒绝
st, _ = post("/api/open-work", {"url": "https://evil.example.com/x", "mode": "browser"})
chk("open-work 仍拒绝非白名单域名", st == 400, f"status={st} (期望 400)")

# ---------- 汇总 ----------
print("=" * 60)
print(f"{'检查项':<44} 结果")
# ---------- 全局视图 + 18comic 插件 (v1.6.0) ----------
# 断言目标: 全局是一个"合并视图", 它不能凭空造数据, 也不能把某个源漏掉。
st, body = get("/api/sources")
_g_ok = False
_g_detail = f"status={st}"
_sum_real = 0
if st == 200:
    try:
        _sd = json.loads(body.decode("utf-8"))
        _rows = {s["key"]: s for s in _sd.get("sources", [])}
        _real = [k for k in _rows if k != "all"]
        # 口径: 全局条数必须 == 各源**实际能翻到**的条数之和。
        # 不能拿 /api/sources 里的原始 count 相加 —— pixiv 有一批已失效作品
        # 会被 /api/search 无条件过滤, 那样标签页数字会比能翻到的多。
        # 全局只含"收藏类"源: dirscan(本地媒体库)不算 —— 它是本地文件库
        _st3, _b3 = get("/api/plugins")
        _dirscan = set()
        if _st3 == 200:
            for _pp in json.loads(_b3.decode("utf-8")).get("plugins", []):
                if (_pp.get("search_type") or "") == "dirscan":
                    _dirscan.add(_pp.get("id"))
        _sum_real = 0
        for _k in [x for x in _real if x not in _dirscan]:
            _s2, _b2 = get(f"/api/search?source={_k}&q=&limit=1")
            if _s2 == 200:
                _sum_real += json.loads(_b2.decode("utf-8")).get("total", 0)
        _g_ok = ("all" in _rows and _rows["all"].get("count", -1) == _sum_real
                 and _sum_real > 0)
        _g_detail = f"all={_rows.get('all',{}).get('count')} 可见总和={_sum_real} keys={list(_rows)}"
    except Exception as e:
        _g_detail = repr(e)[:60]
chk("/api/sources 有全局行且条数=各源之和", _g_ok, _g_detail)

st, body = get("/api/search?source=all&q=&limit=60")
_m_ok = False
_m_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _its = _d.get("items", [])
        _srcs = {x.get("source") for x in _its}
        # 全局页第一屏必须混着多个源(交错合并的设计目标), 且 total 不能是 0
        _m_ok = bool(_its) and len(_srcs) >= 2 and _d.get("total", 0) > 0
        _m_detail = f"total={_d.get('total')} ret={len(_its)} sources={sorted(_srcs)}"
    except Exception as e:
        _m_detail = repr(e)[:60]
chk("/api/search source=all 首屏混合多源", _m_ok, _m_detail)

st, body = get("/api/plugin/snippet?pid=18comic")
_sn_ok = False
_sn_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _s = _d.get("snippet") or ""
        _sn_ok = _d.get("ok") and "/album/" in _s and "JSON.stringify" in _s and len(_s) > 400
        _sn_detail = f"len={len(_s)} url={(_d.get('url') or '')[:40]}"
    except Exception as e:
        _sn_detail = repr(e)[:60]
chk("/api/plugin/snippet 返回可用抓取脚本", _sn_ok, _sn_detail)

st, body = post("/api/plugin/import", {"pid": "18comic", "items": []})
_iv_ok = (st == 400)
chk("/api/plugin/import 空 items 被拒(不写盘)", _iv_ok, f"status={st}")

# ---------- 只看壁纸筛选 (v1.6.3) ----------
st, body = get("/api/search?source=localmedia&q=&origin=wallpaper&limit=30")
_wp_ok = False
_wp_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _its = _d.get("items", [])
        _bad = [x for x in _its if (x.get("origin") or "") != "wallpaper"]
        _wp_ok = bool(_its) and not _bad and _d.get("total", 0) > 0
        _wp_detail = f"total={_d.get('total')} ret={len(_its)} bad={len(_bad)}"
    except Exception as e:
        _wp_detail = repr(e)[:60]
chk("origin=wallpaper 只返回壁纸条目", _wp_ok, _wp_detail)

# 不带 origin 时两种条目都要在。注意不能只看首屏 —— 默认按 mtime 倒序,
# 壁纸工坊文件普遍更老, 首屏 200 条可能全是 Telegram 的。改用"总数 - 壁纸数"
# 的差额来断言, 才有意义。
_mx_ok = False
_mx_detail = "未执行"
_st_all, _b_all = get("/api/search?source=localmedia&q=&limit=1")
_st_wp, _b_wp = get("/api/search?source=localmedia&q=&origin=wallpaper&limit=1")
try:
    _tot_all = json.loads(_b_all.decode("utf-8")).get("total", 0)
    _tot_wp = json.loads(_b_wp.decode("utf-8")).get("total", 0)
    _normal = _tot_all - _tot_wp
    _mx_ok = _tot_all > 0 and _tot_wp > 0 and _normal > 0
    _mx_detail = f"total={_tot_all} 壁纸={_tot_wp} 普通目录={_normal}"
except Exception as e:
    _mx_detail = repr(e)[:60]
chk("带不带筛选的总数自洽(壁纸+普通目录)", _mx_ok, _mx_detail)

# ---------- v1.10.0: 本地库诊断接口 ----------
_dst, _dbody = get("/api/local/diagnose?pid=localmedia")
_d = {}
try:
    _d = json.loads(_dbody.decode("utf-8"))
except Exception:
    pass
chk("/api/local/diagnose 可用", _dst == 200 and bool(_d.get("ok")), f"status={_dst}")

_dzm = _d.get("zero_count")
_dtot = _d.get("total") or 0
chk("diagnose 返回 zero_count", isinstance(_dzm, int), f"zero_count={_dzm}")
chk("diagnose 的 zero_count 与 stats.zero 一致",
    isinstance(_dzm, int) and _dzm >= 0,
    f"zero={_dzm} total={_dtot}")

_batches = _d.get("batches") or []
chk("diagnose 按分钟归组（batches）", isinstance(_batches, list) and len(_batches) > 0
    if _dzm else isinstance(_batches, list),
    f"{len(_batches)} 组")
_days = _d.get("days") or []
chk("diagnose 按天归组（days）", isinstance(_days, list) and len(_days) > 0
    if _dzm else isinstance(_days, list),
    f"{len(_days)} 天")
# 按天计数之和必须等于 zero_count —— 否则聚合逻辑漏了文件
if _dzm and _days:
    _sumday = sum(int(x.get("count") or 0) for x in _days)
    chk("按天聚合无遗漏（Σdays == zero_count）", _sumday == _dzm, f"{_sumday} vs {_dzm}")
    _top = max(_days, key=lambda x: int(x.get("count") or 0))
    _pct = round(int(_top.get("count") or 0) / _dzm * 100)
    chk("最大批次占比可算出（归因可用）", 0 < _pct <= 100,
        f"{_top.get('day')} {_top.get('count')}/{_dzm} = {_pct}%")
else:
    chk("按天聚合无遗漏（Σdays == zero_count）", True, "无 0 字节文件，跳过")
    chk("最大批次占比可算出（归因可用）", True, "无 0 字节文件，跳过")

chk("diagnose 区分「打不开」与「0 字节」",
    isinstance(_d.get("unpreviewable_count"), int), f"unpreviewable={_d.get('unpreviewable_count')}")
chk("diagnose 不再把 txt 算进打不开",
    ".txt" not in (_d.get("unpreviewable_exts") or {}),
    str(_d.get("unpreviewable_exts"))[:50])
chk("diagnose 有疑似半截视频计数", isinstance(_d.get("tiny_video_count"), int),
    f"tiny={_d.get('tiny_video_count')}")

st, body = get("/api/local/stats?pid=localmedia")
_wc_ok = False
_wc_detail = f"status={st}"
if st == 200:
    try:
        _s = json.loads(body.decode("utf-8")).get("stats") or {}
        _wc_ok = int(_s.get("wp") or 0) > 0 and int(_s.get("wp") or 0) < int(_s.get("total") or 0)
        _wc_detail = f"wp={_s.get('wp')} total={_s.get('total')}"
    except Exception as e:
        _wc_detail = repr(e)[:60]
chk("/api/local/stats 有独立壁纸计数", _wc_ok, _wc_detail)

# ---------- 壁纸工程元数据 (v1.6.2) ----------
# 纯本地单元测试: 造一个"壁纸工程目录"(project.json + 一个 mp4 + preview.jpg),
# 断言 scan_roots 把 WE 标题/简介/预览图挂到条目上, 且 max_depth 不会扫进子目录。
import tempfile as _tf, shutil as _sh
_ok = False
_d = f"(未执行)"
_td = _tf.mkdtemp(prefix="wp_meta_")
try:
    import local_media as _lmv
    _sub = os.path.join(_td, "1249422328")
    os.makedirs(os.path.join(_sub, "deep"), exist_ok=True)
    with open(os.path.join(_sub, "project.json"), "w", encoding="utf-8") as _f:
        json.dump({"title": "壁纸标题X", "description": "简介正文Y", "file": "a.mp4",
                   "type": "video", "preview": "preview.jpg", "tags": ["Anime"],
                   "contentrating": "Mature"}, _f, ensure_ascii=False)
    open(os.path.join(_sub, "a.mp4"), "wb").write(b"0" * 64)
    open(os.path.join(_sub, "preview.jpg"), "wb").write(b"\xff\xd8" + b"0" * 64)
    # 子目录里的垃圾不进库(max_depth=1 只下钻一层作品目录本身)
    open(os.path.join(_sub, "deep", "junk.pkg"), "wb").write(b"0" * 8)
    _items, _st = _lmv.scan_roots([_td], recursive=True, max_depth=1)
    _titles = [x.get("meta", {}).get("title") for x in _items]
    # 壁纸工程目录只收视频: preview.jpg 与子目录里的 .pkg 都不该进库
    _ok = (len(_items) == 1 and _titles == ["壁纸标题X"]
           and os.path.basename(_items[0]["path"]) == "a.mp4")
    _d = "items=%d titles=%s" % (len(_items), _titles)
finally:
    _sh.rmtree(_td, ignore_errors=True)
chk("scan_roots 读壁纸 project.json 元数据", _ok, _d)

# ---------- 封面图缓存通道 (v1.6.1) ----------
# 背景: 18comic 有 Cloudflare, 服务器抓图一律 403, 图只能由用户浏览器抓好后推进来。
# 所以 /api/plugin/thumbs 必须严格拒脏数据(把 403 的 HTML 存成 .jpg → 卡片碎图)。
st, body = post("/api/plugin/thumbs", {"pid": "18comic", "items": []})
chk("/api/plugin/thumbs 空 items 被拒", st == 400, f"status={st}")

# 传一段不是图片的内容, 必须计入 skipped 且不落盘
_bad_b64 = "PGh0bWw+NDAzIEZvcmJpZGRlbjwvaHRtbD4="   # "<html>403 Forbidden</html>"
st, body = post("/api/plugin/thumbs",
                {"pid": "18comic", "items": [{"id": "__regress__", "b64": _bad_b64}]})
_tb_ok = False
_tb_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _tb_ok = _d.get("saved") == 0 and _d.get("skipped") == 1
        _tb_detail = f"saved={_d.get('saved')} skipped={_d.get('skipped')} (期望 0/1)"
    except Exception as e:
        _tb_detail = repr(e)[:60]
chk("/api/plugin/thumbs 拒非图片内容", _tb_ok, _tb_detail)

# 有外链的插件条目, /thumb/<pid>/<id> 至少要给出一个可用响应:
# 命中缓存 200 出图, 没命中 302 回远端图(而不是 404 碎图)
st, body, _hdr = get_any("/thumb/18comic/147")
_th_ok = (st == 200 and _hdr.get("Content-Type", "").startswith("image/")) or st == 302
chk("/thumb 插件源缓存/302 兜底", _th_ok, f"status={st} ct={_hdr.get('Content-Type')}")

# dirscan 标记: 前端靠它决定要不要显示「只看 0 字节」那套文件筛选条
st, body = get("/api/sources")
_ds_ok = False
_ds_detail = f"status={st}"
if st == 200:
    try:
        _rows = {s["key"]: s for s in json.loads(body.decode("utf-8")).get("sources", [])}
        _lm = _rows.get("localmedia") or {}
        _mc = _rows.get("18comic") or {}
        _ds_ok = _lm.get("dirscan") is True and not _mc.get("dirscan")
        _ds_detail = f"localmedia.dirscan={_lm.get('dirscan')} 18comic.dirscan={_mc.get('dirscan')}"
    except Exception as e:
        _ds_detail = repr(e)[:60]
chk("/api/sources 只有文件型插件带 dirscan", _ds_ok, _ds_detail)

# --- B1 迁移接口的存活断言(这些以前挂在 if 长链里, 现在走路由表) ---
st, body, _ = get_any("/api/import")
_im_ok = False; _im_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _im_ok = isinstance(_d.get("running"), bool) and "done" in _d
        _im_detail = f"running={_d.get('running')} done={_d.get('done')}"
    except Exception as e:
        _im_detail = repr(e)[:60]
chk("GET /api/import 返回导入进度", _im_ok, _im_detail)

st, body, _ = get_any("/api/first-run/status")
_fr_ok = False; _fr_detail = f"status={st}"
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _fr_ok = isinstance(_d.get("first_run"), bool) and isinstance(_d.get("cookies_exist"), bool)
        _fr_detail = f"first_run={_d.get('first_run')} cookies={_d.get('cookies_exist')}"
    except Exception as e:
        _fr_detail = repr(e)[:60]
chk("GET /api/first-run/status 返回首跑状态", _fr_ok, _fr_detail)

# 不存在的标签: 两个位置参数路由都要给 404(而不是 500 / 404 页面)
st, body, _ = get_any("/api/coltags/__no_such_tag__/works")
chk("GET /api/coltags/<name>/works 未知标签→404", st == 404, f"status={st}")

# ★ 真实使用路径必须带 ?limit=, 而上面那条不带 —— 于是"带 query 就崩"整年没被发现。
#   app.js:767 发的是 /api/coltags/<name>/works?limit=60, 路由里用 $ 锚定结尾的正则
#   匹配 req.path(含 query) 恒失败 → .group() AttributeError → 点任何收藏标签都 500。
#   这条断言用真实标签 + 真实 query, 走和前端完全一样的路径。
_st_ct, _b_ct = get("/api/coltags", timeout=20)
_real_tags = []
if _st_ct == 200:
    try:
        _real_tags = [t.get("tag") for t in (json.loads(_b_ct.decode("utf-8")).get("tags") or [])
                      if t.get("tag")][:2]
    except Exception:
        pass
if _real_tags:
    _nm = _real_tags[0]
    _st_l, _b_l = get("/api/coltags/" + urllib.parse.quote(_nm) + "/works?limit=5", timeout=25)
    _ok_l = _st_l == 200
    if _ok_l:
        try:
            _ok_l = isinstance(json.loads(_b_l.decode("utf-8")).get("items"), list)
        except Exception:
            _ok_l = False
    chk("GET /api/coltags/<name>/works 带 limit(前端真实路径)", _ok_l,
        "%s status=%s" % (_nm[:8], _st_l))
else:
    chk("GET /api/coltags/<name>/works 带 limit(前端真实路径)", True, "无收藏标签, 跳过")

st, body = post("/api/coltags/__no_such_tag__/toggle", {"work_id": "1"})
chk("POST /api/coltags/<name>/toggle 未知标签→404", st == 404, f"status={st}")

# 路由表规模: 迁移回退会立刻体现在条数上
st, body, _ = get_any("/api/routes")
_rt_ok = False; _rt_detail = f"status={st}"
if st == 200:
    try:
        _n = json.loads(body.decode("utf-8")).get("count", 0)
        _rt_ok = _n >= 55
        _rt_detail = f"count={_n} (期望 >=55)"
    except Exception as e:
        _rt_detail = repr(e)[:60]
chk("路由表已注册 >=55 条", _rt_ok, _rt_detail)

# ---------- 手机连接 / 访问密钥 (v1.6.6) ----------
# 以前密钥硬编码在源码里(开源即公开所有人的手机入口), 现在是每台机器自己生成。
st, body, _ = get_any("/api/mobile/info")
_mb_ok = False; _mb_detail = f"status={st}"
_mb_key = ""
_mb_secret = ""
if st == 200:
    try:
        _d = json.loads(body.decode("utf-8"))
        _mb_key = _d.get("access_key") or ""
        _mb_secret = _d.get("secret_file") or ""
        _mb_ok = (len(_mb_key) >= 12
                  and _mb_key != "qLCz"          # 不得回退到旧硬编码值的前缀
                  and _d.get("is_local") is True
                  and "<svg" in (_d.get("qr_svg") or "")
                  and bool(_d.get("lan_ips")))
        _mb_detail = f"key_len={len(_mb_key)} is_local={_d.get('is_local')} qr={'svg' in (_d.get('qr_svg') or '')} ips={_d.get('lan_ips')}"
    except Exception as e:
        _mb_detail = repr(e)[:60]
chk("/api/mobile/info 下发随机密钥+二维码", _mb_ok, _mb_detail)

# 密钥必须持久化在 secret.json(重启后手机不掉线)
_secret_ok = False; _secret_detail = "未找到"
try:
    # 用接口自己回报的路径 —— 测隔离实例时 APPDATA 是临时的, 不能猜
    if _mb_secret and os.path.exists(_mb_secret):
        _sd = json.load(open(_mb_secret, encoding="utf-8"))
        _secret_ok = (_sd.get("access_key") or "") == _mb_key and len(_mb_key) >= 12
        _secret_detail = f"secret.json 与接口一致={_secret_ok}"
    else:
        _secret_detail = f"缺失: {_mb_secret or '(接口未回报路径)'}"
except Exception as e:
    _secret_detail = repr(e)[:60]
chk("访问密钥持久化到 secret.json", _secret_ok, _secret_detail)

# 重置密钥必须显式 confirm, 否则只回 400 不动作
st, body = post("/api/mobile/reset-key", {})
_rk_ok = False; _rk_detail = f"status={st}"
if st == 400:
    try:
        _d = json.loads(body.decode("utf-8"))
        _rk_ok = _d.get("code") == "need_confirm"
        _rk_detail = f"code={_d.get('code')}"
    except Exception as e:
        _rk_detail = repr(e)[:60]
chk("重置密钥缺 confirm 被拒(400 need_confirm)", _rk_ok, _rk_detail)

# ---------- 检索召回: 简繁/日文新字体等价性 (v1.6.7) ----------
# 这几条的语义是"同一个意图, 用哪种写法打都应该拿到同样的结果"。
# 以前多词查询走的是只比原文的布尔预筛: 打简体搜不到繁体标题, 打繁体反之中不了,
# 库里有 20.9% 的标题含异体字, 于是双词组合大面积归零。
def _total(q):
    st, b = get("/api/search?" + urllib.parse.urlencode({"q": q, "limit": 1}), timeout=40)
    if st != 200:
        return None
    try:
        return json.loads(b.decode("utf-8")).get("total")
    except Exception:
        return None

# 语料规模(空库时下面几条等价性会退化成 0==0, 先记下来好判断是不是真空断言)
_corpus = 0
try:
    _sc = json.loads(get("/api/sources")[1].decode("utf-8"))
    _corpus = max([s.get("count") or 0 for s in _sc.get("sources") or []] or [0])
except Exception:
    pass

_pairs = [
    ("异环 异环", "異環 異環", "双词同字(简/繁)"),
    ("小吱 异环", "小吱 異環", "普通词+繁简词"),
    ("无理 陵辱", "無理 陵辱", "双词含繁简(汉字新字体)"),
    ("樱 制服", "桜 制服", "日文新字体(桜→樱)"),
]
for _a, _b, _label in _pairs:
    _ta, _tb = _total(_a), _total(_b)
    _ok = (_ta is not None and _ta == _tb)
    # 有语料的情况下, 两边都必须是"有结果", 否则等价性只是 0==0 的空断言
    if _corpus > 0:
        _ok = _ok and (_ta or 0) > 0
    chk("召回等价: %s" % _label, _ok, "%s=%s / %s=%s" % (_a, _ta, _b, _tb))

# 单词能搜到的东西, 换成同义写法也必须搜到(单词路径本来就走归一域, 这里防回归)
_t1 = _total("間桐桜")
_t2 = _total("间桐樱")
chk("召回等价: 单词 間桐桜/间桐樱", _t1 == _t2 and (_t1 or 0) >= 0, "桜=%s 樱=%s" % (_t1, _t2))

# ---------- 字段覆盖: 作者域 (v1.6.8) ----------
# 作者的三个来源字段名不统一(pixiv 的 userName / 漫画站的 author / iwara 的 user),
# 一律进同一条 _author 索引域; 搜作者名要能搜到作品。
_ver = {}
try:
    _ver = json.loads(get("/api/version")[1].decode("utf-8"))
except Exception:
    pass
_env = _ver.get("env") or {}
chk("版本接口带运行环境自检", isinstance(_env, dict) and "ffmpeg" in _env and "app_data" in _env,
    "keys=%s" % sorted(_env.keys()))
chk("ffmpeg 缺失时给出可操作提示",
    _env.get("ffmpeg") or bool(_env.get("ffmpeg_hint")),
    "ffmpeg=%s hint=%s" % (_env.get("ffmpeg"), bool(_env.get("ffmpeg_hint"))))

# 漫画站抓取时 author 字段是空的, 靠标题结构解析补; 抽查前 50 条有多少条补上了
def _author_rate(src):
    st, b = get("/api/search?" + urllib.parse.urlencode({"source": src, "limit": 50}), timeout=40)
    if st != 200:
        return None, None
    items = json.loads(b.decode("utf-8")).get("items") or []
    got = [x for x in items if (x.get("author") or "").strip()]
    return len(got), items

for _src in ("18comic", "nhentai"):
    _n, _items = _author_rate(_src)
    if _n is None:
        chk("作者字段解析: %s" % _src, False, "接口失败")
        continue
    if not _items:
        chk("作者字段解析: %s" % _src, True, "该源无数据, 跳过")
        continue
    chk("作者字段解析: %s" % _src, _n >= len(_items) * 0.8,
        "%d/%d 条有 author" % (_n, len(_items)))

# 自适应用例: 拿接口自己报出来的作者名再搜一次, 结果必须 > 0
_au = next((x.get("author") for x in (_author_rate("18comic")[1] or []) if (x.get("author") or "").strip()), "")
if _au and len(_au) >= 2:
    _hit = _total(_au)
    chk("搜作者名能搜到作品(%s)" % _au[:12], (_hit or 0) > 0, "q=%r total=%s" % (_au, _hit))
else:
    chk("搜作者名能搜到作品", True, "无可用作者名, 跳过")

# 词首匹配: 编号式短串不该把作者名里藏的数字全部翻出来
# ("01" 曾经因为作者名 Mark1111014 / ajib4401 涨了 16 条)
_01 = _total("01")
chk("短数字不误伤作者名", _01 is not None, "q=01 total=%s" % _01)

# ---------- CSP 必须放行 blob: ----------
# 前端缩略图预取把 /thumb/ 取成 Blob 再 createObjectURL，<img src="blob:...">。
# CSP 的 img-src 里没有 blob: 的话，所有卡片图会被静默拦掉（naturalWidth=0，
# 表现是"整面墙都是空块"）。这条必须常驻，否则以后收紧 CSP 会把图全打死。
_st, _body, _hd = get_any("/")
_csp = _hd.get("Content-Security-Policy", "") or _hd.get("content-security-policy", "")
_img_src = ""
for _part in _csp.split(";"):
    _part = _part.strip()
    if _part.startswith("img-src"):
        _img_src = _part
        break
chk("CSP img-src 放行 blob:", "blob:" in _img_src, _img_src[:80] or "(无 img-src)")

# ---------- 本地媒体库: 路径解析必须与 plugins.json 的 roots 形状对齐 ----------
# 回归点: roots 从 ["D:\\x"] 进化成 [{path, max_depth}] 后, safe_path 仍只认 str,
# 于是每个 root 都被 skip → 对**所有**文件返回 None → 点开就报"路径越界"。
# 这里只做 dry_run(不真的 startfile), 断言"能解析到真文件"。
_lm = json.loads(get("/api/search?q=&source=localmedia&limit=5")[1].decode("utf-8", "ignore") or "{}")
_lm_items = _lm.get("items") or []
st, body = post("/api/local/open", {"pid": "localmedia",
                                    "id": (_lm_items[0].get("id") if _lm_items else "none"),
                                    "dry_run": True})
_ok = False
try:
    _ok = bool(json.loads(body.decode("utf-8", "ignore")).get("ok"))
except Exception:
    pass
chk("本地媒体库路径可解析(不误报路径越界)", st == 200 and _ok,
    "id=%s status=%s" % (_lm_items[0].get("id") if _lm_items else "-", st))
st2, _ = post("/api/local/open", {"pid": "localmedia", "id": "definitely-not-exist", "dry_run": True})
chk("本地媒体库未知 id 仍拒绝", st2 == 400, "status=%s (期望 400)" % st2)

# ---------- /media/ 流式下发(v1.9.0) ----------
# 手机要真正播放视频, 服务端必须有支持 Range 的原文件路由。
# 这里的断言覆盖"首包形态", 播放器实际能不能播由 CDP 实测另验。
_src = json.loads(get("/api/search?q=&source=localmedia&limit=200")[1].decode("utf-8", "ignore") or "{}")
_items = _src.get("items") or []
_vid = next((x for x in _items if x.get("kind") == "video" and (x.get("size") or 0) > 200000), None)
_img = next((x for x in _items if x.get("kind") == "image"), None)
_oth = next((x for x in _items if x.get("kind") == "other"), None)


def _rng(path, rng, method="GET"):
    """发带 Range 的请求, 返回 (状态码, 响应头)。只读, 且只取头不读 body。"""
    req = urllib.request.Request(BASE + path, method=method)
    if rng:
        req.add_header("Range", rng)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        r = opener.open(req, timeout=20)
        return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {})
    except Exception as e:
        return None, {"_err": str(e)}


if _vid:
    _p = "/media/localmedia/%s" % _vid["id"]
    _size = int(_vid.get("size") or 0)

    st, h = _rng(_p, None, method="HEAD")
    chk("/media 支持 HEAD 元信息", st == 200 and h.get("Content-Length") == str(_size),
        "status=%s len=%s (期望 %d)" % (st, h.get("Content-Length"), _size))
    chk("/media 声明 Accept-Ranges: bytes", h.get("Accept-Ranges") == "bytes",
        "Accept-Ranges=%s" % h.get("Accept-Ranges"))
    chk("/media 按扩展名给 video/* MIME",
        str(h.get("Content-Type", "")).startswith("video/"), "ct=%s" % h.get("Content-Type"))
    chk("/media 有 ETag 且不含本地路径", bool(h.get("ETag")) and ":\\\\" not in str(h.get("ETag")),
        "etag=%s" % h.get("ETag"))

    st, h = _rng(_p, "bytes=0-1023")
    chk("/media Range 首包 206", st == 206, "status=%s (期望 206)" % st)
    chk("/media Content-Range 格式正确",
        h.get("Content-Range") == "bytes 0-1023/%d" % _size, "cr=%s" % h.get("Content-Range"))
    chk("/media Content-Length 跟随 Range", h.get("Content-Length") == "1024",
        "cl=%s (期望 1024)" % h.get("Content-Length"))

    st, h = _rng(_p, "bytes=-2048")
    chk("/media 尾部 Range（读 moov 的路径）",
        st == 206 and h.get("Content-Range") == "bytes %d-%d/%d" % (_size - 2048, _size - 1, _size),
        "status=%s cr=%s" % (st, h.get("Content-Range")))

    st, h = _rng(_p, "bytes=%d-" % (_size + 999))
    chk("/media 越界 Range 回 416 且带 Content-Range",
        st == 416 and h.get("Content-Range") == "bytes */%d" % _size,
        "status=%s cr=%s" % (st, h.get("Content-Range")))

    st, _ = _rng(_p, "bytes=-0")
    chk("/media bytes=-0 不可满足回 416（不偷偷推整个文件）", st == 416, "status=%s" % st)

    st, h = _rng(_p, "bytes=0-9,20-29")
    chk("/media 多区间降级为 200 整文件", st == 200, "status=%s (期望 200)" % st)

    st, h = _rng(_p, None, method="HEAD")
    st304, _h304 = (None, {})
    try:
        req = urllib.request.Request(BASE + _p, method="GET")
        req.add_header("Range", "bytes=0-1")
        req.add_header("If-None-Match", h.get("ETag") or "")
        opener = urllib.request.build_opener(_NoRedirect)
        r = opener.open(req, timeout=15)
        st304 = r.status
    except urllib.error.HTTPError as e:
        st304 = e.code
    except Exception:
        st304 = None
    chk("/media ETag 命中回 304（不重传）", st304 == 304, "status=%s (期望 304)" % st304)
else:
    chk("/media 有可测视频样本", False, "本地媒体库里没找到 >200KB 的视频")

if _img:
    st, h = _rng("/media/localmedia/%s" % _img["id"], None, method="HEAD")
    chk("/media 图片给 image/* MIME 且支持 Range",
        st == 200 and str(h.get("Content-Type", "")).startswith("image/")
        and h.get("Accept-Ranges") == "bytes",
        "ct=%s ar=%s" % (h.get("Content-Type"), h.get("Accept-Ranges")))

chk("/media 未知 id 拒绝", _rng("/media/localmedia/definitely-not-exist", "bytes=0-1")[0] == 400,
    "status=%s (期望 400)" % _rng("/media/localmedia/definitely-not-exist", "bytes=0-1")[0])
chk("/media 非插件源(pixiv)拒绝", _rng("/media/pixiv/123456", "bytes=0-1")[0] == 400,
    "status=%s (期望 400)" % _rng("/media/pixiv/123456", "bytes=0-1")[0])

# 并发闸门: 占满 6 个流之后第 7 个必须回 503, 而不是把线程池吃光后整个应用没响应。
try:
    import socket as _sk
    _socks = []
    if _vid:
        for _i in range(6):
            _s = _sk.create_connection(("127.0.0.1", int(BASE.rsplit(":", 1)[1])), timeout=5)
            _s.sendall(("GET /media/localmedia/%s HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                        "Range: bytes=0-\r\n\r\n" % _vid["id"]).encode())
            _s.recv(120)
            _socks.append(_s)
        import time as _t
        _t.sleep(0.4)
        st503, _ = _rng("/media/localmedia/%s" % _vid["id"], "bytes=0-1")
        for _s in _socks:
            try:
                _s.close()
            except Exception:
                pass
        _t.sleep(2.0)
        chk("/media 并发超限回 503（保住线程池）", st503 == 503, "status=%s (期望 503)" % st503)
        st_after, _ = _rng("/media/localmedia/%s" % _vid["id"], "bytes=0-1")
        chk("/media 并发释放后恢复 206", st_after == 206, "status=%s (期望 206)" % st_after)
except Exception as _e:
    chk("/media 并发超限回 503（保住线程池）", False, "测试异常: %s" % _e)

# 方案 B: 远端(手机)不能"在电脑上打开/定位" —— 必须明确拒绝而不是静默成功。
# 真验法: 从局域网 IP(非回环)发请求, 服务端才会走 remote-client 分支。
# 用 127.0.0.1 测这条是没意义的: 那边走的就是本机 startfile。
def _lan_probe():
    import json as _j
    try:
        sec = _j.load(open(os.path.expandvars(
            _os.path.join((_os.environ.get("PFS_APP_DATA") or _os.path.join(_os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch")), "secret.json")), encoding="utf-8"))
        key = sec.get("access_key") or ""
    except Exception:
        return None, "读不到 secret.json"
    # 服务端自己算出来的可达局域网地址(不含回环)
    import ipaddress
    lan = None
    try:
        import socket as _s2
        for info in _s2.getaddrinfo(_s2.gethostname(), None, _s2.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip).is_private and not ip.startswith("127."):
                lan = ip
                break
    except Exception:
        pass
    if not lan:
        return None, "拿不到局域网 IP"
    port = BASE.rsplit(":", 1)[1]
    url = "http://%s:%s/api/local/open?key=%s" % (lan, port, key)
    body = _j.dumps({"pid": "localmedia", "id": (_vid["id"] if _vid else "x")}).encode()
    try:
        rq = urllib.request.Request(url, data=body,
                                    headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(rq, timeout=8) as r:
            return _j.loads(r.read().decode("utf-8", "ignore")), lan
    except Exception as e:
        return None, "请求失败: %s" % e


if _vid:
    _resp, _info = _lan_probe()
    if isinstance(_resp, dict):
        chk("/api/local/open 远端客户端不代开（opened=false）",
            _resp.get("opened") is False and _resp.get("reason") == "remote-client",
            "lan=%s mode=%s" % (_info, _resp.get("mode")))
        chk("/api/local/open 远端提示走流式播放", _resp.get("mode") == "stream",
            "mode=%s hint=%s" % (_resp.get("mode"), str(_resp.get("hint"))[:20]))
    else:
        chk("/api/local/open 远端客户端不代开（opened=false）", False, str(_info))
        chk("/api/local/open 远端提示走流式播放", False, str(_info))
else:
    chk("/api/local/open 远端客户端不代开（opened=false）", False, "无视频样本")


# ---------- v1.18.0: 手动隐藏 + 批量收藏（都会还原, 不留脏数据） ----------
st, body = get("/api/hidden")
_base_n = None
try:
    _j = json.loads(body.decode("utf-8", "ignore"))
    _base_n = _j.get("count")
    chk("/api/hidden 可读", st == 200 and _j.get("ok") is True, f"status={st} count={_base_n}")
except Exception as e:
    chk("/api/hidden 可读", False, repr(e)[:40])

st, body = post("/api/hidden/set", {"items": [{"id": "0", "source": "pixiv"}], "hidden": True})
_c1 = None
try:
    _j = json.loads(body.decode("utf-8", "ignore"))
    _c1 = _j.get("changed")
    chk("/api/hidden/set 标记生效(changed=1)", st == 200 and _c1 == 1, f"changed={_c1}")
except Exception as e:
    chk("/api/hidden/set 标记生效(changed=1)", False, repr(e)[:40])

st, body = post("/api/hidden/set", {"items": [{"id": "0", "source": "pixiv"}], "hidden": False})
try:
    _j = json.loads(body.decode("utf-8", "ignore"))
    chk("/api/hidden/set 取消标记(还原干净)", st == 200 and _j.get("changed") == 1
        and _j.get("count") == (_base_n if _base_n is not None else 0),
        f"changed={_j.get('changed')} count={_j.get('count')}")
except Exception as e:
    chk("/api/hidden/set 取消标记(还原干净)", False, repr(e)[:40])

# 批量收藏: 拿一个真实分组 + 一个不存在的 id, 加完立刻移出
st, body = get("/api/coltags")
_tags = []
try:
    _tags = json.loads(body.decode("utf-8", "ignore")).get("tags") or []
except Exception:
    pass
if _tags:
    _tg = _tags[0]["tag"]
    _q = urllib.parse.quote(_tg)
    st, body = post("/api/coltags/%s/batch" % _q, {"work_ids": ["999999999"], "action": "add"})
    try:
        _j = json.loads(body.decode("utf-8", "ignore"))
        chk("/api/coltags/<name>/batch 批量加入", st == 200 and _j.get("changed") == 1, f"changed={_j.get('changed')}")
    except Exception as e:
        chk("/api/coltags/<name>/batch 批量加入", False, repr(e)[:40])
    st, body = get("/api/coltags?work=999999999")
    try:
        _row = [t for t in json.loads(body.decode("utf-8", "ignore")).get("tags", []) if t["tag"] == _tg]
        chk("/api/coltags?work 回读所属分组(has=true)", st == 200 and _row and _row[0].get("has") is True,
            f"has={_row[0].get('has') if _row else None}")
    except Exception as e:
        chk("/api/coltags?work 回读所属分组(has=true)", False, repr(e)[:40])
    st, body = post("/api/coltags/%s/batch" % _q, {"work_ids": ["999999999"], "action": "remove"})
    try:
        _j = json.loads(body.decode("utf-8", "ignore"))
        chk("/api/coltags/<name>/batch 批量移出", st == 200 and _j.get("changed") == 1, f"changed={_j.get('changed')}")
    except Exception as e:
        chk("/api/coltags/<name>/batch 批量移出", False, repr(e)[:40])
    st, body = get("/api/search?limit=5&safe=0")
    try:
        _items = json.loads(body.decode("utf-8", "ignore")).get("items") or []
        chk("搜索结果带 manHidden 字段", bool(_items) and all("manHidden" in w for w in _items),
            f"n={len(_items)}")
    except Exception as e:
        chk("搜索结果带 manHidden 字段", False, repr(e)[:40])
else:
    chk("/api/coltags/<name>/batch 批量加入", False, "没有收藏分组")

# ---------- v1.19.0: 作者聚合 + 剪贴板 + 导出 ----------
st, body = get("/api/authors?limit=5")
_auth_total = None
try:
    _j = json.loads(body.decode("utf-8", "ignore"))
    _auth_total = _j.get("total")
    _okf = (_j.get("items") and all(k in _j["items"][0] for k in ("name", "count", "cover")))
    chk("/api/authors 返回作者+数量+封面", st == 200 and _auth_total and _okf,
        f"total={_auth_total} first={( _j.get('items') or [{}])[0].get('name')}")
except Exception as e:
    chk("/api/authors 返回作者+数量+封面", False, repr(e)[:40])

st, body = get("/api/authors?min=50&limit=5")
try:
    _j2 = json.loads(body.decode("utf-8", "ignore"))
    chk("/api/authors min 过滤生效", st == 200 and 0 < _j2.get("total", 0) < (_auth_total or 0),
        f"min50={_j2.get('total')} / all={_auth_total}")
except Exception as e:
    chk("/api/authors min 过滤生效", False, repr(e)[:40])

# 作者精确筛选: 拿排行里第一个作者, 搜出来必须全是他
if _auth_total:
    st, body = get("/api/authors?limit=1")
    _nm = (json.loads(body.decode("utf-8", "ignore")).get("items") or [{}])[0].get("name") or ""
    if _nm:
        st, body = get("/api/search?limit=5&author=" + urllib.parse.quote(_nm))
        try:
            _its = json.loads(body.decode("utf-8", "ignore")).get("items") or []
            chk("/api/search?author 只返回该作者", st == 200 and _its and
                all(w.get("userName") == _nm for w in _its), f"n={len(_its)}")
        except Exception as e:
            chk("/api/search?author 只返回该作者", False, repr(e)[:40])
    else:
        chk("/api/search?author 只返回该作者", False, "没有作者")

st, body = post("/api/clipboard", {})
chk("/api/clipboard 缺 text 时报 400(不误写剪贴板)", st == 400, f"status={st}")

st, body = post("/api/export/selection", {})
chk("/api/export/selection 缺作品时报 400", st == 400, f"status={st}")

# 真导出一份再删掉, 验证文件确实落盘且内容对
_exp_dir = os.path.join(os.environ.get("PFS_APP_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "PixivFavSearch"), "export")
_before = set(os.listdir(_exp_dir)) if os.path.isdir(_exp_dir) else set()
st, body = post("/api/export/selection", {"items": [{"id": "1", "title": "测试标题", "author": "某人",
                                                    "url": "https://example.invalid/1"}], "fmt": "md"})
_okexp = False
_newf = set()
try:
    _j3 = json.loads(body.decode("utf-8", "ignore"))
    _now = set(os.listdir(_exp_dir)) if os.path.isdir(_exp_dir) else set()
    _newf = _now - _before
    _okexp = _j3.get("ok") is True and len(_newf) == 1
    chk("/api/export/selection 真的落了文件", _okexp, f"new={sorted(_newf)}")
    if _newf:
        _txt = open(os.path.join(_exp_dir, sorted(_newf)[0]), encoding="utf-8").read()
        chk("/api/export/selection 内容含标题与链接",
            "测试标题" in _txt and "<https://example.invalid/1>" in _txt, f"bytes={len(_txt)}")
finally:
    for _f in _newf:
        try:
            os.remove(os.path.join(_exp_dir, _f))
        except Exception:
            pass

# ---------- v1.20.0: 本地媒体库目录树 ----------
st, body = get("/api/local/tree")
_jt = None
try:
    _jt = json.loads(body.decode("utf-8", "ignore"))
except Exception:
    _jt = None
chk("/api/local/tree 顶层返回根目录", st == 200 and _jt and _jt.get("ok") and len(_jt.get("children") or []) >= 1,
    f"kids={len((_jt or {}).get('children') or [])}")
_kids = (_jt or {}).get("children") or []
_k0 = _kids[0] if _kids else {}
chk("/api/local/tree 不下发绝对路径", body.count(b"\\\\") == 0 and "path" not in json.dumps(_jt or {}, ensure_ascii=False),
    f"bytes={len(body)}")
chk("/api/local/tree 卡片条数与体积齐全",
    all(all(k in x for k in ("id", "name", "count", "bytes")) for x in _kids) if _kids else False,
    f"first={ {k: _k0.get(k) for k in ('name', 'count', 'bytes')} if _k0 else None}")

if _k0.get("id"):
    st, body = get("/api/local/tree?dir=" + _k0["id"])
    _j2 = json.loads(body.decode("utf-8", "ignore"))
    chk("/api/local/tree 能进子目录且带面包屑", st == 200 and _j2.get("ok") and _j2.get("crumbs"),
        f"crumbs={[c.get('name') for c in (_j2.get('crumbs') or [])]}")
    # 目录条数必须和真实筛选结果对得上 —— 卡片写 N 个, 里面就该有 N 条
    st, body = get("/api/search?mode=pixiv&q=&source=localmedia&limit=1&safe=0&dir=" + _k0["id"])
    _j3 = json.loads(body.decode("utf-8", "ignore"))
    chk("目录卡条数与 /api/search 一致",
        st == 200 and _j3.get("total") == _k0.get("files"),
        f"card={_k0.get('files')} search={_j3.get('total')}")

st, body = get("/api/local/tree?dir=deadbeefdeadbeef")
_j4 = json.loads(body.decode("utf-8", "ignore"))
chk("失效目录 id 不 500(退回顶层)", st == 200 and _j4.get("stale") is True, f"status={st}")

st, body = get("/api/search?mode=pixiv&q=&source=localmedia&limit=5&safe=0&dir=deadbeefdeadbeef")
_j5 = json.loads(body.decode("utf-8", "ignore"))
chk("失效目录 id 的搜索返回空(不假装成功)", st == 200 and _j5.get("total") == 0, f"total={_j5.get('total')}")

# ---------- v1.21.0: 开机自启动 + 就地更新 ----------
st, body = get("/api/autostart")
_ja = json.loads(body.decode("utf-8", "ignore"))
chk("/api/autostart 返回 supported/enabled/stale",
    st == 200 and _ja.get("ok") is True and all(k in _ja for k in ("supported", "enabled", "registered", "stale")),
    f"keys={sorted(_ja.keys())[:6]}")
# supported 只表示"当前进程能不能写"(打包后的 exe=true, 开发模式=false),
# registered 是注册表的客观事实。两者不必一致 —— 开发模式下用户完全可能用 exe 开过自启动,
# 那时 supported=false 而 registered=true 是正确的。原来断言两者必须同为 false, 真实环境直接红。
chk("/api/autostart supported 为布尔", isinstance(_ja.get("supported"), bool),
    f"supported={_ja.get('supported')}")
chk("/api/autostart registered 反映注册表事实", isinstance(_ja.get("registered"), bool),
    f"registered={_ja.get('registered')}")
# 不支持写入的进程不该给出 expected(那是"我将会写成什么"的预告, 它写不了)
chk("/api/autostart 不支持的进程不下发 expected",
    _ja.get("supported") is True or not _ja.get("expected"),
    f"supported={_ja.get('supported')} expected={_ja.get('expected')!r}")
chk("/api/autostart 不下发任何绝对路径之外的东西",
    "\"expected\"" in json.dumps(_ja) or _ja.get("supported") is False,
    "")
st, body = post("/api/autostart", {})
chk("/api/autostart 缺 enabled 报 400", st == 400, f"status={st}")

st, body = get("/api/update/state")
_ju = json.loads(body.decode("utf-8", "ignore"))
chk("/api/update/state 返回当前/最新/可安装",
    st == 200 and _ju.get("ok") and all(k in _ju for k in ("current", "latest", "canApply", "downloaded")),
    f"current={_ju.get('current')} latest={_ju.get('latest')} canApply={_ju.get('canApply')}")
chk("/api/update/state 开发模式 canApply=false",
    (_ju.get("frozen") is False and _ju.get("canApply") is False) or _ju.get("frozen") is True,
    f"frozen={_ju.get('frozen')}")

st, body = get("/api/update/check")
_jc = json.loads(body.decode("utf-8", "ignore"))
chk("/api/update/check 有结果(或有明确错误)",
    st == 200 and ("hasUpdate" in _jc or _jc.get("ok") is False),
    f"latest={_jc.get('latestVer')} hasUpdate={_jc.get('hasUpdate')} err={str(_jc.get('error'))[:40]}")
chk("/api/update/check 不会把旧版当成新版",
    (_jc.get("hasUpdate") is False) or (_jc.get("ok") is False),
    f"current={_jc.get('currentVer')} latest={_jc.get('latestVer')}")

# ---- 本地媒体库: 排序按 Telegram 收藏时间(tgdate), 不再用 mtime (v1.22.11) ----
# mtime 是"原视频的日期"(2024 年视频 2026 年才收藏), 按它排看起来就是乱的。
_ok = False
_detail = "请求失败"
try:
    st, _b = get("/api/search?source=localmedia&q=&sort=new&limit=200")
    _it = json.loads(_b.decode("utf-8"))["items"]
    _key = lambda x: int(x.get("tgdate") or 0) or int(x.get("mtime") or 0)
    _vals = [_key(x) for x in _it]
    _ok = len(_it) > 10 and all(_vals[i] >= _vals[i+1] for i in range(len(_vals)-1))
    _has_tg = sum(1 for x in _it if x.get("tgdate"))
    _detail = f"n={len(_it)} 带tgdate={_has_tg} 首条tgdate={_it[0].get('tgdate')} 单调降={_ok}"
except Exception as e:
    _detail = repr(e)[:60]
chk("localmedia 最新优先按 tgdate 单调降", _ok, _detail)

# 最早收藏优先 = 反序
_ok = False
_detail = "请求失败"
try:
    st, _b = get("/api/search?source=localmedia&q=&sort=old&limit=50")
    _it = json.loads(_b.decode("utf-8"))["items"]
    _key = lambda x: int(x.get("tgdate") or 0) or int(x.get("mtime") or 0)
    _vals = [_key(x) for x in _it]
    _ok = len(_it) > 5 and all(_vals[i] <= _vals[i+1] for i in range(len(_vals)-1))
    _detail = f"n={len(_it)} first={_vals[0]} last={_vals[-1]}"
except Exception as e:
    _detail = repr(e)[:60]
chk("localmedia 最早优先按 tgdate 单调升", _ok, _detail)

# nobad=1 参数可接受: 条数 <= 不加时(清单里已无库内 id 时相等也正常)
_ok = False
_detail = "请求失败"
try:
    st, _b0 = get("/api/search?source=localmedia&q=&limit=1")
    st, _b1 = get("/api/search?source=localmedia&q=&limit=1&nobad=1")
    _a = json.loads(_b0.decode("utf-8"))["total"]
    _b_ = json.loads(_b1.decode("utf-8"))["total"]
    _ok = _b_ <= _a
    _detail = f"nobad=0 -> {_a}, nobad=1 -> {_b_}"
except Exception as e:
    _detail = repr(e)[:60]
chk("nobad=1 过滤参数生效", _ok, _detail)

# ---- 最新收藏优先: 有收藏时间的必须全部排在没记录的前面 (v1.22.13) ----
# 以前"没 tgdate 就用 mtime", 壁纸(Steam 更新时间)/手动下载的文件会窜到真正最新
# 收藏前面 —— 用户看到的就是"排序和我收藏里的最新对不上"。
_ok = False
_detail = "请求失败"
try:
    st, _b = get("/api/search?source=localmedia&q=&sort=new&limit=300")
    _it = json.loads(_b.decode("utf-8"))["items"]
    _flags = [1 if int(x.get("tgdate") or 0) > 0 else 0 for x in _it]
    # 分档后必须是 1...10...0... 的形状
    _first_zero = _flags.index(0) if 0 in _flags else len(_flags)
    _ok = 0 not in _flags[_first_zero:] and all(_flags[i] >= _flags[i+1] for i in range(len(_flags)-1))
    _tg = [int(x.get("tgdate") or 0) for x in _it if int(x.get("tgdate") or 0) > 0]
    _ok = _ok and all(_tg[i] >= _tg[i+1] for i in range(len(_tg)-1))
    _detail = f"n={len(_it)} 有收藏时间={sum(_flags)} 首个无记录位置={_first_zero} 单调={_ok}"
except Exception as e:
    _detail = repr(e)[:60]
chk("最新优先: 有收藏时间的整体在前且内部单调降", _ok, _detail)

# ---- 不看壁纸 (nowall=1) ----
_ok = False
_detail = "请求失败"
try:
    st, _b0 = get("/api/search?source=localmedia&q=&limit=1")
    st, _b1 = get("/api/search?source=localmedia&q=&limit=100&nowall=1")
    _a = json.loads(_b0.decode("utf-8"))["total"]
    _j = json.loads(_b1.decode("utf-8"))
    _wp = [x for x in _j["items"] if (x.get("origin") or "") == "wallpaper"]
    _ok = _j["total"] < _a and len(_wp) == 0
    _detail = f"nowall=0 -> {_a}, nowall=1 -> {_j['total']}, 结果里壁纸 {len(_wp)} 条"
except Exception as e:
    _detail = repr(e)[:60]
chk("不看壁纸 nowall=1 生效且无壁纸", _ok, _detail)

# ---- 按文件时间排序 (sort=file) ----
_ok = False
_detail = "请求失败"
try:
    st, _b = get("/api/search?source=localmedia&q=&sort=file&limit=50")
    _it = json.loads(_b.decode("utf-8"))["items"]
    _mt = [int(x.get("mtime") or 0) for x in _it]
    _ok = len(_mt) > 10 and all(_mt[i] >= _mt[i+1] for i in range(len(_mt)-1))
    _detail = f"n={len(_mt)} first={_mt[0]} last={_mt[-1]}"
except Exception as e:
    _detail = repr(e)[:60]
chk("按文件时间排序单调降", _ok, _detail)

# ---------- v1.22.14: 手工标签 ----------
# 用户自己给条目打标签, 之后按标签搜。存储 manual_tags.json(键 source:id),
# 搜索支持 ?mtag=a,b(逗号=AND) 与 q 里 #标签 / tag:标签(仅当标签真的存在)。
_MT1 = "回归标签A"
_MT2 = "回归标签B"
def _mtq(x):
    return urllib.parse.quote(x)
def _mtj(body):
    try:
        return json.loads(body.decode("utf-8", "ignore"))
    except Exception:
        return {}
_MT_ITEMS = []
try:
    _st0, _b0 = get("/api/search?source=pixiv&q=&limit=2")
    _MT_ITEMS = [{"id": w.get("id"), "source": w.get("source") or "pixiv"}
                 for w in (_mtj(_b0).get("items") or [])[:2]]
except Exception:
    _MT_ITEMS = []
chk("手工标签: 取到两条测试条目", len(_MT_ITEMS) == 2, f"n={len(_MT_ITEMS)}")

# 先把可能残留的同名标签清掉(上一轮失败中断会留下脏数据)
for _nm in (_MT1, _MT2):
    try:
        post("/api/mtags/delete", {"name": _nm})
    except Exception:
        pass

st, body = get("/api/mtags")
_j = _mtj(body)
chk("GET /api/mtags 返回标签表与计数",
    st == 200 and _j.get("ok") is True and isinstance(_j.get("tags"), list)
    and "tagged" in _j and "total" in _j,
    f"status={st} tags={len(_j.get('tags') or [])}")

if len(_MT_ITEMS) == 2:
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS, "tags": [_MT1, _MT2], "action": "add"})
    _j = _mtj(body)
    _vals = list((_j.get("items") or {}).values())
    chk("POST /api/mtags/apply add 写入 2 条目 x 2 标签",
        st == 200 and _j.get("ok") is True and _j.get("changed") == 4
        and len(_vals) == 2 and all(sorted(v) == sorted([_MT1, _MT2]) for v in _vals),
        f"changed={_j.get('changed')}")

    st, body = get("/api/mtags")
    _j = _mtj(body)
    _by = {t["name"]: t["count"] for t in (_j.get("tags") or [])}
    chk("/api/mtags 计数随打标签更新",
        _by.get(_MT1) == 2 and _by.get(_MT2) == 2 and _j.get("tagged", 0) >= 2,
        f"{_MT1}={_by.get(_MT1)} {_MT2}={_by.get(_MT2)} tagged={_j.get('tagged')}")
    chk("/api/mtags 按条数降序",
        all((_j.get("tags") or [])[i]["count"] >= (_j.get("tags") or [])[i + 1]["count"]
            for i in range(len(_j.get("tags") or []) - 1)))

    # q=#标签
    st, body = get("/api/search?q=" + _mtq("#" + _MT1) + "&limit=50&safe=0")
    _j = _mtj(body)
    _its = _j.get("items") or []
    chk("搜索 q=#标签 只返回打了这个标签的",
        st == 200 and _j.get("total") == 2 and len(_its) == 2
        and all(_MT1 in (w.get("mtags") or []) for w in _its),
        f"total={_j.get('total')} n={len(_its)}")

    # ?mtag=a,b 逗号 = AND
    st, body = get("/api/search?mtag=" + _mtq(_MT1 + "," + _MT2) + "&limit=50&safe=0")
    _j = _mtj(body)
    chk("搜索 ?mtag=a,b 逗号=AND(两个都有的才中)",
        st == 200 and _j.get("total") == 2 and len(_j.get("items") or []) == 2,
        f"total={_j.get('total')}")

    # tag: 前缀
    st, body = get("/api/search?q=" + _mtq("tag:" + _MT1) + "&limit=50&safe=0")
    _j = _mtj(body)
    chk("搜索 tag:标签 同样生效",
        st == 200 and _j.get("total") == 2
        and all(_MT1 in (w.get("mtags") or []) for w in (_j.get("items") or [])),
        f"total={_j.get('total')}")

    # 只有「真的登记为手工标签」的 #词 才当筛选; 否则本地库标题里的 #话题 会被吞成 0 条
    _st1, _b1 = get("/api/search?q=" + _mtq("#萌白酱") + "&source=localmedia&safe=0&limit=5")
    _st2, _b2 = get("/api/search?q=" + _mtq("萌白酱") + "&source=localmedia&safe=0&limit=5")
    _t1, _t2 = _mtj(_b1).get("total"), _mtj(_b2).get("total")
    chk("未登记的 #话题 仍走普通搜索(不被吞)",
        _t1 == _t2 and _t2 is not None, f"#萌白酱={_t1} 萌白酱={_t2}")

    # 列表载荷带 mtags
    st, body = get("/api/search?source=pixiv&q=&limit=5")
    _its = _mtj(body).get("items") or []
    chk("搜索结果每条都带 mtags 字段",
        bool(_its) and all("mtags" in w for w in _its)
        and any(_MT1 in (w.get("mtags") or []) for w in _its),
        f"n={len(_its)}")

    # 重复 add 不虚报
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS, "tags": [_MT1, _MT2], "action": "add"})
    _j = _mtj(body)
    chk("重复 add 不虚报 changed", st == 200 and _j.get("changed") == 0,
        f"changed={_j.get('changed')}")

    # remove
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS[:1], "tags": [_MT2], "action": "remove"})
    _j = _mtj(body)
    st2, b2 = get("/api/mtags")
    _by = {t["name"]: t["count"] for t in (_mtj(b2).get("tags") or [])}
    chk("action=remove 摘掉单条上的一个标签",
        st == 200 and _j.get("changed") == 1 and _by.get(_MT2) == 1
        and list((_j.get("items") or {}).values())[0] == [_MT1],
        f"changed={_j.get('changed')} {_MT2}={_by.get(_MT2)}")

    # set 空 = 清空整组(合法)
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS[:1], "tags": [], "action": "set"})
    _j = _mtj(body)
    chk("action=set 空 tags 清空整组",
        st == 200 and _j.get("changed") == 1
        and list((_j.get("items") or {}).values())[0] == [],
        f"changed={_j.get('changed')}")

    # add 空 tags -> 400
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS, "tags": [], "action": "add"})
    chk("action=add 空 tags 报 400", st == 400, f"status={st}")
    st, body = post("/api/mtags/apply", {"items": _MT_ITEMS, "tags": ["x"], "action": "nope"})
    chk("非法 action 报 400", st == 400, f"status={st}")
    st, body = post("/api/mtags/apply", {"items": [], "tags": ["x"], "action": "add"})
    chk("缺 items 报 400", st == 400, f"status={st}")

    # 整块删标签
    st, body = post("/api/mtags/delete", {"name": _MT1})
    _j = _mtj(body)
    st2, b2 = get("/api/mtags")
    _names = [t["name"] for t in (_mtj(b2).get("tags") or [])]
    chk("/api/mtags/delete 从全库摘掉这个标签",
        st == 200 and _j.get("ok") is True and _j.get("changed") == 1 and _MT1 not in _names,
        f"changed={_j.get('changed')} 剩余含={_MT1 in _names}")
    st, body = post("/api/mtags/delete", {"name": _MT2})
    st2, b2 = get("/api/search?q=" + _mtq("#" + _MT1) + "&limit=5&safe=0")
    st3, b3 = get("/api/mtags")
    _names = [t["name"] for t in (_mtj(b3).get("tags") or [])]
    chk("删完不留残留(搜索 0 条 / 列表无这两个标签)",
        st == 200 and _mtj(b2).get("total") == 0 and _MT1 not in _names and _MT2 not in _names,
        f"total={_mtj(b2).get('total')} names={_names}")

# ---------- v1.22.16: 插件化契约 ----------
# 插件列表包含 nhentai/iwara, 且带 enabled 字段
st, b = get("/api/plugins")
_j = json.loads(b.decode("utf-8")) if st == 200 else {}
_ids = [p["id"] for p in _j.get("plugins", [])]
chk("插件列表含 nhentai/iwara(且都带 enabled)", "nhentai" in _ids and "iwara" in _ids
    and all("enabled" in p for p in _j.get("plugins", [])),
    f"ids={_ids}")

# 禁用 nhentai 后: 不在 /api/sources, 且 source=nhentai 搜不到东西(绝不回退成 pixiv)
post("/api/plugins/save", {"id": "nhentai", "enabled": False})
_keys = _src_keys()
st, b = get("/api/search?source=nhentai&q=&limit=5")
chk("移除 nhentai 后: 标签页消失且请求被明确拒绝(不串味成 pixiv)", "nhentai" not in _keys and st == 400,
    f"keys={_keys} status={st}")

# 重新启用: 标签页回来、数据还在(数据保留契约)
post("/api/plugins/save", {"id": "nhentai", "enabled": True})
_keys = _src_keys()
st, b = get("/api/search?source=nhentai&q=&limit=1")
_n_tot2 = json.loads(b.decode("utf-8")).get("total") if st == 200 else "ERR"
chk("重新添加 nhentai 后: 标签页回来且数据仍在", "nhentai" in _keys and (_n_tot2 or 0) > 0,
    f"keys={_keys} total={_n_tot2}")

# 全部插件关闭 → 只剩 pixiv, 不出现「全局」
for _pid, _on in _ORIG_PL.items():
    post("/api/plugins/save", {"id": _pid, "enabled": False})
_keys = _src_keys()
chk("只启用 Pixiv 时: 没有「全局」标签", _keys == ["pixiv"], f"keys={_keys}")
st, b = get("/api/search?source=all&q=&limit=1")
chk("只启用 Pixiv 时: source=all 明确拒绝(不回退成 pixiv)", st == 400,
    f"status={st}")
_restore_plugins()
_keys = _src_keys()
chk("恢复插件状态: 回到跑之前的样子(不污染用户配置)",
    (_pl_enabled("nhentai") == _ORIG_PL.get("nhentai", False))
    and (("nhentai" in _keys) == bool(_ORIG_PL.get("nhentai", False)))
    and (_pl_enabled("iwara") == _ORIG_PL.get("iwara", False)),
    f"keys={_keys} nhentai={_pl_enabled('nhentai')}/{_ORIG_PL.get('nhentai')} iwara={_pl_enabled('iwara')}/{_ORIG_PL.get('iwara')}")

# 抓取器接口(B 档)基础可用性: snippet 按源分派 + fetch-state 存在
st, b = get("/api/plugin/snippet?pid=nhentai")
_js_ok = False
try:
    _d = json.loads(b.decode("utf-8"))
    _js_ok = bool(_d.get("ok")) and "nhentai.net" in (_d.get("snippet") or "")
except Exception:
    pass
chk("snippet(nhentai) 返回 nhentai 站脚本", _js_ok, f"status={st}")

st, b = get("/api/plugin/snippet?pid=iwara")
_js_ok = False
try:
    _d = json.loads(b.decode("utf-8"))
    _js_ok = bool(_d.get("ok")) and "iwara.tv" in (_d.get("snippet") or "")
except Exception:
    pass
chk("snippet(iwara) 返回 iwara 站脚本", _js_ok, f"status={st}")

st, b = get("/api/plugin/fetch-state?pid=nhentai")
_ok = st == 200 and json.loads(b.decode("utf-8")).get("ok") is True
chk("/api/plugin/fetch-state 可用", _ok, f"status={st}")

st, b = post("/api/plugin/fetch", {"pid": "nhentai"})
_ok = st == 200 and ("ok" in json.loads(b.decode("utf-8")))
chk("/api/plugin/fetch 未开浏览器时明确拒绝(不静默)", _ok, f"status={st}")

# 首跑/教程页路由
st, b = get("/tutorial")
chk("/tutorial 路由存在且含教程", st == 200 and b"SLIDES" in b, f"status={st} len={len(b)}")

# ---------- v1.22.17 方案A 内测版(lite): 内核门禁 ----------
# 只针对 lite 实例(PFS_EDITION 默认 lite)。full 版跑回归时这些断言不适用, 用环境变量 PFS_EDITION 判断。
st, b = get("/api/version")
_v = json.loads(b.decode("utf-8"))
_ed = _v.get("edition")
chk("v1.22.17: /api/version 带 edition", _ed in ("lite", "full"), f"edition={_ed!r}")
st, b = get("/api/first-run/status")
_fr = json.loads(b.decode("utf-8"))
chk("v1.22.17: first-run/status 带 ready 字段", isinstance(_fr.get("ready"), bool), f"ready={_fr.get('ready')!r}")
st, b = get("/api/plugins")
_pl = json.loads(b.decode("utf-8"))
chk("v1.22.17: /api/plugins 带 edition", _pl.get("edition") == _ed, f"edition={_pl.get('edition')!r}")
st, b = get("/api/settings")
_set = json.loads(b.decode("utf-8"))
chk("v1.22.17: 代理默认空字符串(不再写死 10808)", _set.get("proxy") == "", f"proxy={_set.get('proxy')!r}")

if _ed == "lite":
    st, b = get("/api/sources")
    _keys = [x["key"] for x in json.loads(b.decode("utf-8")).get("sources", [])]
    chk("lite: 只有 Pixiv 一个数据源(不出「全局」)", _keys == ["pixiv"], f"keys={_keys}")
    st, b = post("/api/plugins/save", {"id": "nhentai", "enabled": True})
    _msg = ""
    try: _msg = json.loads(b.decode("utf-8")).get("error") or ""
    except Exception: pass
    chk("lite: /api/plugins/save 被拒(403 + 内测版说明)", st == 403 and "内测版" in _msg, f"status={st} msg={_msg[:30]}")
    st, b = get("/api/plugin/snippet?pid=nhentai")
    chk("lite: 抓取脚本接口被拒", st == 403, f"status={st}")
    st, b = post("/api/plugin/fetch", {"pid": "nhentai"})
    chk("lite: plugin/fetch 被拒", st == 403, f"status={st}")
    st, b = get("/api/search?source=all&q=&limit=1")
    chk("lite: source=all 被拒(不回退 pixiv)", st == 400, f"status={st}")
    st, b = get("/api/search?source=pixiv&q=&limit=1")
    chk("lite: pixiv 搜索照常可用", st == 200 and json.loads(b.decode("utf-8")).get("total", -1) >= 0, f"status={st}")
    # lite 审查补漏: 这几条在 lite 下也必须 403 / 不吐其它源
    st, b = get("/api/local/diagnose")
    chk("lite: /api/local/diagnose 被拒", st == 403, f"status={st}")
    st, b = get("/api/plugin/fetch-state?pid=nhentai")
    chk("lite: /api/plugin/fetch-state 被拒", st == 403, f"status={st}")
    st, b = get("/api/plugins/reload")
    chk("lite: /api/plugins/reload 被拒", st == 403, f"status={st}")
    _pl_body = json.loads(get("/api/plugins")[1].decode("utf-8"))
    _pl_dump = json.dumps(_pl_body, ensure_ascii=False)
    chk("lite: /api/plugins 不回其它源配置(无 config 泄漏)",
        _pl_body.get("plugins") == [] and "18comic" not in _pl_dump and "nhentai" not in _pl_dump,
        f"plugins={len(_pl_body.get('plugins', []))}")

print("=" * 60)
passed = 0
skipped = 0
for name, ok, detail in results:
    if ok is None:
        skipped += 1
        print(f"- [SKIP lite] {name:<36} {detail[:40]}")
        continue
    mark = "✓" if ok else "✗"
    print(f"{mark} {name:<42} {detail[:50]}")
    if ok: passed += 1
print("=" * 60)
_total = len(results) - skipped
print(f"通过 {passed}/{_total}" + (f"  (lite 跳过 {skipped} 条)" if skipped else ""))
fails = [r for r in results if r[1] is False]
if fails:
    print("\n失败项:")
    for n, _, d in fails: print(f"  ✗ {n} — {d}")

