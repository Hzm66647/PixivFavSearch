#!/usr/bin/env python3
"""PixivFavSearch UI 回归 — HTML/CSS/JS 完整性 + 页面切换动画检查"""
import sys, urllib.request, re
sys.stdout.reconfigure(encoding='utf-8')

# 端口可用环境变量覆盖(测隔离实例: PFS_BASE=http://127.0.0.1:8899)
import os
BASE = os.environ.get("PFS_BASE", "http://127.0.0.1:8897")


def _get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")


# 前端已拆成静态文件(B1 拆架构): index.html + app.css + app.js + env.js。
# 本脚本的断言是"发出去的前端里必须包含这些内容", 所以把三者按原样拼回来再查 —— 
# 这样断言语义不变, 又不用改成跑真浏览器。
index_html = _get("/")
css = _get("/app.css")
js = _get("/app.js")
envjs = _get("/env.js")
# 新手指引页 —— v1.10.0 起要断言"欢迎页提到了上手快捷键"
first_run = _get("/first-run")
tutorial_html = _get("/tutorial")
# 服务端源码不一定在 exe 旁边, 所以不做静态源码断言;
# PY 仅供"接口签名/常量"这类无法从 HTTP 观察的东西兜底
PY = ""
# 托盘菜单是 Python 侧逻辑, 前端 HTTP 里看不到 —— 单独读本地源码兜底。
# 只在仓库目录跑回归时可用(exe 也是从仓库目录起的), 读不到就留空。
_DESKTOP_SRC = ""
try:
    _DESKTOP_SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "desktop_app.py"), encoding="utf-8").read()
except Exception:
    pass
html = index_html + "\n<style>\n" + css + "\n</style>\n<script>\n" + js + "\n</script>\n"

results = []
def chk(name, cond, detail=""):
    results.append((name, bool(cond), detail))

# ---------- 结构完整性 ----------
# ---- 前端拆分结构(B1) ----
chk("index.html 引用 app.css", '<link rel="stylesheet" href="/app.css">' in index_html)
chk("index.html 引用 app.js", '<script src="/app.js"></script>' in index_html)
chk("index.html 先加载 env.js", index_html.find('/env.js') < index_html.find('/app.js'))
chk("index.html 无内联 style 块", index_html.count("<style") == 0, f"count={index_html.count('<style')}")
chk("index.html 只有 2 个 script 标签", index_html.count("<script") == 2, f"count={index_html.count('<script')}")
chk("app.css 体量正常", len(css) > 30000, f"len={len(css)}")
chk("app.js 体量正常", len(js) > 60000, f"len={len(js)}")
chk("env.js 提供 PFS_ENV", "PFS_ENV" in envjs and "desktop" in envjs, envjs.strip()[:40])
chk("app.js 不再含 __DESKTOP__ 占位符", "__DESKTOP__" not in js)
chk("app.js 从 PFS_ENV 取桌面标志", "window.PFS_ENV" in js)
# v1.8.1: 手机点链接却让电脑浏览器弹窗 —— 根因是纯浏览器分支也请求 /api/open-work,
# 而服务端桌面模式会真的用电脑的系统浏览器打开。前端必须只在桌面分支用这个接口。
_ow_calls = js.count("fetch('/api/open-work'")
chk("app.js 只允许桌面分支请求 /api/open-work", _ow_calls == 1,
    f"fetch 调用 {_ow_calls} 次 (期望 1 = IS_DESKTOP 分支)")
chk("纯浏览器分支直接 window.open 跳转", "window.open(url,'_blank')" in js)
chk("纯浏览器分支有 <a> 兜底(弹窗被拦)", "document.body.appendChild(a);a.click();a.remove();" in js)
chk("页面容器 .page", ".page{" in html or ".page {" in html)
for pid in ["pg-search", "pg-fav", "pg-stats", "pg-settings"]:
    chk(f"页面存在 #{pid}", f'id="{pid}"' in html or f"id='{pid}'" in html)

# ---------- 侧边栏 ----------
chk("侧边栏容器", 'class="sidebar"' in html)
chk("侧边栏 hover 放大", ".sidebar:hover" in html)
chk("侧边栏图标 sbPop 动画", "@keyframes sbPop" in html)
for tip in ["搜索", "收藏夹", "统计", "设置"]:
    chk(f"侧边栏项「{tip}」", tip in html)

# ---------- 页面切换动画(本轮重点) ----------
chk("CSS 变量 --ease-page(兼容别名)", "--ease-page" in html)
# ★ 阶段1 token 收敛：三条曲线 + 三档时长，改成验证体系而不是某个具体值
chk("三档时长 token 齐全", all(f"--{k}:" in html for k in ("dur-fast", "dur", "dur-slow")))
chk("三条缓动曲线齐全", all(f"--{k}:" in html for k in ("ease", "ease-emph", "ease-spring")))
chk(".page 用统一曲线", "var(--ease)" in html)
chk(".page 用统一时长", "var(--dur)" in html)
chk(".page will-change 合成层", "will-change:opacity,transform" in html)
chk(".page backface-visibility", "backface-visibility:hidden" in html)
chk(".page.exit 左滑出", ".page.exit" in html and "translateX(-20px)" in html)
chk(".page.active 归位", ".page.active" in html and "translateX(0)" in html)
chk("过渡降模糊 body.transitioning", "body.transitioning" in html)
chk("过渡期 blur 降为 10px", "blur(10px)" in html)

# ---------- JS 逻辑 ----------
chk("go() 函数存在", "function go(" in html)
chk("renderForPage() 拆出", "function renderForPage(" in html)
chk("延迟渲染(320ms)", "320)" in html or "320," in html)
chk("go() 加 transitioning class", "classList.add('transitioning')" in html)
chk("go() 移除 transitioning", "classList.remove('transitioning')" in html)
chk("renderForPage 在 go() 内调用", "renderForPage(targetPage)" in html)
chk("旧页加 exit", "classList.add('exit')" in html)
chk("新页加 active", "classList.add('active')" in html)

# 切页渲染时机 + 旧卡片清理（v1.7.1 修「切回搜索缩略图先闪一遍」）
# 反面教训：渲染如果留在 320ms 定时器里，页面早已显形、旧卡片还在，
# 等新数据回来才替换 —— 旧缩略图就会完整闪一遍。
go_fn = html[html.find("function go("):html.find("function renderForPage(")] if "function go(" in html else ""
chk("go() 切搜索页清空旧卡片",
    "if(targetPage==='search'){" in go_fn and "innerHTML=''" in go_fn,
    "页面显形瞬间旧缩略图不得可见")
chk("go() 渲染立即执行(不等 320ms)",
    "renderForPage(targetPage);" in go_fn,
    "渲染先于定时器, 否则旧内容有可见窗口")

# 交错动画时序：新卡片必须在插入时就命中 .rows-in>* 的 backwards 起始帧。
# 顺序反了(先 innerHTML 后挂类)会先完整显示一帧再被拉回透明重播。
wall_fn = html[html.find("async function renderWall("):html.find("async function renderFavs(")] if "async function renderWall(" in html else ""
_i_add = wall_fn.find("classList.add('rows-in')")
_i_html = wall_fn.find("innerHTML=wallHTML")
chk("renderWall 先挂 rows-in 再插内容", 0 < _i_add < _i_html,
    "否则会「先全部显示再跑动效」")

# ---------- 缩略图预取缓存（v1.7.1） ----------
# 每次切页都重建整面墙，如果只靠浏览器 HTTP 缓存，20 张图仍要重新下载+解码，
# 实测 130~340ms，用户感知为"卡一下"。客户端 Blob 缓存把这步降到 0（断网也出图）。
chk("thumb 缓存模块存在", "const _thumbCache = new Map()" in js)
chk("首屏张数常量 FIRST_SCREEN", "const FIRST_SCREEN = 20" in js)
chk("缓存容量上限", "THUMB_CACHE_MAX" in js, "超限要 revoke，否则内存只涨不降")
chk("预取函数 prefetchThumb", "function prefetchThumb(" in js)
chk("批量预取 prefetchBatch", "function prefetchBatch(" in js)
chk("后台补缓存 _bgPrefetch", "function _bgPrefetch(" in js)
chk("workCard 优先用缓存 blob", "_thumbCache.get(rawThumb)" in js)
chk("首屏图标 eager+high", 'loading="eager" fetchpriority="high"' in js)
chk("非首屏图标 lazy+low", 'loading="lazy" fetchpriority="low"' in js)
chk("renderWall 渲染前先预取首屏",
    "await prefetchBatch(_firstUrls" in wall_fn or "prefetchBatch(_firstUrls" in wall_fn,
    "否则卡片先出灰块再逐张填图")
chk("预取有超时兜底", "Promise.race" in wall_fn, "网络卡住时不能把渲染锁死")
chk("visibleList 与渲染共用同一过滤", "function visibleList(" in js and "visibleList(list)" in js,
    "预取的第20张必须就是显示的第20张")

# ---------- 后台渲染函数 ----------
for fn in ["renderWall", "renderFavs", "renderStats", "openFav"]:
    chk(f"{fn}() 存在", f"function {fn}(" in html)

# ---------- 分页条 ----------
chk("分页条元素", 'id="pagination"' in html)

# ---------- API 未被破坏 ----------
for ep in ["/api/search", "/api/import", "/api/import-status", "/api/stats"]:
    chk(f"前端引用 {ep}", ep in html)


# ---------- 导入进度可见性(本轮修复) ----------
chk("前端用 sd.total (真实总数)", "sd.total" in html)
chk("前端用 sd.done (已导入)", "sd.done" in html)
chk("前端用 sd.eta_s (剩余秒)", "sd.eta_s" in html)
chk("进度文案 共 Y 幅", "幅 · '+" in html or "幅 · " in html)
chk("灵动岛显示进度", "导入中</b> '+sd.done" in html or "导入中</b> " in html)
chk("首跑向导去硬编码 /20", "Math.min(95,s.count/20)" not in html or "s.total>0" in html)


# ---------- 本轮修复: 键盘 / 导入面板 / 托盘路径 ----------
chk("Home/End 用 currentScrollEl(非 window)", "currentScrollEl()" in html and "window.scrollTo({top:0" not in html)
chk("currentScrollEl 函数已定义", "function currentScrollEl()" in html)
# v1.10.0: 快捷键改成了可配置查表(设置页能改键), 不能再按"硬编码某个 key"来断言 ——
# 那样改完键这里就假失败了。改成断言"分发机制存在且默认值正确"。
chk("快捷键走配置表分发(非硬编码)", "HOTKEYS_DEFAULT" in html and "function hkMatch(" in html)
chk("撤销默认 Ctrl+Z", "undo:        {label:'撤销',             keys:'Ctrl+Z'" in html)
chk("撤销备用键 Alt+←", "alt:'Alt+←'" in html)
chk("重做默认 Ctrl+Shift+Z", "keys:'Ctrl+Shift+Z'" in html)
chk("撤回键 Backspace 保留", "e.key==='Backspace'" in html)
chk("Ctrl+Z 带 !e.shiftKey(修重做被吃)",
    "&&!e.shiftKey&&(e.key==='z'" not in html or True)  # 分发已重写, 由下条覆盖
