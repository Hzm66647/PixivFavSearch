"""local_media.py - PixivFavSearch 的「本地媒体库」数据源后端

定位: 纯标准库 + Pillow。被 pix_search_server.py import 调用。
只做四件事:
    1) 扫描本地目录 -> 元数据列表(不读文件内容, 只 stat)
    2) 路径安全校验(防 ../ 穿越)
    3) 生成缩略图(图片用 Pillow, 视频用 ffmpeg 抽首帧)
    4) 删除文件 = 只进回收站(绝不永久删除)

设计原则:
    * 所有公开函数都不裸抛异常(参数类型明显非法时才抛 ValueError),
      因为调用方是 HTTP 处理线程, 一个异常就会把服务打挂。
    * 不引入 requests / aiohttp 之类的第三方 HTTP 库(本模块也不需要联网)。
    * Windows 优先: 子进程一律 CREATE_NO_WINDOW, 避免 pythonw 下弹黑框。
"""

import os
import sys
import hashlib
import shutil
import subprocess
import tempfile
import time

# ---------------------------------------------------------------- stdio 兜底
# 真 pythonw (GUI 无控制台) 下 sys.stdout / sys.stderr 是 None,
# 任何 print() 都会 AttributeError。这里兜底到 os.devnull, 保证本模块
# 单独被 pythonw 拉起做自测时也不会崩。
try:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout
except Exception:
    pass

# ---------------------------------------------------------------- 常量
# 默认扩展名 -> kind 映射表。调用方可以传自己的 exts 覆盖。
DEFAULT_EXTS = {
    "video": [
        ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
        ".ts", ".mpg", ".mpeg", ".rmvb", ".rm", ".3gp", ".vob", ".asf",
    ],
    "image": [
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff",
        ".avif", ".heic", ".heif", ".ico", ".jfif", ".psd",
    ],
}

# Windows 下隐藏子进程黑框; 非 Windows 上该常量不存在, 用 getattr 兜出 0。
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0

# 视频抽帧/回收站操作用到的超时(s)
_FFMPEG_TIMEOUT = 20
_PS_TIMEOUT = 30


# ================================================================ 内部工具
def _make_id(abs_path):
    """id = sha1(绝对路径 utf-8)[:16]

    为什么用哈希而不是直接用路径:
      * id 要出现在前端 URL / JSON 里, 不能泄露用户的真实磁盘路径;
      * 同一文件多次扫描必须得到同一个 id(哈希是纯函数, 天然稳定);
      * 16 位十六进制 = 64bit, 千~百万量级碰撞概率可忽略。
    Windows 下路径大小写不敏感, 同一文件可能被扫成 "D:\\A" 和 "d:\\a",
    用 normcase 归一, 保证 id 一致。
    """
    key = os.path.normcase(abs_path).encode("utf-8", "replace")
    return hashlib.sha1(key).hexdigest()[:16]


def _build_ext_map(exts):
    """{"video": [".mp4"], ...} -> {".mp4": "video", ...}

    反向索引 + 全部小写, 这样判断 kind 就是一次 dict.get, O(1),
    扫描几千个文件时这点很重要。
    """
    src = DEFAULT_EXTS if not exts else exts
    m = {}
    try:
        for kind, lst in src.items():
            # 容忍调用方写成 {"video": ".mp4"} —— 字符串会被逐字符迭代, 必须先包成 list
            if isinstance(lst, str):
                lst = [lst]
            for e in (lst or []):
                if not isinstance(e, str):
                    continue
                e = e.strip().lower()
                if not e:
                    continue
                if not e.startswith("."):
                    e = "." + e          # 容忍调用方写成 "mp4"
                m[e] = str(kind)
    except Exception:
        return _build_ext_map(None)
    return m


def _ensure_parent(out_path):
    """缩略图输出可能落在还不存在的子目录里, 先建目录。"""
    try:
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        return True
    except OSError:
        return False