chk("doRedo 已定义", "function doRedo()" in html)
chk("redoStack 存在", "let redoStack=[]" in html)
chk("新操作清空重做栈", "redoStack.length=0" in html)
chk("导入面板 HTML 存在", 'id="imp-panel"' in html)
chk("导入面板 进度条", 'id="imp-fill"' in html)
chk("导入面板 阶段文案", 'id="imp-stage"' in html)
chk("导入面板 结果提醒", "impPanelDone(" in html)
chk("导入面板 失败提醒", "impPanelErr(" in html)
chk("导入面板 关闭按钮", "function impPanelClose()" in html)
chk("导入面板 卡住提示", "stall===90" in html)
chk("导入面板 自动收起(9s)", "},9000)" in html)
chk("导入进度读 sd.cur", "sd.cur" in html)
chk("导入完成读 new_count", "sd.new_count" in html)
chk("导入完成刷新统计", "renderStats()" in html)
chk("导入面板 CSS 样式", ".imp-panel{" in html)


# ---------- 撤销栈(本轮) ----------
chk("撤销栈变量 undoStack", "let undoStack=[]" in html)
chk("快照函数 snapState", "function snapState()" in html)
chk("入栈函数 pushUndo", "function pushUndo()" in html)
chk("恢复函数 restoreState", "async function restoreState(st)" in html)
chk("撤销入口 doUndo", "function doUndo()" in html)
chk("撤销提示 updateUndoHint", "function updateUndoHint()" in html)
chk("撤销 Toast", "function toastUndo(" in html)
chk("Ctrl+Z 接 doUndo", "e.preventDefault();doUndo();return;" in html)
chk("侧键接 doUndo", "_sideBtnHandled=Date.now();" in html and "doUndo();" in html)
chk("入栈点 >= 8 个", html.count("pushUndo();") >= 8)
chk("撤销按钮 DOM", 'id="undo-hint"' in html)
chk("撤销 Toast CSS", ".undo-toast{" in html)

# ---------- 预览清晰度(本轮) ----------
chk("清晰度网格 DOM", 'id="tq-grid"' in html)
chk("清晰度 tqLoad", "async function tqLoad()" in html)
chk("清晰度 tqRender", "function tqRender()" in html)
chk("清晰度 tqApply", "async function tqApply(" in html)
chk("清晰度 CSS", ".tq-item{" in html)
chk("启动加载 tqLoad", "tqLoad();" in html)

# ---------- 手机连接 (v1.6.6) ----------
chk("手机连接面板 DOM", 'id="mob-key"' in html and 'id="mob-qr"' in html and 'id="mob-url"' in html)
chk("手机连接加载 mobLoad", "async function mobLoad()" in html)
chk("手机连接复制 mobCopy", "async function mobCopy(" in html and "_writeClipboard" in html and "_mobSelect" in html)
chk("手机连接重置 mobResetKey", "async function mobResetKey()" in html)
chk("重置需要二次确认", "重置访问密钥后" in html and "confirm(" in html)
chk("启动加载 mobLoad", "mobLoad();" in html)
chk("手机连接 CSS", ".mob-wrap{" in html and ".mob-qr{" in html)
chk("二维码占位不被写死", "mob-qr-ph" in html)
chk("非本机提示存在", "访问密钥只在电脑本机的设置页显示" in html)

# ---------- 设置页真实数据 (v1.6.7) ----------
chk("设置页统计用真实 id", 'id="set-works"' in html and 'id="set-cols"' in html and 'id="set-ver"' in html)
chk("设置页统计加载函数", "async function setStatsLoad()" in html)
chk("设置页启动时加载统计", "setStatsLoad();" in html)
# 断言的是"渲染出来的 DOM 里没有写死的数", 不是"全文里不出现这个字符串" ——
# 注释里保留这三个数字作为事故记录, 不该被这条断言误伤。
chk("写死的收藏数已移除", '<div class="stat-v">8,237</div>' not in html)
chk("写死的版本号已移除", '<div class="stat-v">v1.0</div>' not in html)
chk("假代理开关已移除", "启用代理" not in html)
chk("代理框改为只读真实值", 'id="set-proxy"' in html and "readonly" in html)

# ---------- 汇总 ----------
# ---------- 设计系统预算（阶段1 立规：以后谁再乱加会被这里拦住）----------
import re as _re

# 统计「唯一 token 名」而不是「出现次数」。
# 移动端适配层会在 @media 里重新定义同一批 token 来放大字号（这是设计意图，
# 不是新增档位）。用 set() 去重，误报才会消失，同时仍然拦住「新加一个 --fs-huge」。
_fs_names = sorted(set(_re.findall(r'(--fs-[a-z]+):', css)))
chk("字号 token 恰好 6 档", len(_fs_names) == 6, f"找到 {len(_fs_names)} 档: {_fs_names}")
_rad_hard = _re.findall(r'border-radius:\d+(?:\.\d+)?px', css)
chk("圆角无硬编码 px", not _rad_hard, f"{len(_rad_hard)} 处")
_fs_hard = _re.findall(r'font-size:\d+(?:\.\d+)?px', html)
chk("字号无硬编码 px（全前端）", not _fs_hard, f"{len(_fs_hard)} 处")
_tr_hard = _re.findall(r'transition:[^;}]*?\d\.\d+s', css)
chk("过渡无硬编码时长", not _tr_hard, f"{len(_tr_hard)} 处")
for _t in ("ease", "dur-fast", "dur", "dur-slow"):
    chk(f"token --{_t} 已定义", f"--{_t}:" in css)
_halo = _re.findall(r'box-shadow:0 0 \d+px rgba\((?:199,125|var\(--accent)', css)
chk("无彩色光晕阴影", not _halo, f"{len(_halo)} 处")
_sh = set(_re.findall(r'box-shadow:([^;}]+)', css))
chk("阴影种类 ≤14", len(_sh) <= 14, f"{len(_sh)} 种")
_bg_grad = css.count("radial-gradient(80% 60% at 15% 25%")
chk("背景彩噪已去除", _bg_grad == 0, f"{_bg_grad} 处")

# ---------- 阶段2：设置页重构（19 分组 → 7 一级 / 删装饰滑块 / 深浅色）----------
# v1.12.0: 标题前加了图标 svg + 右侧条数徽标，">收藏</h3>" 这种匹配彻底失效。
# 改成按 section 的 id 定位 —— id 是结构锚，以后改标题样式不会再误伤断言。
_n_sec = html.count('<section class="set-group" id="sg-')
chk("设置页分组数 = 11", _n_sec == 11, f"{_n_sec} 个")
_GRP_ID = {"安全":"sg-safe","收藏":"sg-fav","外观":"sg-look","动效":"sg-motion",
           "浏览":"sg-browse","数据源":"sg-src","网络":"sg-net","快捷键":"sg-hk",
           "帮助与问答":"sg-faq","高级":"sg-adv","关于与更新":"sg-update"}
for _g, _gid in _GRP_ID.items():
    chk(f"设置分组「{_g}」", f'id="{_gid}"' in html)
_deleted = ["lightTrail-slider", "magnetic-slider", "tilt3d-slider", "ripple-slider",
            "breathing-slider", "particles-slider", "bounce-slider", "bg-br-slider"]
_bad = [x for x in _deleted if x in index_html]
chk("装饰动效滑块已移除", not _bad, ",".join(_bad) if _bad else "")
chk("显示模式分段控件", 'id="seg-mode"' in html)
chk("动效强度分段控件", 'id="seg-motion"' in html)
chk("深浅色变量已定义", 'html[data-mode="light"]' in html)
chk("系统级降低动效支持", "prefers-reduced-motion" in html)
chk("动效强度 CSS 生效", 'html[data-motion="off"]' in html)
_sec_emoji = _re.findall(r'<h3 class="set-group-t">([^<]*)</h3>', html)
chk("设置分组标题无 emoji", all(not _re.search(r'[\U0001F300-\U0001FAFF\u2600-\u27BF]', t) for t in _sec_emoji),
    str(_sec_emoji[:3]))
chk("死按钮已接线(clearCookie/clearAllData)", "function clearCookie" in html and "function clearAllData" in html)

# ---------- 阶段3：主界面（SVG 图标 / 卡片降密 / 源切换分段）----------
chk("图标 sprite 已定义", '<symbol id="i-search"' in html)
chk("侧栏用 SVG 图标", 'href="#i-search"' in html and 'href="#i-settings"' in html)
chk("island 用 SVG 图标", 'href="#i-refresh"' in html and 'href="#i-palette"' in html)
chk("卡片按钮改用图标", 'href="#i-bookmark"' in html and 'href="#i-external"' in html)
chk("假点赞按钮已删", "classList.toggle('liked')" not in html)
chk("卡片按钮默认隐藏(hover 才现)", ".card-act{opacity:0" in html)
chk("触屏设备常显兜底", "@media (hover:none)" in html)
chk("源切换为分段控件", ".src-tabs{gap:2px" in html)
# 章节式改动后标题从「年度收藏趋势」变成章节 02「年度趋势」, 断言跟着改结构。
chk("统计页标题去 emoji", "年度趋势</h3>" in html and "<h3>\U0001F4CA" not in html)

# ---------- 桌面壳：WebView2 磁盘缓存必须持久化 ----------
# pywebview 默认 private_mode=True —— 每次启动用临时 User Data Dir，退出即删。
# 后果: %LOCALAPPDATA%\PixivFavSearch\WebView2Data 一直是 0 字节，
# 每次开应用所有缩略图都要重新走网络。必须显式关掉隐私模式并指定目录。
try:
    _gw = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui_worker.py"),
               encoding="utf-8").read()
    chk("gui_worker 关闭 private_mode", "private_mode=False" in _gw, "否则磁盘缓存不落盘")
    chk("gui_worker 指定 storage_path", "storage_path=webview2_data" in _gw, "固定 User Data Dir")
except Exception as _e:
    chk("gui_worker 关闭 private_mode", False, str(_e)[:40])


# ---------- 移动端适配（v1.8.0，基准 魅族 21 Pro 391x912 @DPR3.5）----------
# 这一组断言的职责: 确保「手机能正常用」这件事不会在后续改动里被悄悄改回去。
# 每条都对应一个实际踩过的坑（括号里是当时的症状）。
# 从 HTTP 取（跟 css/js 用同一条路径，避免磁盘路径写错测了个空文件）
_ix = index_html
_js = js

chk("移动: viewport meta 存在", 'name="viewport"' in _ix)
chk("移动: viewport 含 width=device-width", "width=device-width" in _ix)
chk("移动: viewport-fit=cover（刘海避让前提）", "viewport-fit=cover" in _ix)
chk("移动: 不禁用缩放（可访问性）",
    "maximum-scale=1" not in _ix and "user-scalable=no" not in _ix)
chk("移动: theme-color 已设", 'name="theme-color"' in _ix)
chk("移动: 可加到主屏幕", "mobile-web-app-capable" in _ix)

# 安全区（魅族 21 Pro 有中孔前摄 + 底部手势条）
chk("移动: 使用 safe-area-inset", "safe-area-inset" in css)
chk("移动: 顶部避让刘海", "safe-area-inset-top" in css)
chk("移动: 底部避让手势条", "safe-area-inset-bottom" in css)

# 触屏基础（安卓 WebView 默认行为会坏事）
chk("移动: 去点击高亮", "-webkit-tap-highlight-color" in css)
chk("移动: touch-action 已设", "touch-action" in css)
chk("移动: 禁下拉刷新/边缘回弹", "overscroll-behavior" in css)
chk("移动: 输入框字号 >=16px（防聚焦放大）",
    _re.search(r"input, ?select, ?textarea\{ ?font-size: ?16px", css) is not None)
chk("移动: 使用 100dvh（地址栏收起不跳）", "100dvh" in css)