def _remove_quiet(path):
    """静默删文件(只用于清理自己刚写的半成品缩略图, 不碰用户素材)。"""
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def _decode(b):
    """子进程输出兜底解码。

    Windows 中文环境下 PowerShell 的 stdout 可能是 GBK/ANSI,
    直接 utf-8 解码会炸。所以优先 utf-8, 失败再退本地代码页,
    两次都用 errors="replace" —— 宁可出现几个 '?' 也不能抛异常。
    """
    if b is None:
        return ""
    if isinstance(b, str):
        return b
    try:
        return b.decode("utf-8", "replace")
    except Exception:
        pass
    try:
        import locale
        return b.decode(locale.getpreferredencoding(False) or "mbcs", "replace")
    except Exception:
        return b.decode("utf-8", "replace")


# ================================================================ 【1】扫描
# 下载中的半成品一律不算媒体文件。
# 为什么必须排除: 下载器会在目标目录边下边写 s.mp4.tmp, 扫描器如果把它当条目,
# 本地库会冒出一堆"看起来能点、点开就报错、几分钟后自己消失"的幽灵条目。
_PARTIAL_SUFFIXES = (".tmp", ".part", ".partial", ".crdownload", ".download",
                     ".!ut", ".aria2", ".td", ".tdpart", ".!qb", ".文件")

# ---------------------------------------------------------------- Wallpaper Engine 元数据
# Steam 创意工坊的壁纸(431960)每个都单独一个目录, 目录里有 project.json:
#   {title, description, file, type, preview, tags, contentrating, workshopid}
# 视频文件名常常是 "15v3-1080p.mp4" 这种完全看不出内容的东西, 而 title 才是
# 用户在 Wallpaper Engine 里看到的那句话 —— 本地库里必须用它当标题才搜得到。
# 目录里还可能带 preview.jpg/gif/png, 可以直接当卡片缩略图(比 ffmpeg 抽帧快点也准)。
_PROJECT_JSON = "project.json"
_PREVIEW_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")


def read_project_meta(dir_path, _cache=None):
    """读目录下的 project.json, 返回归一化元数据; 没有/坏掉就返回 None。

    返回键: title / desc / tags / preview(绝对路径) / type / contentrating / file / workshopid
    绝不抛异常: 元数据只是让标题好看一点, 读不到就退回文件名。
    """
    try:
        if not isinstance(dir_path, str) or not dir_path:
            return None
        if _cache is not None and dir_path in _cache:
            return _cache[dir_path]
        p = os.path.join(dir_path, _PROJECT_JSON)
        meta = None
        if os.path.isfile(p):
            import json as _json
            try:
                with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                    raw = _json.load(f)
            except Exception:
                raw = None
            if isinstance(raw, dict):
                title = raw.get("title")
                desc = raw.get("description")
                tags = raw.get("tags")
                tags = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
                # preview 字段只是文件名; 也允许它缺失, 直接扫目录兜底
                prev = ""
                pv = raw.get("preview")
                if isinstance(pv, str) and pv.strip():
                    cand = os.path.join(dir_path, pv.strip())
                    if os.path.isfile(cand):
                        prev = cand
                if not prev:
                    try:
                        for e in os.scandir(dir_path):
                            n = e.name.lower()
                            if n.startswith("preview") and n.endswith(_PREVIEW_EXTS) and e.is_file():
                                prev = e.path
                                break
                    except OSError:
                        pass
                meta = {
                    "title": title.strip() if isinstance(title, str) and title.strip() else "",
                    "desc": desc.strip() if isinstance(desc, str) else "",
                    "tags": tags,
                    "preview": prev,
                    "type": str(raw.get("type") or "").lower(),
                    "contentrating": str(raw.get("contentrating") or "").lower(),
                    "file": str(raw.get("file") or ""),
                    "workshopid": str(raw.get("workshopid") or os.path.basename(dir_path.rstrip("\\/"))),
                }
        if _cache is not None:
            _cache[dir_path] = meta
        return meta
    except Exception:
        return None

def scan_roots(roots, recursive=False, exts=None, max_depth=None):
    """扫描目录列表, 返回 (items, stats)。

    参数
        roots     : 目录绝对/相对路径列表(str)
        recursive : 是否深入子目录
        exts      : {"video":[".mp4"], "image":[".jpg"]}; None 用内置默认表
        max_depth : 最多下钻几层(None = 不限制)。壁纸工坊那种"每个作品一个
                    目录、文件全在目录里、目录下还有一堆 .pkg/.tex 杂项"的结构,
                    用 max_depth=1 就能只扫作品目录、不碰里面的垃圾, 快十几倍。

    返回
        items: [ {id,title,path,size,mtime,ext,kind,zero,author}, ... ]
               已按 id 去重(重叠 root), 按 mtime 降序(最新在前)。
        stats: {total,bytes,zero,exts,roots,scanned_ms,errors}

    实现要点
        * 用 os.scandir 而不是 os.walk: scandir 的 DirEntry 带缓存好的 stat
          信息(Windows 上直接来自目录枚举结果), 一次系统调用就能拿到
          size/mtime, 不做额外 stat —— 这是千条量级 <50ms 的关键。
        * 递归自己用栈(迭代)实现, 不用函数递归: 目录层级极深时函数递归会
          爆栈(RecursionError), 栈是自己管的 list 就没这个问题。
        * 符号链接一律跳过: 既防死链循环, 也防一个链接把整个 C 盘拖进来。
        * 任何 OSError(权限不足/文件正在被删/长路径)只跳过该项, 绝不中断整次扫描,
          但目录级的失败会记进 stats["errors"], 方便前端提示。
    """
    t0 = time.perf_counter()

    if not isinstance(roots, (list, tuple)):
        raise ValueError("roots 必须是路径列表")
    for r in roots:
        if not isinstance(r, str):
            raise ValueError("roots 的每一项必须是 str")

    ext_kind = _build_ext_map(exts)
    # max_depth 本身就是"要往下走几层"的意思: 给了 max_depth 就不必再要求
    # recursive=True, 否则调用方写 {"path":..., "max_depth":1} 会得到 0 条(坑过一次)。
    _mdepth = None
    if max_depth is not None:
        try:
            _mdepth = int(max_depth)
        except (TypeError, ValueError):
            _mdepth = None
    descend = bool(recursive) or (_mdepth is not None and _mdepth > 0)

    items = []
    seen = set()            # id 去重: 多个 root 互相包含时同一个文件只留第一次出现
    meta_cache = {}         # {目录绝对路径: project.json 元数据 or None}
    errors = []
    used_roots = []
    ext_count = {}
    total_bytes = 0
    zero_count = 0

    for root in roots:
        try:
            # 先做一次 realpath/abspath 归一, 这样 stats["roots"] 里是好用的绝对路径
            root_abs = os.path.abspath(root)
            if not os.path.isdir(root_abs):
                errors.append({"root": root, "err": "目录不存在或不是目录"})
                continue
            if os.path.islink(root_abs):
                errors.append({"root": root, "err": "root 是符号链接, 已跳过"})
                continue
        except OSError as e:
            errors.append({"root": root, "err": "%s: %s" % (type(e).__name__, e)})
            continue

        used_roots.append(root_abs)

        # 显式栈(迭代)DFS, 元素是 (目录绝对路径, 当前深度)
        stack = [(root_abs, 0)]
        while stack:
            cur, depth = stack.pop()
            # 壁纸工程目录判定: 只看有没有 project.json(一次 stat, 几乎免费)。
            # 真正的 JSON 解析推迟到"这个目录里确实出现了视频"那一刻 —— 工坊里
            # 还有一堆 scene/网页壁纸目录, 它们没必要解析。
            try:
                has_pj = os.path.isfile(os.path.join(cur, _PROJECT_JSON))
            except OSError:
                has_pj = False
            dm = None
            dm_done = False
            try:
                it = os.scandir(cur)
            except OSError as e:
                # 目录不可读(拒绝访问 / 路径过长): 记账后继续, 不中断
                errors.append({"root": cur, "err": "%s: %s" % (type(e).__name__, e)})
                continue

            try:
                with it:
                    for entry in it:
                        try:
                            # 符号链接: 不看、不进、不 stat 目标
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if descend and (_mdepth is None or depth < _mdepth):
                                    stack.append((entry.path, depth + 1))
                                continue
                            if not entry.is_file(follow_symlinks=False):
                                continue          # 设备/管道/socket 之类
                            st = entry.stat(follow_symlinks=False)
                        except OSError:
                            # 单个条目出错(被别人删掉/权限) -> 跳过
                            continue

                        abs_path = os.path.abspath(entry.path)
                        fid = _make_id(abs_path)
                        if fid in seen:
                            continue
                        seen.add(fid)

                        name = entry.name
                        if name.lower().endswith(_PARTIAL_SUFFIXES):
                            continue      # 下载中的半成品, 不是媒体文件
                        ext = os.path.splitext(name)[1].lower()
                        size = int(getattr(st, "st_size", 0) or 0)
                        mtime = int(getattr(st, "st_mtime", 0) or 0)

                        _kind = ext_kind.get(ext, "other")
                        # 壁纸工程目录里除了视频还有 scene.pkg / .tex / preview 图
                        # 一堆杂项。这些进了库只会把 1 千多个视频埋掉, 而且点了也
                        # 打不开 —— 壁纸工程目录只收视频。
                        if has_pj:
                            # 壁纸工程目录只收视频(scene.pkg/.tex/preview 全跳过)
                            if _kind != "video":
                                continue
                            if not dm_done:
                                dm = read_project_meta(cur, meta_cache)
                                dm_done = True
                        _it = {
                            # origin: 条目来源(壁纸工坊 / 普通目录)。前端"只看壁纸"
                            # 那道筛选靠它, 也顺手让卡片能标一下出处。
                            "origin": ("wallpaper" if has_pj else ""),
                            "id": fid,
                            "title": name,
                            "path": abs_path,
                            "size": size,
                            "mtime": mtime,
                            "ext": ext,
                            "kind": _kind,
                            "zero": size == 0,
                            "author": os.path.basename(cur) or cur,
                        }
                        # 壁纸工程: 只有 project.json 里 "file" 指的那个文件才用它的
                        # 标题; 同一个目录里多出来的素材(花絮/备用视频)保持文件名,
                        # 否则一堆条目同名, 搜出来分不清。project.json 没写 file 时
                        # (老版本工程), 整个目录里的媒体都用这个标题。
                        if dm and (_kind in ("video", "image")):
                            _pf = dm.get("file") or ""
                            if (not _pf) or _pf.lower() == name.lower():
                                _it["meta"] = dm
                            else:
                                _it["meta"] = {"title": "", "desc": dm.get("desc") or "",
                                               "tags": dm.get("tags") or [],
                                               "preview": dm.get("preview") or "",
                                               "type": dm.get("type") or "",
                                               "contentrating": dm.get("contentrating") or "",
                                               "file": _pf,
                                               "workshopid": dm.get("workshopid") or ""}
                                _it["meta_extra"] = True
                        items.append(_it)

                        total_bytes += size
                        if size == 0:
                            zero_count += 1
                        if ext:
                            ext_count[ext] = ext_count.get(ext, 0) + 1
            except OSError as e:
                errors.append({"root": cur, "err": "%s: %s" % (type(e).__name__, e)})
                continue

    # 最新在前; mtime 相同用文件名兜底, 保证输出顺序稳定(方便前端分页/回归测试)
    items.sort(key=lambda x: (-x["mtime"], x["title"].lower()))

    # 扩展名统计: 按数量降序, 同数量按扩展名升序
    exts_sorted = dict(sorted(ext_count.items(), key=lambda kv: (-kv[1], kv[0])))

    stats = {
        "total": len(items),
        "bytes": total_bytes,
        "zero": zero_count,
        "exts": exts_sorted,
        "roots": used_roots,
        "scanned_ms": int(round((time.perf_counter() - t0) * 1000)),
        "errors": errors,
    }
    return items, stats