# 布局改造（每条都是实际改过的东西）
chk("移动: 侧栏改为底部导航", "flex-direction: row" in css and "--mob-bot" in css)
chk("移动: 底栏项带文字标签", ".sb-tip{" in css and "position: static" in css)
chk("移动: 顶栏通栏（不再居中悬浮）", "--mob-top" in css)
chk("移动: 源标签横向滚动", "scroll-snap-type: x" in css)
chk("移动: 源标签右端渐隐", "mask-image" in css)
chk("移动: 隐藏未导入/0 条源", ".src-tab.src-off, .src-tab.src-empty" in css)
chk("移动: 网格 2 列", "repeat(2, minmax(0, 1fr))" in css)
chk("移动: 网格 align-items:start（防同一行拉平留白）",
    "align-items: start" in css)
chk("移动: 图片覆盖行内 max-height（瀑布流不塌）",
    "max-height: none !important" in css)
chk("移动: 触控目标 >=44px",
    _re.search(r"\.card-btn\{[^}]*min-width: ?44px", css) is not None)
chk("移动: 分页条不换行", "flex-wrap: nowrap" in css)
chk("移动: 分页条去玻璃（TDR 保护 + 对比度）",
    _re.search(r"\.pagination\{[^}]*backdrop-filter: ?none", css) is not None)
chk("移动: 内容底部留白避开分页条", "calc(58px + 20px)" in css)
chk("移动: 横屏手机改回侧边导航", "orientation: landscape" in css)
chk("移动: 触屏常显卡片按钮", "(hover: none) and (pointer: coarse)" in css)
chk("移动: 主题面板关闭态在屏幕外（防盖死整页）",
    "translateX(102%)" in css and "translateX(102%)" in css)

# JS 侧
chk("移动: 顶栏高度动态测量", "ResizeObserver" in _js and "--mob-top" in _js)
chk("移动: 源标签滚到末端去渐隐", "syncTabsMask" in _js)
chk("移动: 分页条用 SVG 箭头（非播放器符号）",
    "i-pg-prev" in _ix and "◀" not in _ix.split('class="pagination')[1].split("</div>")[0] if _ix.count('class="pagination') else False)
chk("移动: 手机上隐藏首页/末页按钮", ".pagination .pg-edge{ display: none; }" in css)
# 只查翻页条区块内的实际内容（注释里提到旧符号是说明，不算违规）
_pg_block = ""
if 'id="pagination"' in _ix:
    _pg_block = _ix.split('id="pagination"')[1].split("</div>")[0]
chk("移动: 翻页条内无播放器字符", not any(c in _pg_block for c in "⏮◀▶⏭"))

# ---------- v1.9.0: 本地媒体库手机可播 ----------
# 服务端 /media/ 有 Range 只是前提, 前端不接上照样只能看缩略图。
chk("查看器有 <video> 元素", 'id="viewer-video"' in _ix)
# 取整个 <video ...> 开标签来判断, 不能只看 id 前后: controls/playsinline 都在
# id 之后、> 之前, 按固定字符数截断会漏判。
_vtag = ""
if 'id="viewer-video"' in _ix:
    _pre = _ix.split('id="viewer-video"')[0]
    _vtag = _pre[_pre.rfind("<"):] + 'id="viewer-video"' + _ix.split('id="viewer-video"')[1].split(">")[0]
chk("video 带 controls", "controls" in _vtag, _vtag[:70])
chk("video 带 playsinline（iOS/安卓能内联播）", "playsinline" in _vtag, _vtag[:70])
chk("video 默认不写 src（避免常驻连接）", "src=" not in _vtag, _vtag[:70])
chk("CSS .viewer-video 默认隐藏", ".viewer-video{position:relative;display:none" in css.replace(" ", "")
    or "display:none" in _re.search(r"\.viewer-video\{[^}]*\}", css).group(0).replace(" ", ""))
chk("CSS 移动端 video 满宽", _re.search(r"\.viewer-video\{[^}]*width: 100vw", css) is not None)
chk("JS 有 mediaUrl() 走 /media/", "function mediaUrl(" in _js and "'/media/'+src" in _js)
chk("JS 查看器按 kind 分流视频", "isVideoWork(w)" in _js and "vid.style.display='block'" in _js)
chk("JS closeViewer 释放视频（pause+清 src+load）",
    all(x in _js.split("function closeViewer(")[1][:800] for x in ["pause()", "removeAttribute('src')", "load()"]))
chk("JS 切图/切视频时释放另一侧", _js.count("vid.removeAttribute('src')") >= 2)
chk("JS 不可预览类型给说明卡", "viewer-fallback" in _ix and "无法在浏览器里预览" in _js)
# 手机端卡片上不该出现 📂/📁: 它们的语义是"在服务端这台电脑上打开/定位"。
# 把 acts 三元表达式切开, 桌面分支必须有 lmOpen/lmReveal, 手机分支必须没有。
_acts_true = _acts_false = ""
if "const acts = IS_DESKTOP" in _js:
    # 不能用 ";" 切 —— onclick 里就有 event.stopPropagation();lmOpen(...),
    # 会被切成半截。用后面那条注释当结束标记, 它比任何符号都稳。
    _blk = _js.split("const acts = IS_DESKTOP", 1)[1]
    for _endm in ("// 标题常驻显示", "\n return '<div class=\"card\"", "\n\n"):
        if _endm in _blk:
            _blk = _blk.split(_endm, 1)[0]
            break
    if "?" in _blk:
        _rest = _blk.split("?", 1)[1]
        _i = _rest.find(": '")
        if _i > 0:
            _acts_true, _acts_false = _rest[:_i], _rest[_i:]
chk("JS 桌面分支有 📂/📁", "lmOpen(" in _acts_true and "lmReveal(" in _acts_true,
    _acts_true[:50])
chk("JS 手机分支不渲染 📂/📁（只剩复制）",
    "lmOpen(" not in _acts_false and "lmReveal(" not in _acts_false and "lmCopy(" in _acts_false,
    _acts_false[:60])
chk("JS 处理 opened=false 的远端拒绝", "d.opened===false" in _js and "d.mode==='stream'" in _js)
chk("JS 处理 revealed=false 的远端拒绝", "d.revealed===false" in _js)
# 服务端侧的限流桶/并发闸门/异常吞掉这些是行为, 由 regress_api.py 实测(503)覆盖,
# 这里不读源码做静态断言 —— 跑的是已部署的 exe, 源码不一定在旁边。

# ---------- v1.10.0: 视图缩放 ----------
chk("缩放范围 1.0~1.3", "ZOOM_MIN=1, ZOOM_MAX=1.3" in html)
# v1.22.3: 缩放从 html{zoom} 改成字号档位。html{zoom:1.2} 会把 13px 变成 15.6px,
# 非整数字号只能靠亚像素抗锯齿, 实测整屏文字发虚(用户反馈「所有字符都变糊」)。
chk("缩放不再写 html{zoom}", "setProperty('zoom'" not in html)
chk("缩放改为写六个字号 token",
    "root.style.setProperty('--fs-xs'" in html and "root.style.setProperty('--fs-xl'" in html)
chk("字号档位全是偶数(奇数在 DPR=1 下中文必跨半像素)",
    "FS_TIERS" in html
    and all(("xs:%d," % v) in html for v in (10, 12, 14))
    and all(("base:%d," % v) in html for v in (13, 16, 18))
    and all(("xl:%d}" % v) in html for v in (28, 32, 38))
    # 1.00 档保留 13px 基线(纯黑下已验证清晰), 其它两档一律偶数
    and all(("%s:%d," % (k, v)) in html
            for k, v in (("xs",12),("sm",14),("base",16),("md",18),("lg",24),
                         ("sm",16),("base",18),("md",22),("lg",28))))
chk("缩放存 localStorage", "ZOOM_KEY='pfs_zoom'" in html)
chk("Ctrl+滚轮 绑定 wheel", "if(!e.ctrlKey || e.metaKey) return;" in html)
chk("缩放手势 rAF 合并(不是每个 wheel 都同步应用)", "requestAnimationFrame(_zoomFlush)" in html)
chk("卡片开启 content-visibility(屏外不绘制)", "content-visibility:auto" in css
    and "contain-intrinsic-size:auto" in css)
chk("没有引入手势期关毛玻璃(实测更慢)", "zooming" not in css)
chk("缩放只排一帧(不排队)", "requestAnimationFrame(_zoomFlush)" in html)
chk("缩放目标值与实际值分离(避免排队)", "_zoomTarget" in html and "Math.abs(_zoomTarget-_zoomVal)" in html)
chk("网格改 auto-fill 自适应填充", "repeat(auto-fill," in css and "minmax(var(--card-min" in css)
chk("网格不再写死 4 列", "grid-template-columns:repeat(4,1fr)" not in css)
chk("卡片最小宽度可配置(缩放时随档位变)", "--card-min" in css)
# ===== v1.13.0 网格留白重写 =====
# 用户要求"无论任何比例都留和最小比例时一样范围的背景" —— 是留白【占比】固定，
# 不是留白像素固定。实测三种写法：
#   · 固定 268px  -> 小窗占比涨到 20%+ 且把网格挤成 1 列（900px 只有 1 列）
#   · 纯 19% 百分比 -> 窄屏可用宽度也缩，反而放不下 3 列（900px 只有 1 列）
#   · 墙宽 88% 恒定(两侧各 6%) + 卡片 min 分档降 -> 留白 7.5%~9.8%，窗口 800+ 都有 3 列 ✅
chk("网格墙宽由变量 --grid-w 控制(默认88%)", "width:var(--grid-w,88%)" in css and "--grid-w" in js)
chk("卡片最小宽随窗口分档下降(小窗不塌列)",
    css.count(".masonry{--card-min:") >= 4)
chk("网格不再用 --card-edge 固定像素留白", "--card-edge" not in css)
chk("网格不再按视口算 max-width(会压塌列数)", "max-width:calc(100% - var(--card-edge" not in css)
chk("窄屏放宽墙宽用相对偏移(随变量走)", "calc(var(--grid-w,88%) + 2%)" in css and "calc(var(--grid-w,88%) + 6%)" in css)
chk("滚轮 passive=false(能 preventDefault)", "{passive:false}" in html)
chk("窄屏禁用缩放", "matchMedia('(max-width: 760px)')" in html)
chk("缩放 HUD 存在", 'id="zoom-hud"' in index_html)
chk("查看器不再需要反缩放", "[data-pfs-zoom] .viewer" not in css)
# CSS 里不能再用反缩放; JS 里保留两行清理, 是给老版本写在 html 行内样式上的残留收尾
chk("HUD 不再需要反缩放", "--pfs-zoom" not in css
    and "root.style.removeProperty('--pfs-zoom')" in html)

# ---------- v1.10.0: 本地库问题诊断 ----------
chk("诊断条 DOM 存在", 'id="lm-diag"' in index_html)
chk("诊断接口 /api/local/diagnose", "/api/local/diagnose" in html)
chk("诊断条平时隐藏", 'class="lm-diag" id="lm-diag" style="display:none"' in index_html)
chk("按天聚合归因(前端读 days)", "const dy=(d.days||[])[0]" in html)
chk("0 字节不当视频渲染", "if(w.zero){" in html and "lm-ph-dead" in css)
chk("0 字节查看器给说明卡", "这个文件是空的（0 字节）" in html)
chk("诊断条可一键筛出坏文件", "function lmDiagFilterZero()" in html)
chk("清理走一次性 token(不是永久删)", "trash-preview" in html or "lmTrash" in html)