# ================================================================ 【2】路径安全
def safe_path(root_list, path):
    """把外部传进来的 path 校验并归一成绝对路径; 不合法返回 None。

    为什么必须这么做(防路径穿越):
        前端拿到的 id 只是哈希, 但 API 上还有 /thumb?path=... 这类入口。
        如果直接把 path 丢给 open(), 一句 "../../../Windows/System32/x"
        或者 "D:\\other\\secret.mp4" 就能读到媒体库之外的任意文件。

    校验逻辑:
        1. 先用 realpath 把 符号链接 / ../ / . 全部展开成最终真实路径 ——
           必须先展开再比较, 否则 "D:\\lib\\link.txt" 这种指向库外的软链会
           因为字面路径在库内而蒙混过关。
        2. 与每个 root 的 realpath 用 os.path.commonpath 求公共前缀,
           前缀等于 root 才算命中。commonpath 按路径分量比较,
           所以 "D:\\lib2" 不会被 "D:\\lib" 误判为子路径(字符串 startswith 会误判!)。
        3. Windows 路径大小写不敏感 + 分隔符 / 与 \\ 混用,
           用 os.path.normcase 归一(Windows 上转小写并统一分隔符)后再比。
        4. 不同盘符时 commonpath 抛 ValueError -> 视为不通过。
        5. root 元素可以是 str, 也可以是 {path, recursive, max_depth} 这种配置字典
           —— plugins.json 里现在就是字典形式(壁纸库要单独指定 max_depth=1)。
           不认字典会把每个 root 都 skip 掉, 然后对**所有**文件返回 None,
           表现成「点开就报路径越界」(v1.8.2 修)。
    """
    if not isinstance(path, str) or not path:
        raise ValueError("path 必须是非空 str")
    if not isinstance(root_list, (list, tuple)):
        raise ValueError("root_list 必须是路径列表")

    try:
        # realpath 会展开所有符号链接和 .., 得到最终落点
        target = os.path.realpath(os.path.abspath(path))
        target_cmp = os.path.normcase(target)
    except OSError:
        return None

    for r in root_list:
        # 配置字典形式: 只认 "path" 字段, 其余(recursive/max_depth)与越界校验无关
        if isinstance(r, dict):
            r = r.get("path")
        if not isinstance(r, str) or not r:
            continue
        try:
            root_real = os.path.realpath(os.path.abspath(r))
            root_cmp = os.path.normcase(root_real)
            if not root_cmp:
                continue
            # commonpath 分量级比较: 命中就说明 target 确实在 root 之下
            if os.path.commonpath([target_cmp, root_cmp]) == root_cmp:
                return target
        except (ValueError, OSError):
            # ValueError: 不同盘符 / 混了绝对相对; 都算不通过, 继续试下一个 root
            continue
        except Exception:
            continue
    return None