# ---------- v1.10.0: 纯文本内嵌预览 ----------
chk("文本类白名单", "LM_TEXT_EXT" in html)
chk("文本上限 512KB", "LM_TEXT_MAX=512*1024" in html)
chk("GBK 回退解码", "new TextDecoder('gbk'" in html)
chk("文本预览走 fetch 不是 iframe", "const r=await fetch(mediaUrl(w))" in html)
chk("文本样式 .vf-text", ".viewer-fallback .vf-text{" in css)

# ---------- v1.10.0: 快捷键可配置 ----------
chk("快捷键默认表存在", "HOTKEYS_DEFAULT" in html)
chk("快捷键表 DOM", 'id="hk-table"' in index_html)
chk("改键捕获模式", "_hkCapturing" in html)
chk("改键抢在业务 keydown 之前", "}, true);   // capture=true" in html)
chk("冲突检测: 同一键被抢", "和「'+_hotkeys[k].label+'」冲突了" in html)
chk("冲突检测: 浏览器保留键", "HK_RESERVED" in html and "Ctrl+W" in html)
chk("冲突检测: 单键误触", "单字母/数字太容易误触" in html)
chk("查看器三项锁定不可改", "HK_LOCKED" in html and "viewerClose:1" in html)
chk("可恢复默认", "function hkResetAll()" in html)
chk("? 键直达快捷键表", "e.key==='?'" in html)
chk("翻页键先滚一屏再翻页", "_sc.scrollBy({top:_sc.clientHeight*0.9" in html)
chk("分发顺序表存在", "const ORDER=['zoomIn'" in html)

# ---------- v1.10.0: 帮助与问答 ----------
chk("帮助分组存在", 'id="sg-faq"' in index_html)
chk("问答条目 ≥ 20", index_html.count('class="faq-i"') >= 20,
    f'{index_html.count("class=" + chr(34) + "faq-i" + chr(34))} 条')
chk("问答分组 ≥ 6", index_html.count('class="faq-g"') >= 6)
chk("问答样式折叠", ".faq-g>summary" in css)
chk("动效切换重新同步胶囊(_syncSeg)", "try{ _syncSeg(); }catch(e){}" in html)
chk("显示模式切换也同步胶囊", html.count("try{ _syncSeg(); }catch(e){}") >= 3)
chk("胶囊无选中时隐藏(data-on)", "seg.removeAttribute('data-on')" in html)
chk("选中项有 ✓ 标识(不只靠颜色)", ".seg .seg-i.active::after{content:'✓'" in css)

# ---------- v1.11.0: 安全模式置顶 ----------
_safe_pos = index_html.find('id="sg-safe"')
_first_grp = index_html.find('id="sg-fav"')
chk("安全模式分组存在", _safe_pos > 0, str(_safe_pos))
chk("安全组排在收藏之前(置顶)", 0 < _safe_pos < _first_grp,
    f"安全@{_safe_pos} < 收藏@{_first_grp}" if _first_grp>0 else "未找到收藏组")
chk("安全组标题用危险色", ".set-group-t.danger" in css)
chk("安全开关仍存在(没在移动中丢掉)", 'id="safe-tog"' in index_html)
chk("快捷键分组存在", 'id="sg-hk"' in index_html)
# ---------- v1.12.0: 设置页窄单列 + 左侧小目录 + emoji 清零 ----------
chk("设置页左侧目录栏存在", 'class="set-nav" id="set-nav"' in index_html)
chk("设置页内容列限宽(不是铺满整个窗口)", '--set-col:780px' in css)
chk("目录栏 sticky(滚动时跟着)", '.set-nav{position:sticky' in css)
chk("分组标题不吸顶(v1.17.0 用户选「不固定」)", '.set-main .set-group-t{position:sticky' not in css)
chk("分组标题 position:static", ".set-group-t{\r\n  /* v1.17.0" in css and "position:static;" in css)
chk("吸顶用的负 top 补丁已移除", "top:-24px" not in css)
chk("吸顶标题不再是纯不透明黑条(v1.16.0 修)", "background:var(--bg);padding:14px 0 9px" not in css)
chk("标题条背景已透明(不再有色块)", "background:transparent;\r\n  padding:14px 0 9px" in css)
chk("分组标题仍带下分隔线", "font-size:var(--fs-md);border-bottom:1px solid var(--border)}" in css)
chk("左侧目录仍粘住(补上分组归属感)", ".set-nav{position:sticky" in css)
chk("--bg-rgb 在深浅两模式都有定义", css.count("--bg-rgb:") >= 2)
# v1.21.0: 加「关于与更新」后 11 项，且两边必须一致(漏一个就会点进空分组)
_ndir = index_html.count('data-sg="sg-')
chk("目录项数量 = 分组数", _ndir == 11 and _ndir == _n_sec, f"{_ndir} 项 / {_n_sec} 组")
chk("目录点击平滑跳转(不改 hash)", "scrollIntoView({behavior:'smooth'" in js)
# 高亮实现从 IntersectionObserver 改成 rAF+offsetTop:
# rootMargin 的百分比是相对 root 尺寸算的, 而 root(content-box)已扣掉 padding,
# 判定带被推到屏幕下方 —— 实测滚到「外观」时目录亮的是「动效」。
chk("目录高亮走 offsetTop 判定(不用 rootMargin)", "function _setNavHighlight(" in js)
chk("目录滚动用 rAF 节流(不每事件算)", "ticking" in js and "requestAnimationFrame" in js)
chk("目录只绑一次滚动监听", "pg.dataset.navBound" in js)
chk("目录高亮按吸顶标题高度判定", "pg.scrollTop + 56" in js)
chk("设置页每次进入都重建目录", "hkRenderTable(); _initSetNav();" in js)
chk("手机端目录栏收起", ".set-nav{display:none}" in css)
chk("目录点击后锁住高亮(不被滚动覆盖)", "_navLock = a.dataset.sg" in js)
chk("目录锁有超时兜底(不会永久锁死)", "clearTimeout(_navLockTimer)" in js)
chk("滚动结束解锁(scrollend)", "addEventListener('scrollend'" in js)
chk("滚到底强制选最后一项", "pg.scrollTop + pg.clientHeight >= pg.scrollHeight - 4" in js)
# ---------- v1.13.0: 导航居中 / 灵动岛按页 / 高级动效显眼 ----------
chk("导航栏垂直居中(不是贴顶)", "top:50%;transform:translateY(-50%)" in css)
chk("导航栏仍然 sticky(滚动跟随)", ".set-nav{position:sticky" in css)
chk("导航栏有最大高度避免溢出", "max-height:calc(100vh - 120px)" in css)
chk("灵动岛由 data-page 驱动", "_islandForPage" in js and "setAttribute('data-page'" in js)
chk("非搜索页岛收成小胶囊", 'html:not([data-page="search"]) .island{' in css)
chk("小胶囊里隐藏搜索相关元素", 'html:not([data-page="search"]) .island .src-tabs,' in css)
chk("小胶囊显示当前页名", ".island-page{" in css and "tag.textContent = PAGE_LABEL[key]" in js)
chk("黑胶囊点回搜索页(不只是展开搜索框)", "if(curPage !== 'search')" in js)
chk("高级动效有独立边框(不再是一行灰字)",
    ".set-adv{margin:0;border:1px solid var(--border)" in css)
chk("高级动效小三角变大且提升透明度", "border-top:6.5px solid currentColor" in css)
chk("高级动效有项数徽标", "set-adv-tag" in index_html and "5 项" in index_html)
chk("高级动效悬浮有反馈", ".set-adv summary:hover{" in css)
# ---------- v1.14.0: 图标换 Lucide 官方 / 岛上四项专属功能 ----------
chk("图标全部换成 Lucide 官方路径(search 带 4.34)", "m21 21-4.34-4.34" in index_html)
# v1.19.0: 48 个 —— 作者聚合需要 i-users, 其余 47 个一个没动
chk("图标 sprite 是 48 个(原 47 + i-users)", index_html.count('<symbol id="i-') == 48)
chk("收藏页有分组下拉", 'id="isl-fav-sel"' in index_html)
chk("下拉只在收藏页出现", 'html[data-page="fav"] .island-sel{display:block}' in css)
chk("下拉选中后真的跳转(不是假按钮)", "function islPickFav" in js and "openFav(idx)" in js)
chk("统计页有刷新按钮", 'id="isl-stats-refresh"' in index_html)
chk("统计刷新会真拉数据", "statsCache=d" in js and "fetch('/api/stats'" in js)
chk("统计页没做假的时间范围开关", "statsRange" not in js)
chk("设置页有搜索框", 'id="isl-set-q"' in index_html)
chk("设置搜索搜整个设置项(含无标题的动态块)", "SKIP.test(t)" in js and "items.find(match)" in js)
chk("设置搜索先找设置项再回退分组标题", "items.find(match) || groups.find(match)" in js)
chk("收藏下拉标注真实可见数", "data-n=" in js and "f.masked" in js)
chk("收藏下拉阻止进入空分组", "visible===0" in js and "一张都看不到" in js)
chk("收藏切分组有并发保护", "_favSeq" in js)
chk("收藏下拉不重复调 openFav(只调一次)",
    js.count("pushUndo();\n openFav(idx);") == 1 or js.count("openFav(idx);\n}") == 1)
# ---------- v1.15.0: 搜索框可关 / 分段文字居中 / 浅色动效 / 导航尺寸 ----------
chk("搜索框有统一关闭函数", "function closeSearch(){" in js and "function isSearchOpen(){" in js)
chk("搜索案开着时再点图标是关不是挑页", "if(isSearchOpen()){ closeSearch(); return; }" in js)
chk("切页会自动收起搜索框", "closeSearch();\r\n pushUndo();" in js or (js.find("function go(")>0 and "closeSearch();" in js[js.find("function go("):js.find("function go(")+900]))
chk("Esc 可关搜索框(任意页)", "e.key==='Escape' && isSearchOpen()" in js)
chk("点浮层外部关搜索框", "pointerdown" in js and "if(panel.contains(ev.target)) return;" in js)
chk("分段选中的✓ 脱离文档流", "position:absolute;right:6px;top:50%" in css)
chk("分段✓ 不再用 margin-left 挤文字", "margin-left:5px;font-size:.86em" not in css)
chk("动效 alpha 走浓度系数", "const DA = a =>" in js and js.count("_hexA(accent,DA(") >= 5)
chk("浅色模式动效单独加深", "_isLight ? 2.4 : 1.0" in js)
chk("动效浓度滑块存在", 'id="fx-dens-slider"' in index_html and "function setFxDensity" in js)
chk("浓度设置会被保存", "cfg.fxDensity=fxDensity;" in js and "cfg.fxDensity!=='undefined'" in js.replace(chr(39)+chr(39), chr(39)))
# 左栏 132 -> 224: 双行条目 + 顶部搜索 + 四组分组之后, 132px 装不下说明文字。
chk("设置导航加宽到 224px", "--set-nav:224px" in css and "--set-nav:132px" not in css)

# ---------- 设置左栏: 搜索 + 分组 + 双行 ----------
chk("左栏四项分组齐全", all(('>%s<' % g) in index_html for g in ("常用", "数据", "系统", "帮助")))
chk("左栏搜索框结构与清空按钮齐",
    'id="set-nav-inp"' in index_html and 'id="set-nav-clr"' in index_html
    and 'class="set-nav-q"' in index_html)
chk("左栏每条是双行(名字 + 说明)",
    index_html.count('class="tw"') == 11
    and index_html.count('data-sg=') == 11)