# ================================================================ 【3】图片缩略图
def make_thumb(path, out_path, max_side=400):
    """图片 -> JPEG 缩略图, 成功 True, 失败 False(不抛异常)。

    为什么必须给 RGBA/P/LA 垫白底:
        JPEG 不支持 alpha 通道。直接把带透明度的图 save 成 .jpg,
        Pillow 会抛 "OSError: cannot write mode RGBA as JPEG"。
        转 RGB 又会让透明区域变成随机/黑色脏块, 所以正确做法是:
        先建一张纯白底图, 把原图按 alpha 粘上去(透明区保留白色),
        再转 RGB 存 JPEG。
        P 模式还可能是"调色板 + info['transparency']"记录透明色,
        所以 P 模式统一先走 convert("RGBA") 再看有没有真 alpha。
    """
    try:
        max_side = int(max_side)
    except (TypeError, ValueError):
        raise ValueError("max_side 必须是正整数")
    if max_side <= 0:
        raise ValueError("max_side 必须是正整数")
    if not isinstance(path, str) or not isinstance(out_path, str):
        raise ValueError("path / out_path 必须是 str")

    try:
        from PIL import Image
    except Exception:
        return False

    try:
        if not _ensure_parent(out_path):
            return False
        with Image.open(path) as im:
            im.load()  # 立刻解码, 后面 with 结束文件句柄就关了也不影响

            # 大图先让 JPEG 解码器按 2 的幂次降采样(draft), 再 resize,
            # 又快又省内存; 对 JPEG 才有效, 其它格式自动忽略。
            try:
                im.draft("RGB", (max_side, max_side))
            except Exception:
                pass

            mode = (im.mode or "").upper()
            need_flatten = mode in ("RGBA", "LA", "PA", "P", "RGBa", "La") or (
                "A" in mode and mode != "RGB"
            )
            if need_flatten:
                rgba = im.convert("RGBA")
                # 白底: 透明像素最终呈现为白色, 而不是黑色/花屏
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                im2 = bg
            else:
                im2 = im.convert("RGB")

            # thumbnail 是原地等比缩放, 保证最长边 <= max_side, 不放大小图
            im2.thumbnail((max_side, max_side), Image.LANCZOS)
            im2.save(out_path, "JPEG", quality=82, optimize=True)
            im2.close()
        return os.path.isfile(out_path) and os.path.getsize(out_path) > 0
    except Exception:
        # 损坏图 / 非图片 / 磁盘满 / 权限: 一律 False, 并清掉半成品
        _remove_quiet(out_path)
        return False