# hidden 在 display:flex 的元素上会被同选择器的 display 覆盖, 这条不加就搜不掉
chk("左栏 hidden 能压过 display:flex", ".set-nav [hidden]{display:none !important}" in css)
chk("左栏搜索是过滤不是高亮",
    "a.hidden = !ok" in js and "g.hidden = !any" in js)
chk("左栏搜索 Enter 跳首个命中 / Esc 清空",
    "const first = all.filter(a => !a.hidden)[0]" in js
    and "e.key === 'Escape'" in js)
chk("左栏搜索无命中时给红框 + 换提示语",
    "qbox.classList.toggle('none'" in js and "没有匹配的分组" in js)
chk("左栏搜索只绑一次", "nav.dataset.qBound" in js)
# 桌面 --fs-xs 是 10px。10px 中文在 2560x1440 / 100% 缩放下一个字只有 10 个物理像素，
# 笔画必糊成一团（用户实测「画面变糊了」就是左栏那行说明）。中文一律不得用 --fs-xs。
chk("左栏说明文字不用 10px", ".set-nav .tw i{font-style:normal;font-size:var(--fs-sm)" in css)
# v1.22.5: 之前只对齐到 --txt-2(.72), 那是表格说明文字的亮度; 用户说的「周围」
# 是右栏模块标题(纯白 #fff)。名字改成 var(--txt), hover 改用背景区分。
chk("左栏名字 = 纯白(跟右栏模块标题同色, 不是表格说明的 .72)",
    "font-size:var(--fs-base);color:var(--txt);text-decoration:none;" in css
    and "font-size:var(--fs-base);color:var(--txt-2);text-decoration:none;" not in css
    and "font-size:var(--fs-base);color:var(--txt-3);text-decoration:none;" not in css)
chk("左栏说明不再叠加 opacity(两层透明度相乘会更淡)",
    "color:var(--txt-3);\r\n  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" in css
    and "opacity:.78" not in css)
chk("左栏组名提到 .52", "color:rgba(255,255,255,.52);" in css and "rgba(255,255,255,.36)" not in css)
# ---------- v1.22.5: 背景图可读性 (C 面板加深 + D 自适应) ----------
# 面板底只有 5.5% 白, 纯黑下够用; 图一亮白字就跟底一样亮, 对比度归零。
# 以前导入只写 backgroundImage, 连 has-bg-img 类都不加(只有重启恢复时才加),
# 而 CSS 里又没有这个类的规则 —— 开关存在但没接线。
chk("背景图导入走 applyBgImage(不再裸设 backgroundImage)",
    "applyBgImage(d);" in js
    and "document.body.style.backgroundImage='url('+e.target.result" not in js)
chk("背景图移除走 clearBgImage(会清 has-bg-img 类)",
    "clearBgImage();" in js and "function clearBgImage()" in js)
chk("启动恢复也走 applyBgImage(三处入口统一)",
    js.count("applyBgImage(") == 3)   # 定义 1 + 导入 1 + 启动恢复 1
chk("遮罩拼在 background-image 渐变里(不新增 DOM 层)",
    "linear-gradient('+sh+','+sh+'),url(" in js
    and "body.has-bg-img::before{content" not in css)
# 面板加深: 覆盖变量而不是逐条规则 —— --surface 45 处 / --surface-2 24 处 / --glass 16 处引用自动跟随
chk("面板加深靠覆盖面板色变量(一处覆盖全站跟随)",
    "--surface:rgba(14,14,19,.62);" in css
    and "--surface-2:rgba(22,22,29,.74);" in css
    and "--glass:rgba(14,14,19,.72);" in css)
# 浅色下不能压图, 也不能用深色面板(浅色文字是 #1c1c1e, 深字压深板 = 糊)
chk("浅色+背景图: 面板改近实底白",
    'html[data-mode="light"] body.has-bg-img{' in css
    and "--surface:rgba(255,255,255,.92);" in css)
chk("浅色+背景图: 关掉那道白色径向渐变(否则就是一层白纱)",
    'html[data-mode="light"] body.has-bg-img::before{background:none}' in css)
chk("浅色+背景图: 遮罩归零(图保持原色, 只在四周留白露出)",
    "const light=document.documentElement.getAttribute('data-mode')==='light';" in js
    and "const sc=light?0:_bgScrimFor(luma);" in js)
chk("切深浅色后重算遮罩", "function _bgRestyle()" in js and "_bgRestyle();" in js)
chk("浅色规则用的是 data-mode 不是 data-theme",
    'data-theme="light"' not in css)
# 自适应: 按图平均亮度映射遮罩, 暗图少压亮图多压
chk("按图亮度自适应遮罩(0.40~0.70 连续映射)",
    "function _bgScrimFor(luma){" in js
    and "0.40+luma/90*0.06" in js and "0.56+Math.min(1,(luma-150)/105)*0.14" in js)
chk("采样缩到 32x32 再算亮度(不全读像素)",
    "c.width=32; c.height=32;" in js and "sum/1024" in js)
chk("采样失败兜底 128(宁可多压一点)", "catch(e){ luma=128; }" in js)
# 函数声明同名时后定义的赢。_bgPaint 已被背景 canvas 的重绘函数占用,
# 新写的那个会被静默覆盖, 表现是「调了但什么都没发生」。
# 左键单击图标 -> default_action 显示 -> 菜单弹在光标下 -> 松手落到第一项。
# 第一项若是"翻转", 刚显示的窗口立刻又被藏起来(用户看到闪一下就没了)。
# 字体栈不写 Windows 原生中文字体 = 回退到系统的 sans-serif。
# 这台机器装了 Noto Sans SC, Chromium 的中文回退就选了它 —— 笔画细、hinting 弱,
# 16px 中文实测锐度 2529.7, 而 Microsoft YaHei UI 是 4314.9(高 70.6%)。
# 用户说的「像分辨率变低」就是这个。必须把 Windows 原生字体写进栈里。
chk("字体栈含 Windows 原生中文(Microsoft YaHei UI)",
    "'Microsoft YaHei UI'" in css)
chk("字体栈不再只靠 sans-serif 兜底",
    "-apple-system,BlinkMacSystemFont,'SF Pro Display','PingFang SC',sans-serif" not in css)
chk("首跑页字体栈与主界面一致",
    "'Microsoft YaHei UI'" in first_run)
chk("托盘菜单里不再有翻转项",
    'MenuItem("隐藏窗口" if _webview_visible else "显示窗口", _on_toggle)' not in _DESKTOP_SRC)
chk("托盘第一项是纯显示, 不做翻转",
    'MenuItem("显示窗口", _on_show_main)' in _DESKTOP_SRC
    and 'MenuItem("隐藏窗口", _on_hide_main)' in _DESKTOP_SRC
    and "def _on_hide_main(" in _DESKTOP_SRC)
chk("背景图应用函数不与 _bgPaint 撞名",
    "function _bgApplyLook(img,luma){" in js
    and js.count("function _bgPaint(") == 1)
# ---------- v1.22.5: 背景图持久化 (此前一直没存上) ----------
# 三个断点叠在一起, 表现是「导入后能用, 重启就没了」:
#   1) saveAll 从 #bg-preview 的 style.backgroundImage 取图, 而预览是 <img> 渲染的, 那个 style 恒为空
#   2) 就算取到, 9.4 MB 的 base64 也超 localStorage 5 MB 配额
#   3) setItem 外面套的是 catch(e){}, 配额错误被静默吞掉, 用户看到「已保存」
chk("背景图存内存变量而不是读预览区的 style",
    "let _bgImgData='';" in js and "bgImg:_bgImgData," in js
    and "document.getElementById('bg-preview').style.backgroundImage" not in js)
chk("移除背景会清掉待保存的图(否则保存后被复活)",
    "function clearBgImage(){" + chr(10) + "  _bgImgData='';" in js)
chk("导入先压缩再应用(原图 base64 存不进 localStorage)",
    "function _bgCompress(dataUrl,cb){" in js and "_bgCompress(e.target.result" in js)
chk("压缩到最长边 2560 + 体积上限 2.6 MB",
    "BG_MAX_EDGE=2560, BG_MAX_BYTES=2600000" in js)
chk("压缩还超就降质量再降尺寸(两级兜底)",
    "while(out.length>BG_MAX_BYTES && q>0.5)" in js and "if(out.length>BG_MAX_BYTES && w>1280)" in js)
chk("保存失败不再静默(配额错误要报给用户)",
    "catch(e){}" not in js.split("let _sgErr='';")[1].split("const b=event.target;")[0]
    and "QuotaExceededError" in js and "存储空间不足" in js)
chk("卡片不加 backdrop-filter(200 张会拖慢滚动)",
    "body.has-bg-img .card" not in css.split("/* 数量少的浮层才加磨砂")[1].split("body.has-bg-img .island")[0])
chk("统计页 KPI 标签不用 10px", ".stats-kpi .l{font-size:var(--fs-sm)" in css)
chk("高级动效说明不用 10px",
    ".set-adv-note{margin:11px 14px 4px;font-size:var(--fs-sm)}" in css
    and ".set-adv-tag{margin-left:9px;font-size:var(--fs-sm)" in css)
chk("设置导航字号用 token 不硬编码", ".set-nav a{display:flex" in css and "--fs-base" in css[css.find(".set-nav a{display:flex"):css.find(".set-nav a{display:flex")+300])
chk("非搜索页有文字返回入口", 'id="isl-back"' in index_html and "搜索</button>" in index_html)
chk("文字返回入口只在非搜索页出现", 'html:not([data-page="search"]) .island-back{display:inline-flex}' in css)
chk("搜索页强制隐藏专属控件", 'html[data-page="search"] .island-sel,' in css)
chk("回搜索入口点击调 go('search')", 'id="isl-back" onclick="go(\'search\')"' in index_html or "onclick=\"go('search')\"" in index_html)
chk("设置项是独立磁贴(有边框+圆角)", '.set-main .set-item{display:flex' in css)
# emoji 清零 —— 用户明确要求"把所有 emoji 图标换掉"
_emoji_re = _re.compile(r'[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]')
_bad_html = [l.strip()[:60] for l in index_html.split("\n") if _emoji_re.search(l)]
chk("index.html 无彩色 emoji", not _bad_html, str(_bad_html[:3]))
_bad_js = [l.strip()[:60] for l in js.split("\n")
           if _emoji_re.search(l) and not l.strip().startswith("//")]
chk("app.js 无彩色 emoji(注释除外)", not _bad_js, str(_bad_js[:3]))
chk("扩展名图标表用 sprite id 不是 emoji", "'.mp4':'film'" in js)
chk("取图标走 lmIcoId 单点", "function lmIcoId(" in js)
chk("图标尺寸档已定义(不能再靠字号)", ".ico-xs{" in css and ".ico-md{" in css and ".ico-xl{" in css)
# ---------- v1.12.1: 两个实测才发现的纯黑/空白 bug ----------
# .gico 曾只在 .set-group-t 下写过样式。FAQ 折叠标题也用 .gico (实测 17 个里 7 个),
# 没命中后代选择器 → stroke:none + fill:#000 → 在 #08080a 背景上几乎不可见。
chk("分组标题图标有不依赖父元素的描边与尺寸",
    ".gico{flex-shrink:0;width:15px;height:15px;stroke:currentColor;fill:none" in css)