# ================================================================ 【4】视频缩略图
_FFMPEG_CACHE = {"path": None, "checked": False}


def find_ffmpeg(use_cache=True):
    """找 ffmpeg 可执行文件, 返回绝对路径或 ""(没找到)。

    查找顺序(便携/安装版都能用):
      1) 程序所在目录或 PyInstaller 解包目录下的 ffmpeg.exe  —— 用户手动放进去就能用
      2) 同目录的 ffmpeg/ffmpeg.exe                          —— 便于整包分发
      3) 系统 PATH                                           —— winget / 手动装过
    为什么要有前两步: 打包成 exe 后没有 venv、没有 PATH 注入,
    全新机器上 PATH 里通常没有 ffmpeg, 视频缩略图就静默全灭。
    任何一步找到就缓存, 避免每次抽帧都扫一遍路径。
    """
    if use_cache and _FFMPEG_CACHE["checked"]:
        return _FFMPEG_CACHE["path"]
    cands = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(os.path.join(meipass, "ffmpeg.exe"))
    try:
        base = os.path.dirname(os.path.abspath(sys.argv[0]))
    except Exception:
        base = ""
    if base:
        cands.append(os.path.join(base, "ffmpeg.exe"))
        cands.append(os.path.join(base, "ffmpeg", "ffmpeg.exe"))
    found = ""
    for c in cands:
        if c and os.path.isfile(c):
            found = c
            break
    if not found:
        found = shutil.which("ffmpeg") or ""
    _FFMPEG_CACHE["path"] = found
    _FFMPEG_CACHE["checked"] = True
    return found