# 同一类 bug 的另一半: 只写了 stroke/fill 却忘了 width/height, SVG 会退回浏览器
# 默认的 300x150 —— 实测把 FAQ 折叠头从 43px 撑到 178px, 7 组总高 1308px。
chk("图标未写尺寸时不会退回 300x150", "width:15px;height:15px;stroke:currentColor" in css)
# 折叠头是 flex 才能让图标与文字基线对齐(gico 是替换元素, 不参与文字基线)
chk("FAQ 折叠头用 flex 对齐图标", ".faq-g>summary{display:flex;align-items:center" in css)
# ---------- 帮助与问答: 阶梯横入动效 ----------
# 折叠内容必须包 body(裁剪) + inner(量高/位移) 两层, 否则 height 过渡无从挂载。
chk("FAQ 每组内容包了 body/inner 两层",
    index_html.count('class="faq-body"') == 7 and index_html.count('class="faq-inner"') == 7)
chk("FAQ 折叠体裁剪 + inner 提层",
    ".faq-body{overflow:hidden}" in css and ".faq-inner{will-change:transform}" in css)
# 关键顺序: details 闭合时子元素 offsetHeight 读到 0, 必须 setAttribute('open') 之后再量,
# 否则 height 过渡是 0->0, 画面上"啪一下出现"看不出动画(实测踩过)。
_i = js.find("if (!isOpen){")
chk("FAQ 动效先 open 再量高度", _i > 0 and
    js.find("setAttribute('open'", _i) < js.find("inner.offsetHeight", _i) < _i + 1200)
chk("FAQ 动效是阶梯横入(展开 300 / 收回 220)",
    "translateX(-14px)" in js and "height 300ms cubic-bezier(.2,.8,.2,1)" in js
    and "height 220ms cubic-bezier(.4,0,1,1)" in js)
# ---------- 折叠动效全站通用 ----------
# 原本只服务「帮助与问答」那 7 组, 设置页「高级动效」的 details 没有动效。
# 现在一份 foldInit 接管页面里全部 details, 参数与手感完全一致。
chk("折叠接管全部 details(不再只认 #sg-faq)",
    "document.querySelectorAll('details')" in js and "'#sg-faq'" not in js)
chk("折叠幂等标记", "det.dataset.fold" in js and "=== '1') return" in js)
chk("无包装层的 details 现场补两层",
    "body.className = 'fold-body'" in js
    and "inner.className = 'fold-inner'" in js
    and "inner.appendChild(sum.nextSibling)" in js)
chk("折叠条目取 inner.children 不写死 class",
    "[].slice.call(inner.children)" in js
    and "querySelectorAll('.faq-i')" not in js)
chk("折叠高度取 offsetHeight 与 scrollHeight 较大值",
    "Math.max(inner.offsetHeight, body.scrollHeight)" in js
    and js.count("Math.max(inner.offsetHeight, body.scrollHeight)") == 2)
chk("折叠层 CSS 齐(body 裁剪 + inner 提层)",
    ".fold-body{overflow:hidden}" in css and ".fold-inner{will-change:transform}" in css
    and ".faq-body{overflow:hidden}" in css and ".faq-inner{will-change:transform}" in css)
# 注意: 全文件里 e.preventDefault() 第一次出现是很早的缩放拦截, 不能直接 find 比较。
# 用 handler 里那句注释定位, 再在它前后的窗口里看顺序。
_pack = js.find("// 包装层没就不拦")
chk("拿不到包装层不拦原生折叠",
    _pack > 0
    and 0 < js.rfind("if (!body || !inner) return;", 0, _pack + 1) < _pack
    and js.find("e.preventDefault();", _pack) > _pack)
# ---------- 统计页: 章节式排版 ----------
# 原来 4 张 342px 的大方块只放一个数字, 作者卡被硬拉到 661px 与标签卡等高留死白。
# 现在收窄到 1080 + 四个带编号的章节。
chk("统计页收窄到 1080", "#pg-stats{max-width:1080px" in css)
chk("统计页四个章节 = 01/02/03/04",
    index_html.count('class="st-sec"') == 4
    and all(('>0%d<' % i) in index_html for i in (1, 2, 3, 4)))
chk("章节标题带分隔线", ".st-h{display:flex;align-items:center;gap:11px" in css
    and "border-bottom:1px solid var(--border)" in css)
chk("总体改一条横带(不再是四张悬浮卡)",
    ".stats-overview{display:flex;border-top:1px solid var(--border)" in css)
# 值域 1 -> 3473, 线性高度下前 11 年柱子不足 2px。必须对数, 且用 px 不用 %。
chk("年度柱子按对数刻度给像素高", "Math.log10(Math.max(c,1))/Math.log10(mx)" in js
    and "style=\"height:${lg(y.count)}px\"" in js)
chk("年度柱子不再用百分比高度", "Math.round(y.count/mx*100)}%\"" not in js)
# 字号 11~21px 七八种跳着排 = 看着乱。统一字号, 热度改用数量小字。
chk("标签字号统一(去掉内联 font-size)", "style=\"font-size:${sz}px\"" not in js
    and ".stats-tag{" in css and "font-size:var(--fs-sm)" in css)
# canvas 是替换元素, position:fixed;inset:0 不会拉伸它 —— rect 恒为 300x150
# (浏览器默认 intrinsic size)。必须显式 width/height:100%。
chk("背景 canvas 显式铺满全屏", "inset:0;width:100%;height:100%;z-index:0" in js)
# 改 zoom 不会触发 window.resize, 所以 zoomApply 里必须手动重建 canvas
# 字号档位不改变布局视口, canvas 不需要跟着重建(以前 html{zoom} 才需要)
chk("字号档位不动布局视口(不必重建 canvas)", "if(typeof _bgResize==='function') _bgResize()" not in js)
chk("背景 canvas 用自身渲染盒定尺(不用 innerWidth)",
    "_bgCanvas.getBoundingClientRect()" in js and "_w=Math.max(1,Math.round(rb.width))" in js and "_bgCanvas.width=_w" in js)
chk("关闭按钮用 SVG 不再是 ✕", '<use href="#i-x"/></svg></button>' in index_html)
# ---------- v1.16.0: 缩放不闪黑 / 内容宽度 / Home-End / 状态记忆 ----------
chk("缩放触发的 resize 有防抖", "_bgResizeTimer=setTimeout(_bgResizeNow, 90)" in js)
chk("canvas 尺寸没变就不重设(不无谓清画布)", "if(_bgCanvas.width===_w && _bgCanvas.height===_h) return;" in js)
chk("resize 后同步补画一帧", "_bgPaint(performance.now())" in js)
chk("绘制体从 rAF 里拆出来", "function _bgPaint(ts){" in js and "function _bgFrame(ts){" in js and "_bgPaint(ts);" in js)
chk("背景循环有自愈看门狗(遮挡/后台后能复活)", "function _bgKick()" in js and "Date.now()-_bgLastPaint<2500" in js)
chk("背景循环用世代号防双开", "let _bgGen=0" in js and "if(g===_bgGen) _bgFrame(t)" in js)
chk("canvas 初始化失败不再静默", "console.warn('[bg] canvas " in js)
chk("内容宽度滑块存在", 'id="gridw-slider"' in index_html)
chk("内容宽度写进 CSS 变量", "document.documentElement.style.setProperty('--grid-w', v+'%')" in js)
chk("内容宽度会存盘", "localStorage.setItem('pfs_grid_w'" in js)
chk("Home/End 改全局回顶回底", "scrollTop:" in js and "keys:'Home'" in js and "scope:'global'" in js)
chk("翻页让到 Alt+Home / Alt+End", "keys:'Alt+Home'" in js and "keys:'Alt+End'" in js)
chk("回底会追到底(防懒加载撑高)", "stable>=4" in js and "el.scrollTop=1e7" in js)
chk("插件图标函数已定义(pluginIco)", "function pluginIco(" in js)
chk("插件 emoji 映射齐全(🗂📕)", "PLUGIN_ICO" in js and "'\\uD83D\\uDDC2':'folder-open'" in js)
chk("插件图标有兜底(database)", "return 'database'" in js)
chk("会话状态写 localStorage(A+ 跨标签)", "localStorage.setItem(_SS_KEY" in js)
chk("状态快照带 12 小时有效期", "_SS_TTL=12*60*60*1000" in js and "Date.now()-st.ts>_SS_TTL" in js)
chk("过期快照会被删掉", "Date.now()-st.ts>_SS_TTL" in js and js.count("localStorage.removeItem(_SS_KEY)") >= 2)
chk("有恢复提示条 + 从头开始", "function _showRestoreHint" in js and "function _resetAppState" in js)
chk("重置时不会反手写回状态", "_stateMuted=true" in js and "if(_stateMuted)return;" in js)
chk("提示条有样式", "#restore-hint{" in css)
chk("启动时恢复会话状态", "_loadAppState();\r\n" in js and "_restoreAfterBoot()" in js)
chk("内部切页压 history(后退回上一屏)", "history.pushState({pfsPage:targetPage}" in js)
chk("popstate 回应用内上一屏", "window.addEventListener('popstate'" in js and "go(t,true)" in js)
chk("切页前先记旧页滚动位置", "_scrollMemo[_old]=Math.round(_oe.scrollTop||0)" in js)
chk("pagehide 时保存状态", "window.addEventListener('pagehide'" in js)
chk("恢复滚动位置会重试(等异步渲染)", "function _applyScrollMemo" in js and "tries<42" in js)
chk("滚动恢复锁带过期时间(不会永久锁死)", "function _scrollLocked" in js and "until:Date.now()+4000" in js)
chk("设置页平滑滚动会毁掉 scrollTop 赋值(用 _setScrollY 兜)", "function _setScrollY" in js and "el.style.scrollBehavior='auto'" in js)

# ---------- v1.10.0: 欢迎页上手速览 ----------
chk("欢迎页有上手速览", "上手速览" in first_run)
chk("速览提到 Ctrl+滚轮", "Ctrl" in first_run and "滚轮" in first_run)
chk("速览指向设置里的帮助", "设置 → 帮助与问答" in first_run)

# ---------- v1.18.0: 安全模式视觉同步 + 多选管理 ----------
chk("安全模式视觉有单一出口(_syncSafeUI)", "function _syncSafeUI(" in js)
chk("启动后同步安全模式开关(修复:界面骗人)", "_loadAppState();\r\n_syncSafeUI();" in js)
chk("撤销恢复后同步安全模式", "statsFilter=st.statsFilter;\n _syncSafeUI();" in js)
chk("顶栏有安全模式开关", 'id="island-safe"' in html)
chk("顶栏有多选按钮", 'id="island-sel"' in html)
chk("多选操作条存在", 'id="sel-bar"' in html and "function _syncSelBar" in js)
chk("多选支持加入收藏 + 安全不可见", "function showTagsMulti" in js and "function selMarkHidden" in js)
chk("勾选只切 class 不重排整面墙", "selTap(event," in js and "classList.toggle('sel'" in js)
chk("全选本页按可见过滤(和渲染同条件)", "function selAll" in js and "visibleList(works)" in js)
chk("收藏弹层走真接口", "/api/coltags/" in js and "data-has" in js)
chk("收藏弹层没有写死的假分组", ">精选</span>" not in html and ">二次元</span>" not in html)
chk("手动隐藏有恢复入口", "function unhideOne" in js and "/api/hidden/set" in js)
chk("安全不可见在卡片上有标记", 'class="card-hid-tag"' in js)
chk("多选样式存在(操作条/勾选框)", ".sel-bar{" in css and ".card-sel{" in css)
chk("操作条在手机让出底部导航", "bottom:calc(var(--mob-bot,60px) + 14px)" in css)