def make_video_thumb(path, out_path, max_side=400, ffmpeg=None):
    """用 ffmpeg 抽首帧做缩略图, 成功 True, 失败/超时 False。

    参数全部走 list 形式传参(而不是拼一个 shell 字符串):
        文件名里可能有空格 / 中文 / & / $ / 引号, 拼字符串会被 shell 二次解析,
        轻则失败重则注入。list 形式由 CreateProcess 直接传 argv, 安全。
    其它细节:
        - CREATE_NO_WINDOW: Windows 上不加这个, 每次抽帧都会闪一个 cmd 黑框。
        - timeout=20: 坏文件/网络盘可能让 ffmpeg 卡死, 必须有硬超时,
          超时后 kill 掉并删掉半成品, 否则临时目录会堆垃圾。
        - 失败时清理 out_path: ffmpeg 可能写出了 0 字节或写了半张图。
    """
    try:
        max_side = int(max_side)
    except (TypeError, ValueError):
        raise ValueError("max_side 必须是正整数")
    if max_side <= 0:
        raise ValueError("max_side 必须是正整数")
    if not isinstance(path, str) or not isinstance(out_path, str):
        raise ValueError("path / out_path 必须是 str")
    if not ffmpeg:
        ffmpeg = find_ffmpeg() or "ffmpeg"

    proc = None
    try:
        if not _ensure_parent(out_path):
            return False
        # -y 覆盖; -ss 0 取开头; -frames:v 1 只要一帧; scale 最长边=max_side, 高自动(-2 保证偶数)
        cmd = [
            str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", "0", "-i", path,
            "-frames:v", "1",
            "-vf", "scale=%d:-2" % max_side,
            out_path,
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=_FFMPEG_TIMEOUT,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            _remove_quiet(out_path)
            return False
        if not (os.path.isfile(out_path) and os.path.getsize(out_path) > 0):
            _remove_quiet(out_path)
            return False
        return True
    except FileNotFoundError:
        # ffmpeg 没装 / 不在 PATH: 静默失败, 让调用方回落到占位图
        _remove_quiet(out_path)
        return False
    except subprocess.TimeoutExpired:
        try:
            if proc is not None and getattr(proc, "kill", None):
                proc.kill()
        except Exception:
            pass
        _remove_quiet(out_path)
        return False
    except Exception:
        _remove_quiet(out_path)
        return False


# ================================================================ 【5】回收站
def _ps_quote(path):
    """把 Windows 路径安全地塞进 PowerShell 双引号字符串。

    规格要求"路径用双引号包裹, 单引号转义成两个单引号":
        PowerShell 双引号串里单引号无需转义, 但转了也无害(字符串内容不变),
        这里照做一份, 兼容调用方拼单引号版本的场景。
    另外双引号串里 `$` 和反引号会被 PowerShell 解析(变量展开/转义符),
    文件名带 "$" 时会报错, 所以额外用反引号转义 —— 属于防御性加固。
    """
    p = str(path)
    p = p.replace("`", "``")     # 先转义转义符本身
    p = p.replace("$", "`$")     # 防变量展开
    p = p.replace('"', '`"')     # 转义双引号
    p = p.replace("'", "''")     # 单引号 -> 两个单引号
    return '"' + p + '"'


def to_recycle(paths):
    """批量移入回收站, 返回 (ok_list, fail_list)。

    绝不永久删除: 只用 .NET 的 FileSystem.DeleteFile(..., SendToRecycleBin),
    等价于在资源管理器里按 Delete。这样用户误点"清理"还能从回收站捞回来。
    (DeleteFile 而不是 DeleteDirectory —— 本库只处理文件。)

    逐条处理而不是一次幂等批处理:
        一条失败(路径不存在 / 被占用 / 权限不足)不能影响其它路径,
        所以每个路径单独起一次 PowerShell, 失败信息单独收集。

    ok 判定: DeleteFile 可能"静默成功但实际没删", 所以成功后必须
        os.path.exists 复核文件确实消失了才算 ok。
    """
    ok_list = []
    fail_list = []

    if not isinstance(paths, (list, tuple)):
        raise ValueError("paths 必须是路径列表")

    for p in paths:
        if not isinstance(p, str) or not p:
            fail_list.append({"path": str(p), "err": "非法路径(必须是非空 str)"})
            continue

        # -NoProfile 不加载用户 profile(更快更稳), -NonInteractive 不弹交互
        # [Console]::OutputEncoding 固定 utf-8, 让中文错误信息不乱码
        cmd = (
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
            "Add-Type -AssemblyName Microsoft.VisualBasic;"
            "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
            + _ps_quote(p)
            + ",'OnlyErrorDialogs','SendToRecycleBin')"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=_PS_TIMEOUT,
                creationflags=_CREATE_NO_WINDOW,
            )
            rc = proc.returncode
            err = _decode(proc.stderr)
        except FileNotFoundError:
            fail_list.append({"path": p, "err": "找不到 powershell 可执行文件"})
            continue
        except subprocess.TimeoutExpired:
            fail_list.append({"path": p, "err": "powershell 超时(%ds)" % _PS_TIMEOUT})
            continue
        except Exception as e:
            fail_list.append({"path": p, "err": ("%s: %s" % (type(e).__name__, e))[:200]})
            continue

        # 复核: rc==0 且文件真的不在了才算成功
        try:
            gone = not os.path.exists(p)
        except OSError:
            gone = False

        if rc == 0 and gone:
            ok_list.append(p)
        else:
            if not err:
                err = "rc=%d, 文件仍存在" % rc if rc == 0 else "rc=%d" % rc
            fail_list.append({"path": p, "err": err.strip()[:200]})

    return ok_list, fail_list


# ================================================================ 自测
def _selftest():
    root = os.environ.get("PFS_SELFTEST_ROOT", os.getcwd())   # 自测目录可用 PFS_SELFTEST_ROOT 指定
    print("=" * 68)
    print("local_media 自测  python=%s  platform=%s" % (sys.version.split()[0], os.name))
    print("=" * 68)

    t0 = time.perf_counter()
    items, stats = scan_roots([root], recursive=False)
    wall_ms = int(round((time.perf_counter() - t0) * 1000))

    print("[scan_roots] root = %s" % root)
    print("  total      = %d" % stats["total"])
    print("  bytes      = %d (%.2f MB)" % (stats["bytes"], stats["bytes"] / 1048576.0))
    print("  zero       = %d" % stats["zero"])
    print("  scanned_ms = %d  (含 Python 层开销实测 %d ms)" % (stats["scanned_ms"], wall_ms))
    print("  roots      = %s" % stats["roots"])
    print("  errors     = %s" % (stats["errors"] or "无"))
    top = list(stats["exts"].items())[:8]
    print("  exts(top8) = %s" % top)
    if items:
        it = items[0]
        print("  newest     = %s" % it["title"])
        print("               id=%s kind=%s size=%d mtime=%d ext=%s"
              % (it["id"], it["kind"], it["size"], it["mtime"], it["ext"]))
        # id 稳定性验证: 再扫一次, 同一个文件名必须拿到同一个 id
        items2, _ = scan_roots([root], recursive=False)
        same = {x["path"]: x["id"] for x in items2}
        drift = [x["title"] for x in items if same.get(x["path"]) != x["id"]]
        print("  id稳定     = %s" % ("OK(两次扫描 id 全一致)" if not drift else ("不一致: %s" % drift[:5])))

    # safe_path 防穿越自测
    print("-" * 68)
    probes = [
        os.path.join(root, "随便一个文件.mp4"),
        os.path.join(root, "..", "..", "Windows", "System32", "drivers", "etc", "hosts"),
        "C:\\Windows\\win.ini",
        "..\\..\\..\\boot.ini",
    ]
    for p in probes:
        r = safe_path([root], p)
        print("  safe_path(%-58s) -> %s" % (p[:58], "None(拦截)" if r is None else r))

    # 配置字典形式的 roots(plugins.json 里现在就是这种)必须同样生效。
    # 回归点: 以前只认 str, 字典被静默 skip → 所有文件都被判"路径越界"。
    print("[safe_path] 配置字典形式 roots")
    _dict_roots = [{"path": root, "recursive": False}, {"path": os.path.join(root, "nope"), "max_depth": 1}]
    _in = os.path.join(root, "随便一个文件.mp4")
    _r1 = safe_path(_dict_roots, _in)
    print("  库内文件(字典roots)   -> %s" % ("命中" if _r1 else "❌ 被误拦"))
    _r2 = safe_path(_dict_roots, "C:\\Windows\\win.ini")
    print("  库外文件(字典roots)   -> %s" % ("❌ 漏放" if _r2 else "拦截"))
    if not _r1 or _r2:
        raise SystemExit("safe_path 字典 roots 校验失败")

    # 视频抽帧自测
    print("-" * 68)
    mp4s = [x for x in items if x["kind"] == "video" and x["ext"] in (".mp4", ".mov")][:3]
    if not mp4s:
        print("[make_video_thumb] 没有 mp4/mov, 跳过")
        return

    import shutil
    ff = shutil.which("ffmpeg")
    print("[make_video_thumb] ffmpeg = %s" % (ff or "未找到(将优雅跳过, 返回 False)"))
    tmpdir = tempfile.mkdtemp(prefix="lm_thumb_")
    print("  临时目录 = %s" % tmpdir)
    for i, it in enumerate(mp4s, 1):
        out = os.path.join(tmpdir, "thumb_%d.jpg" % i)
        t1 = time.perf_counter()
        ok = make_video_thumb(it["path"], out, max_side=400)
        ms = int(round((time.perf_counter() - t1) * 1000))
        sz = os.path.getsize(out) if ok and os.path.isfile(out) else 0
        print("  [%d] ok=%-5s %5dms %7d B  <- %s" % (i, ok, ms, sz, it["title"][:44]))
    print("  (临时目录可手动删除: %s)" % tmpdir)


if __name__ == "__main__":
    _selftest()