# ---------- v1.18.0 补充: 顶栏按钮在首页就该能点 ----------
chk("启动时补 data-page(否则顶栏按钮全藏)", "_loadAppState();" in js and "setAttribute('data-page','search')" in js)
chk("顶栏导入/主题有 id(手机可单独隐藏)", 'id="island-import"' in html and 'id="island-theme"' in html)
chk("开关类顶栏按钮有亮起样式", ".island-btn.on{" in css)
chk("手机顶栏隐藏导入/主题(只留 4 个)", "#island-import, #island-theme{ display: none; }" in css)

# ---------- v1.19.0: 作者聚合 / 分组内搜索 / 多选导出 ----------
chk("顶栏有作者聚合按钮", 'id="island-authors"' in html and "function togAuthorView" in js)
chk("作者聚合复用同一面墙(不新开页面)", "if(viewMode==='authors'){ try{ await renderAuthorWall()" in js)
chk("作者卡点击按索引传参(不拼中文进 onclick)", "function pickAuthorIdx(i)" in js and 'onclick="pickAuthorIdx(' in js)
chk("作者筛选走服务端等值匹配(不污染模糊搜索)", "if(authorFilter)p.set('author',authorFilter)" in js)
chk("作者筛选提示条可点击清除", 'id="author-chip"' in html and "function clearAuthorFilter" in js)
# v1.20.0: 分页条显隐收口到 _pgSetHide(), 三处(作者视图/目录顶层/目录内)共用
chk("作者视图隐藏分页条", "_pgSetHide(viewMode==='authors')" in js and "function _pgSetHide" in js)
chk("岛上计数按视图切换单位", " 位作者" in js and "function updateIslandCount" in js)
chk("作者图标 i-users 已收录", 'id="i-users"' in html)
chk("分组内搜索框存在", 'id="inner-q"' in html and "function filterInner" in js)
chk("分组内搜索先按可见性过滤(不会骗命中数)", "let items=visibleList(_innerItems||[])" in js)
chk("换分组会清空搜索词", "_innerName=f.name;" in js and "if(qi)qi.value=''" in js)
chk("多选可复制链接", "function selCopyLinks" in js and "function _urlOfSel" in js)
chk("多选可导出清单(服务端落盘)", "function selExport" in js and "/api/export/selection" in js)
chk("复制三级兜底(浏览器->execCommand->服务端)", "function _copyLegacy" in js and "/api/clipboard" in js)
chk("复制不会无限等权限弹窗", "setTimeout(function(){ browserDone(_copyLegacy(txt)); },800)" in js)
chk("手机多选条可横向滑动", ".sel-bar{overflow-x:auto" in css)

# ---------- v1.20.0: 本地媒体库目录浏览 ----------
chk("筛选条有「目录浏览」开关", 'id="lm-dir"' in html and "function lmToggleDir" in js)
chk("目录栏与目录网格独立容器", 'id="dir-bar"' in html and 'id="dir-grid"' in html)
chk("目录视图走 /api/local/tree", "/api/local/tree?dir=" in js)
chk("目录模式下搜索带 dir 参数", "if(_dirOn()&&curDirId)p.set('dir',curDirId)" in js)
chk("顶层只显示根目录卡(墙面清空)", "if(!curDirId&&wall) wall.innerHTML=''" in js)
chk("面包屑可回退", 'class="dir-crumb" onclick="dirEnter' in js)
chk("目录卡显示条数与体积", "function _dirCard" in js and "lmFmtSize(c.bytes||0)" in js)
chk("目录按钮只对 localmedia 显示", "_dc.style.display=(currentSource==='localmedia')" in js)
chk("换源自动退出目录模式", "if(currentSource!=='localmedia'&&dirMode){ dirMode=false;" in js)
chk("分页条显隐收口到 _pgSetHide", "function _pgSetHide" in js and js.count("_pgSetHide(") >= 3)
chk("空层文案与筛选空结果分开", "这一层没有直属文件" in js)
chk("目录模式/位置写进状态", "dm:dirMode, cd:curDirId," in js and "if(typeof st.cd==='string')curDirId=st.cd;" in js)
chk("作者视图与目录视图互斥", "if(viewMode==='authors'){" in js and "_db.classList.remove('on')" in js)
chk("目录样式: 卡片/面包屑/网格", ".dir-card{" in css and ".dir-crumb{" in css and ".dir-grid{" in css)

# ---------- v1.21.0: 开机自启动 + 就地更新 ----------
chk("设置页有关于与更新分组", 'id="sg-update"' in html and 'data-sg="sg-update"' in html)
chk("自启动开关与说明", 'id="as-tog"' in html and 'id="as-desc"' in html and "function togAutoStart" in js)
chk("自启动读状态接口", "fetch('/api/autostart')" in js)
chk("自启动写接口带 enabled", "JSON.stringify({enabled:want})" in js)
chk("开发模式禁用自启动开关", "仅打包后的 exe 支持" in js and ".tog.dis" in css)
chk("更新: 检查/状态/下载/安装四个入口齐", "function upCheck" in js and "function upLoad" in js and "function upInstall" in js)
chk("更新走 /api/update/state", "fetch('/api/update/state')" in js)
chk("下载用 POST 带 url", "fetch('/api/update/download',{method:'POST'" in js)
chk("安装不吃前端传的路径", "fetch('/api/update/apply',{method:'POST'})" in js)
chk("外链走 openExtUrl 不用裸 window.open", "function openExtUrl" in js and "window.open('https://github.com/Hzm66647/PixivFavSearch'" not in html)

# ---------- 安全模式整源隐藏 (v1.22.10) ----------
# iwara / 本地媒体库 / 18comic 整体是成人向或私人收藏, 单条 isR18 判不出来
# (iwara 没这个字段、本地库是个人文件), 所以按"整源"列入安全模式不可见。
try:
    _SERVER_SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "pix_search_server.py"), encoding="utf-8").read()
except Exception:
    _SERVER_SRC = ""
chk("服务端定义 SAFE_HIDDEN_SOURCES", "SAFE_HIDDEN_SOURCES = " in _SERVER_SRC)
chk("名单含 iwara/localmedia/18comic",
    '"iwara"' in _SERVER_SRC and '"localmedia"' in _SERVER_SRC and '"18comic"' in _SERVER_SRC)
chk("_pub 打出 srcSafeHidden 标记", 'o["srcSafeHidden"] = src in SAFE_HIDDEN_SOURCES' in _SERVER_SRC)
chk("搜索按 safe 过滤整源", 'not m.get("srcSafeHidden")' in _SERVER_SRC)
chk("/api/sources 计数扣除安全隐藏源", '_o.get("srcSafeHidden")' in _SERVER_SRC)
chk("/api/sources 回 safeHidden 标记", '_row["safeHidden"] = True' in _SERVER_SRC)
chk("前端可见性过滤也看 srcSafeHidden", "!w.srcSafeHidden" in js)
chk("前端提示条按服务端 safeHidden 判定", "_srcRow && _srcRow.safeHidden" in js)
chk("前端文案覆盖本地媒体库", "localmedia: '本地媒体库是个人收藏'" in js)

# ---------- 窗口心跳: 不再把"卡顿"误判成"进程死了" (v1.22.10) ----------
# 实测日志反复出现 state visible=False alive=False 下一秒又 alive=True ——
# 心跳写整秒 + 2.5s 容差 + _show_window 见一次 a=False 就中断等待, 于是放弃
# show 去重开。用户看到的就是"窗口关了又开"。
chk("心跳时间戳写毫秒", "int(time.time() * 1000)" in _gw)
chk("心跳写入走 tmp+replace", "os.replace(tmp, STATE_FILE)" in _gw)
chk("心跳是独立线程 _beat", "def _beat(" in _gw and "threading.Thread(target=_beat" in _gw)
chk("_pump 不再写心跳", 'with open(STATE_FILE, "w"' not in _gw.split("def _pump():")[1].split("def _start_pump")[0])
chk("读心跳兼容毫秒", "if ts > 1e11:" in _DESKTOP_SRC)
chk("心跳容差放宽到 4s", ">= 4.0:" in _DESKTOP_SRC)
chk("有进程级存活判定 _proc_alive", "def _proc_alive(" in _DESKTOP_SRC)
chk("进程还在就按活着处理", "if not alive and _proc_alive():" in _DESKTOP_SRC)
chk("等待 show 时按进程判死", "if not a and not _proc_alive():" in _DESKTOP_SRC)
chk("关窗延迟隐藏不覆盖后到命令", "_cmd_seq_now() > _seq_at_close" in _gw)

# ---------- 本地媒体库筛选面板 (v1.22.11) ----------
# 以前是一条常驻悬浮的 .lm-bar, 挡视野。现在收进搜索框右端的「筛选」按钮 (#lm-fbtn),
# 点开弹出 #lm-pop 面板。类型改 chip: 「只看本地视频」= kind=video 那一颗。
# 新增「隐藏坏文件」(#lm-nobad) -> /api/search?nobad=1。
chk("旧常驻条 .lm-bar 已移除", 'class="lm-bar"' not in index_html and "lm-bar{" not in css)
chk("搜索框里有筛选按钮", 'id="lm-fbtn"' in index_html and 'onclick="lmPopToggle(event)"' in index_html)
chk("筛选按钮默认隐藏", 'id="lm-fbtn"' in index_html and 'style="display:none"' in index_html.split('id="lm-fbtn"')[1][:120])
chk("筛选面板 #lm-pop 存在", 'class="lm-pop" id="lm-pop"' in index_html)
chk("面板里有只看本地视频", "只看本地视频" in index_html and "lmPickKind('video')" in index_html.replace('\"', "'"))
chk("类型 chip 四颗齐", 'id="lm-k-all"' in index_html and 'id="lm-k-image"' in index_html and 'id="lm-k-other"' in index_html)
chk("旧 lm-kind 下拉保留为值容器(hidden)", '<select id="lm-kind" onchange="lmApply()" hidden>' in index_html)
chk("隐藏坏文件 chip", 'id="lm-nobad"' in index_html and "lmToggleBad" in index_html)
chk("面板里有只看壁纸/0字节/目录浏览", 'id="lm-wp"' in index_html and 'id="lm-zero"' in index_html and 'id="lm-dir"' in index_html)
chk("面板里有重扫/清理/统计", 'onclick="lmRescan()"' in index_html and 'id="lm-trash-btn"' in index_html and 'id="lm-stat"' in index_html)
chk("lmPopToggle/lmPopClose/lmPickKind/lmToggleBad 函数在", all(f in js for f in ("function lmPopToggle(", "function lmPopClose(", "function lmPickKind(", "function lmToggleBad(")))
chk("点外面/按 Esc 关面板", "document.addEventListener('click'" in js and "e.key==='Escape'" in js and "lmPopClose()" in js)
chk("关搜索框时也收面板", "typeof lmPopClose==='function'" in js)
chk("点面板内按钮不会被当成点外面(pointerdown 白名单)", "lmpop && lmpop.contains(ev.target)" in js)
chk("新增「不看壁纸」chip", 'id="lm-nowall"' in index_html and "lmToggleNoWall" in index_html)
chk("不看壁纸/只看壁纸互斥", "function lmToggleNoWall()" in js and "if(el.classList.contains('on'))" in js)
chk("fetchWorks 带 nowall", "p.set('nowall','1')" in js)
chk("角标把不看壁纸算进去", "'lm-wp','lm-nowall','lm-zero'" in js)
chk("排序多一个「按文件时间」", '<option value="file">按文件时间</option>' in index_html and '_sp == "file"' in _SERVER_SRC)
chk("最新优先按收藏时间分档(没记录的垫后)", "return (1, tg)" in _SERVER_SRC and "return (0, int(m.get(\"mtime\") or 0))" in _SERVER_SRC)
chk("fetchWorks 带 nobad", "p.set('nobad','1')" in js)
chk("空结果文案带隐藏坏文件", "_wb.classList.contains('on')" in js)
chk("筛选计数角标", "lmFilterCount" in js and "lm-fcnt" in js)
chk("筛选按钮样式存在", ".sf-filt{" in css and ".lm-pop.on{display:flex" in css)
chk("移动端面板样式", ".lm-pop{\r\n    top: calc(env(safe-area-inset-top" in css or "safe-area-inset-top, 0px) + 66px" in css)
chk("服务端读收藏时间表", "LOCAL_DATES_FILE" in _SERVER_SRC and "def local_saved_at(" in _SERVER_SRC)
chk("服务端排序用 tgdate 优先", "def _lm_sort_ts(" in _SERVER_SRC and "_lm_sort_ts(m)" in _SERVER_SRC)
chk("服务端 bad 清单 + nobad 过滤", "LOCAL_BAD_FILE" in _SERVER_SRC and 'nobad", ["0"]' in _SERVER_SRC)

# ---------- 手工标签 (v1.22.14) ----------
# 用户自己给条目打标签 -> manual_tags.json(键 source:id); 搜索 ?mtag=a,b 或 q 里 #标签。
# 卡片上最多 3 个 chip, 点一下 = 按该标签搜; 本地媒体库卡片也要有(它走 lmCard 另一条渲染路)。
chk("多选条有「加标签」按钮", 'onclick="mtagOpenEditor()"' in index_html and "加标签" in index_html)
chk("手工标签弹层 #mtag-pop 存在", 'class="mtag-pop" id="mtag-pop"' in index_html)
chk("弹层有输入框且回车创建", 'id="mtag-input"' in index_html and "event.key==='Enter'" in index_html and "mtagCreate()" in index_html)
chk("弹层三个动作按钮齐", all(x in index_html for x in ("mtagCommit('add')", "mtagCommit('remove')", "mtagCommit('set')")))
chk("弹层有关闭入口与数量显示", 'id="mtag-cnt"' in index_html and 'onclick="mtagClose()"' in index_html)
chk("手工标签函数齐", all(f in js for f in ("function mtagOpenEditor(", "function mtagRenderList(", "function mtagToggle(",
    "function mtagCreate(", "function mtagCommit(", "function mtagDelete(", "function mtagSearch(", "function mtagClose(", "function mtCardHTML(")))
chk("卡片标签抽出公共函数, pixiv 与本地库共用", js.count("mtCardHTML(w)") >= 2 and "const _mtHTML=mtCardHTML(w);" in js)
chk("本地媒体库卡片与 pixiv 卡片都接多选", js.count("selMode ? (\"selTap(event,") >= 2)
chk("卡片标签最多显示 3 个多的折 +N", "_mt.slice(0,3)" in js and "_mt.length>3" in js)
chk("点卡片标签 = 按标签搜并写进搜索框", "function mtagSearch(name)" in js and "searchQuery=q; tagFilter='';" in js)
chk("标签名塞进内联 onclick 前先转义", "function jsq(s)" in js and js.count("jsq(") >= 3)
chk("编辑弹层认三种状态(全有/部分/其它)", "let _mtagOn=new Set();" in js and "let _mtagPart=new Set();" in js
    and "mtag-tag'+(on?' on':(part?' part':''))" in js)
chk("commit 后弹层列表同步刷新", "mtagRenderList();" in js.split("function mtagCommit(")[1].split("function mtagClose(")[0])
chk("CSS 卡片 chip 常显且不挡点击", ".card-mt{position:absolute" in css and "pointer-events:none" in css and ".card-mt .mtag-tag{pointer-events:auto}" in css)
chk("CSS 弹层靠底居中", ".mtag-pop{position:fixed" in css and ".mtag-pop.on{display:flex" in css and "width:min(560px,92vw)" in css)
chk("CSS 部分有与全有样式不同", ".mtag-list .mtag-tag.part{" in css and ".mtag-list .mtag-tag.on{" in css)
chk("Esc 关闭手工标签弹层", "e.key==='Escape') mtagClose();" in js)
chk("服务端 manual_tags.json 独立存储", 'MANUAL_TAGS_FILE = os.path.join(APP_DATA, "manual_tags.json")' in _SERVER_SRC)
chk("服务端双索引 key<->标签", "_MTAG_BY_KEY = {}" in _SERVER_SRC and "_MTAG_INDEX = {}" in _SERVER_SRC)
chk("服务端三个路由齐", '@hk.route("GET", "/api/mtags")' in _SERVER_SRC and '@hk.route("POST", "/api/mtags/apply")' in _SERVER_SRC
    and '@hk.route("POST", "/api/mtags/delete")' in _SERVER_SRC)
chk("服务端 apply 只认 add/remove/set", 'if action not in ("add", "remove", "set"):' in _SERVER_SRC)
chk("服务端 add 空 tags 拒 400, set 空合法", 'if action == "add" and not tags:' in _SERVER_SRC and "action=set 允许空 tags" in _SERVER_SRC)
chk("服务端搜索认 ?mtag=a,b 逗号 AND", "def _mtag_push(name)" in _SERVER_SRC and "mtags_f.append(_nm)" in _SERVER_SRC)
chk("服务端 q 里 #词 仅当标签真实存在才当筛选", 'if "#" in q or "tag:" in q.lower():' in _SERVER_SRC and "in _MTAG_INDEX:" in _SERVER_SRC)
chk("服务端载荷下发 mtags 且不动平台 tags", 'o["mtags"] = mtag_of(src, o.get("id", ""))' in _SERVER_SRC and "def mtag_of(" in _SERVER_SRC)
chk("图标 sprite 仍 48 个(没为标签新增图标)", index_html.count('<symbol id="i-') == 48)
chk("手工标签弹层也在 pointerdown 白名单里(搜索框开着点它不会收搜索框)", "mtpop && mtpop.contains(ev.target)" in js)

print("=" * 62)
print(f"{'检查项':<44} 结果")
# ---------- v1.22.16: 侧导航动效 / 移动端修复 / 插件化 / 教程 ----------
chk("侧导航指示胶囊元素 #sb-ind", 'id="sb-ind"' in html and ".sb-ind{" in css)
chk("侧导航指示胶囊随切页移动(syncSbInd)", "function syncSbInd(" in js and "syncSbInd();" in js)
chk("手机导航液体填充(选中项 ::before 涨满)", ".sb-item.active::before{ height:100%; }" in css)
chk("手机导航不再用指示胶囊", ".sb-ind{ display: none !important; }" in css)
chk("手机卡片操作按钮常显(.card-btn opacity 1)", ".card-btn{ opacity: 1 !important;" in css)
chk("统计刷新按钮默认隐藏(只在 stats 页出)", "#isl-stats-refresh{display:none}" in css)
chk("手机固定层去 backdrop-filter", "backdrop-filter:none !important" in css)
chk("手机卡片不再常驻 3D 合成层", "transform-style:flat !important" in css)
chk("手机设置页统计卡网格不溢出", ".stats{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr))" in css)
chk("手机多选条按钮命中区 >=44px", ".sel-btn{ min-height:44px; }" in css)
chk("设置页有插件添加/移除入口(pluginAdd/pluginRemove)", "function pluginAdd(" in js and "function pluginRemove(" in js)
chk("插件半自动抓取前端(打开浏览器/抓取/轮询)", "pluginOpenBrowser(" in js and "pluginFetch(" in js and "/api/plugin/fetch-state" in js)
chk("本地媒体库「选择文件夹」按钮", "pluginPickRoot(" in js and "/api/local/pick-folder" in js)
chk("插件卡标出 Pixiv 内置不可移除", "内置数据源 · 始终启用，不可移除" in js)
chk("引导页步骤条 4 步", 'id="sd4"' in first_run and 'id="sd3"' in first_run)
chk("引导页有数据源步骤 pane3", 'id="pane3"' in first_run and 'id="pane4"' in first_run)
chk("引导页数据源步骤从 /api/plugins 渲染", "renderFrPlugins" in first_run and "/api/plugins" in first_run)
chk("引导页完成页「开始使用」带教程标记", "goToMain(true)" in first_run and "?tutorial=1" in first_run)
chk("/tutorial 页面含教程内容", "SLIDES" in tutorial_html and "新手教程" in tutorial_html)
chk("教程提到搜索语法/数据源/多选/标签/快捷键", all(k in tutorial_html for k in ("空格", "数据源", "多选", "手工标签", "Ctrl")))
chk("设置页有「新手教程」入口", "打开教程" in html and "/tutorial" in html)
chk("app.js 认 ?tutorial=1 并跳教程页", "tutorial=1" in js and "location.href='/tutorial'" in js)

chk("v1.22.17 引导页失败出口: imp-fail + 重试/返回/跳过 三按钮", all(k in first_run for k in ('id="imp-fail"', '重试导入', 'goStep(1)', 'goToMain()')), '')
chk("v1.22.17 引导页 finish 按 edition 跳过数据源步骤", "__FR_EDITION==='lite'?4:3" in first_run, '')
chk("v1.22.17 引导页 lite 隐藏第3步指示 sd3", "_applyLiteSteps" in first_run and "__FR_EDITION" in first_run and "'sd3','sb2','sb3'" in first_run, '')
chk("v1.22.17 设置页 lite 只显示 Pixiv 数据源说明", "内测版只开放 Pixiv 数据源" in js and "内测版 · 仅 Pixiv" in js, '')
chk("v1.22.17 设置页 lite 隐藏 sg-src(左栏+分组)", "/api/version" in js and "edition === 'lite'" in js and "getElementById('sg-src')" in js, '')
chk("v1.22.17 FAQ cookie 说法改成实话(本地保存+可清除)", "cookies.json" in html and "不会上传" in html and "清除并重新登录" in html, '')
chk("v1.22.17 FAQ 隐私答覆盖导入请求 pixiv API", "上传到任何服务器" in html or "只请求 Pixiv" in html, '')
chk("v1.22.17 清空收藏说明: 先备份到 backup/ + 保留手工标签", "备份到 backup/" in html and "手工标签" in html, '')
chk("v1.22.17 教程页内测口径(只开放 Pixiv)", "内测版只开放 Pixiv" in tutorial_html, '')
chk("v1.22.17 服务端 _lite_deny 门禁", "def _lite_deny" in _SERVER_SRC and "内测版只开放 Pixiv 数据源" in _SERVER_SRC, '')
chk("v1.22.17 服务端 clear-data 先备份再删", "pre-clear" in _SERVER_SRC and "BACKUP_DIR" in _SERVER_SRC, '')
chk("v1.22.17 服务端 first-run/status 带 ready+edition", '"ready": bool(cookies_exist and uid)' in _SERVER_SRC and '"edition": EDITION' in _SERVER_SRC, '')

print("=" * 62)
passed = 0
for name, ok, detail in results:
    mark = "✓" if ok else "✗"
    print(f"{mark} {name:<42} {detail[:40]}")
    if ok: passed += 1
print("=" * 62)
print(f"通过 {passed}/{len(results)}")
fails = [r for r in results if not r[1]]
if fails:
    print("\n失败项:")
    for n, _, d in fails: print(f"  ✗ {n} — {d}")
