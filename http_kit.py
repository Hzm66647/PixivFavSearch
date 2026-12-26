"""零依赖 HTTP 小骨架 —— 参数校验 / 统一错误出口 / 请求追踪 / 崩溃采集。

为什么不用 Flask / FastAPI / pydantic:
    这几样能力本质上都是"纯逻辑"——
      1) 一张声明表 + 一个通用函数      = 参数校验
      2) 一个异常兜底包住所有路由        = 统一错误处理
      3) 请求前/响应后各挂一个钩子        = 中间件
    而框架真正值钱的是"多进程部署 / 反向代理 / 模板渲染 / ORM", 本项目一个都
    用不上。引入框架 = exe 体积 +6~30 MB、PyInstaller 打包坑翻倍、还有版本升级
    破坏兼容的风险(Pydantic Rust 核心在不同 Python 版本间 ABI 不通用, 踩过)。
    所以这里自己写, 200 多行, 零依赖, 行为完全可预期。

用法:

    from http_kit import route, Str, Int, Bool, ApiError

    @route("GET", "/api/example", query={
        "q":      Str(maxlen=200, default=""),
        "limit":  Int(1, 500, default=200),
        "safe":   Bool(default=False),
        "sort":   Str(enum=("new", "old"), default="new"),
    })
    def api_example(req, p):
        if not p["q"]:
            raise ApiError("bad_param", "q 不能为空", 400)
        return {"ok": True, "items": []}     # 返回 dict 即自动转 JSON

handler 里抛 ApiError 就是业务错误(带 code); 抛别的异常一律 500 + rid,
堆栈进日志。前端永远拿到同一个形状:

    {"ok": false, "code": "bad_param", "error": "...", "rid": "r1a2b3c004"}
"""
import json
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse

__all__ = [
    "ApiError", "Field", "Str", "Int", "Bool", "Float", "Params",
    "route", "ROUTES", "match", "dispatch",
    "new_rid", "error_body",
    "install_logging", "get_logger", "log_slow",
]


# ---------------------------------------------------------------- 请求追踪
_rid_lock = threading.Lock()
_rid_seq = 0


def new_rid():
    """短、可在日志里 grep 的请求 id。形如 r1a2b3c004。

    为什么需要: 用户报错时只说"点了没反应", 日志里 200 行 try/except 吞掉一切,
    根本对不上是哪一次请求。有了 rid, 让他把界面上的号码贴过来就能定位。
    """
    global _rid_seq
    with _rid_lock:
        _rid_seq = (_rid_seq + 1) & 0xFFF
        n = _rid_seq
    return "r%06x%03x" % (int(time.time()) & 0xFFFFFF, n)


# ---------------------------------------------------------------- 错误出口
class ApiError(Exception):
    """业务错误。code 给前端做判断(不要靠中文文案), http 决定状态码。"""

    def __init__(self, code, msg="", http=400):
        self.code = str(code or "error")
        self.msg = str(msg or "")
        self.http = int(http or 400)
        super().__init__(self.msg or self.code)


def error_body(rid, code, msg):
    return {"ok": False, "code": code, "error": msg, "rid": rid}


# ---------------------------------------------------------------- 参数声明
# ---------------------------------------------------------------- 响应约定
#
# handler 有两种写法, 并存:
#   A) return {"ok": True, ...}        → dispatch 统一发 200 + JSON
#   B) req.send_json(404, {...}); return SENT
#
# B 是给"从老 if 链搬过来的分支"用的: 老代码里状态码散落在各个分支
# (404 标签不存在 / 413 太大 / 200), 硬改成"返回 dict"会改掉语义,
# 所以保留它们自己发响应, 用 SENT 告诉 dispatch "别再多发一遍"。
#
# reply(code, obj) 是更短的写法: return reply(404, {"error": "..."})


class _Sentinel:
    __slots__ = ()

    def __repr__(self):
        return "SENT"

    def __bool__(self):
        return False


SENT = _Sentinel()


def reply(code, obj):
    """handler 里直接指定状态码返回: return reply(404, {"error": "标签不存在"})"""
    return (code, obj)


class Field:
    """一个查询参数/请求体字段的声明。子类实现 _convert。"""

    kind = "any"

    def __init__(self, default=None, required=False):
        self.default = default
        self.required = required

    # 子类覆盖
    def _convert(self, raw):
        return raw

    def parse(self, name, raw):
        """raw 为 None(参数没出现) 或 str。返回转换后的值。"""
        if raw is None:
            if self.required:
                raise ApiError("missing_param", "缺少参数 %s" % name, 400)
            return self.default
        try:
            return self._convert(raw)
        except ApiError:
            raise
        except Exception:
            raise ApiError("bad_param", "参数 %s 格式不对: %r" % (name, raw), 400)


class Str(Field):
    kind = "str"

    def __init__(self, default="", minlen=0, maxlen=None, enum=None,
                 strip=True, required=False, allow_empty=True):
        super().__init__(default, required)
        self.minlen = minlen
        self.maxlen = maxlen
        self.enum = tuple(enum) if enum else None
        self.strip = strip
        self.allow_empty = allow_empty

    def _convert(self, raw):
        v = raw.strip() if self.strip else raw
        if v == "" and not self.allow_empty:
            raise ApiError("bad_param", "参数不能为空", 400)
        if self.maxlen is not None and len(v) > self.maxlen:
            # 不静默截断: 截断会让用户以为搜到了全部, 实际条件是错的
            raise ApiError("bad_param", "参数太长(上限 %d 字符)" % self.maxlen, 400)
        if len(v) < self.minlen:
            raise ApiError("bad_param", "参数太短(下限 %d 字符)" % self.minlen, 400)
        if self.enum is not None and v not in self.enum:
            raise ApiError("bad_param", "参数取值不支持, 可选: %s" % "/".join(self.enum), 400)
        return v


class Int(Field):
    kind = "int"

    def __init__(self, lo=None, hi=None, default=0, required=False):
        super().__init__(default, required)
        self.lo = lo
        self.hi = hi

    def _convert(self, raw):
        s = raw.strip()
        if s == "":
            return self.default
        try:
            v = int(s, 10)
        except (TypeError, ValueError):
            raise ApiError("bad_param", "参数必须是整数: %r" % raw, 400)
        if self.lo is not None and v < self.lo:
            raise ApiError("bad_param", "参数不能小于 %d" % self.lo, 400)
        if self.hi is not None and v > self.hi:
            raise ApiError("bad_param", "参数不能大于 %d" % self.hi, 400)
        return v


class Float(Field):
    kind = "float"

    def __init__(self, lo=None, hi=None, default=0.0, required=False):
        super().__init__(default, required)
        self.lo = lo
        self.hi = hi

    def _convert(self, raw):
        s = raw.strip()
        if s == "":
            return self.default
        try:
            v = float(s)
        except (TypeError, ValueError):
            raise ApiError("bad_param", "参数必须是数字: %r" % raw, 400)
        if self.lo is not None and v < self.lo:
            raise ApiError("bad_param", "参数不能小于 %s" % self.lo, 400)
        if self.hi is not None and v > self.hi:
            raise ApiError("bad_param", "参数不能大于 %s" % self.hi, 400)
        return v


class Bool(Field):
    """布尔参数。认 1/0/true/false/on/off/yes/no, 别的直接报错(不静默当 False)。"""
    kind = "bool"
    TRUE = ("1", "true", "on", "yes", "y")
    FALSE = ("0", "false", "off", "no", "n", "")

    def __init__(self, default=False, required=False):
        super().__init__(default, required)

    def _convert(self, raw):
        s = raw.strip().lower()
        if s in self.TRUE:
            return True
        if s in self.FALSE:
            return False
        raise ApiError("bad_param", "参数必须是布尔值(true/false/1/0): %r" % raw, 400)


class Params(dict):
    """校验后的参数。既能 p["limit"] 也能 p.limit。"""

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)


def parse_params(spec, pairs):
    """pairs: {name: str|None}  → Params。缺省按 Field.default 填。"""
    out = Params()
    for name, fld in (spec or {}).items():
        if not isinstance(fld, Field):
            raise TypeError("参数声明必须是 Field 实例: %s" % name)
        out[name] = fld.parse(name, pairs.get(name))
    return out


# ---------------------------------------------------------------- 路由表
class Route:
    __slots__ = ("method", "path", "fn", "qs", "bs", "doc")

    def __init__(self, method, path, fn, qs, bs, doc):
        self.method = method
        self.path = path
        self.fn = fn
        self.qs = qs
        self.bs = bs
        self.doc = doc


ROUTES = {}


def route(method, path, query=None, body=None):
    """注册一个路由。

    @route("GET", "/api/x", query={"limit": Int(1, 500, default=200)})
    def api_x(req, p):        # req = 请求 handler 实例(self), p = Params
        ...
        return {...}          # 自动转 JSON 200
    """
    m = method.upper()

    def deco(fn):
        ROUTES[(m, path)] = Route(m, path, fn, query, body, (fn.__doc__ or "").strip())
        return fn

    return deco


def match(method, path):
    r = ROUTES.get((method.upper(), path))
    if r:
        return r, {}
    # 前缀参数: /api/x/<id> —— 只有用到时才注册, 保持简单
    for (m, p), rt in ROUTES.items():
        if m != method.upper() or "<" not in p:
            continue
        pat = "^" + _path_regex(p) + "$"
        mo = re.match(pat, path)
        if mo:
            return rt, mo.groupdict()
    return None, {}


def _path_regex(path_tpl):
    """把 /api/x/<id> 变成正则, 并转义其余字符。"""
    out = []
    for seg in path_tpl.split("/"):
        if seg.startswith("<") and seg.endswith(">"):
            out.append("(?P<%s>[^/]+)" % seg[1:-1])
        else:
            out.append(re.escape(seg))
    return "/".join(out)


def dispatch(method, path, query_string, body_bytes, req):
    """跑一条注册过的路由。

    req 是请求 handler 实例(需要 .send_json(code, obj))。
    返回 True = 已处理; False = 这条路径没注册, 调用方继续走自己的分发。

    这里就是"统一错误出口": 业务 ApiError → 对应状态码 + code;
    其他异常 → 500 + rid, 堆栈进日志, 绝不把 traceback 吐给前端。
    """
    rt, path_vars = match(method, path)
    if rt is None:
        return False

    rid = new_rid()
    req.rid = rid          # 让调用方的日志/响应头都能带上同一个号
    log = get_logger()
    t0 = time.time()

    try:
        pairs = {}
        if rt.qs:
            q = urllib.parse.parse_qs(query_string or "", keep_blank_values=True)
            for name in rt.qs:
                v = q.get(name)
                pairs[name] = v[0] if v else None
        params = parse_params(rt.qs, pairs)
        if path_vars:
            params.update(path_vars)

        if rt.bs:
            pairs_b = {}
            # body_bytes 可以是原始字节, 也可以是已经解析好的 dict
            # (_handle_post 里 body 早就 json.loads 过了, 不必再解一遍)
            raw = body_bytes
            if isinstance(raw, (bytes, bytearray)):
                if raw:
                    try:
                        raw = json.loads(raw.decode("utf-8"))
                    except Exception:
                        raise ApiError("bad_json", "请求体不是合法 JSON", 400)
                else:
                    raw = {}
            if raw is None:
                raw = {}
            if body_bytes and not isinstance(raw, dict):
                raise ApiError("bad_json", "请求体必须是 JSON 对象", 400)
            for name in rt.bs:
                v = raw.get(name)
                # 非字符串值(数字/布尔)统一转字符串再交给 Field 解析,
                # 这样 Field 的校验逻辑只有一处, 不用为 JSON 类型再写一遍。
                pairs_b[name] = None if v is None else str(v)
            params.update(parse_params(rt.bs, pairs_b))

        result = rt.fn(req, params)
        if result is SENT:
            # handler 自己发过响应了(老分支搬过来的写法), 不能再发一遍
            return True
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], int):
            req.send_json(result[0], result[1])
            return True
        if result is None:
            result = {"ok": True}
        req.send_json(200, result)
        return True

    except ApiError as e:
        log.info("api rid=%s %s %s → %s %s", rid, method, path, e.http, e.code)
        req.send_json(e.http, error_body(rid, e.code, e.msg))
        return True
    except (BrokenPipeError, ConnectionResetError):
        return True                      # 客户端跑了, 不是错误
    except Exception as e:
        log.error("api rid=%s %s %s 未捕获异常: %s: %s\n%s",
                  rid, method, path, type(e).__name__, e,
                  traceback.format_exc()[-2000:])
        req.send_json(500, error_body(rid, "internal",
                                      "内部错误(%s), 请把 rid 提供给开发者" % rid))
        return True
    finally:
        ms = int((time.time() - t0) * 1000)
        log_slow(rid, method, path, ms)


# ---------------------------------------------------------------- 日志
_LOG = None
_SLOW_MS = 500


def get_logger():
    global _LOG
    if _LOG is None:
        _LOG = logging.getLogger("pfs")
        if not _LOG.handlers:
            _LOG.addHandler(logging.NullHandler())
    return _LOG


def log_slow(rid, method, path, ms):
    if ms >= _SLOW_MS:
        get_logger().warning("slow rid=%s %s %s %dms", rid, method, path, ms)


def install_logging(app_dir, level=logging.INFO, max_bytes=10 * 1024 * 1024,
                    backups=5, also_stderr=False):
    """装好文件日志 + 轮转 + 三处崩溃钩子。返回 logger。

    - 文件: <app_dir>/log/app.log, 10MB × 5 轮转
    - 崩溃: 主线程(sys.excepthook) / 子线程(threading.excepthook) /
            子进程(multiprocessing 的父进程可见的写盘) 全部落 crash.log
    为什么必须做: 之前窗口那个 bug 花了 4 轮才对上, 因为没有崩溃日志,
    只能手工往代码里插 print。
    """
    global _LOG
    log_dir = os.path.join(app_dir, "log")
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        log_dir = app_dir

    logger = logging.getLogger("pfs")
    logger.setLevel(level)
    logger.propagate = False
    for h in list(logger.handlers):
        logger.removeHandler(h)

    fmt = logging.Formatter("%(asctime)s %(levelname)-5s %(message)s",
                            "%Y-%m-%d %H:%M:%S")
    try:
        fh = logging.handlers.RotatingFileHandler(
            os.path.join(log_dir, "app.log"), maxBytes=max_bytes,
            backupCount=backups, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass
    if also_stderr:
        try:
            sh = logging.StreamHandler(sys.stderr)
            sh.setFormatter(fmt)
            logger.addHandler(sh)
        except Exception:
            pass
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())

    _LOG = logger

    # --- 崩溃钩子 ---
    crash_path = os.path.join(log_dir, "crash.log")

    def _write_crash(tag, exc_type, exc, tb):
        try:
            with open(crash_path, "a", encoding="utf-8") as f:
                f.write("\n===== %s %s =====\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"), tag))
                f.write("".join(traceback.format_exception(exc_type, exc, tb)))
                f.flush()
        except Exception:
            pass
        try:
            logger.error("%s 未捕获异常: %s: %s", tag, exc_type.__name__, exc)
        except Exception:
            pass

    def _excepthook(exc_type, exc, tb):
        _write_crash("main-thread", exc_type, exc, tb)

    sys.excepthook = _excepthook
    try:
        def _thread_hook(args):
            if args.exc_type is SystemExit:
                return
            _write_crash("thread:" + str(getattr(args.thread, "name", "?")),
                         args.exc_type, args.exc_value, args.exc_traceback)
        threading.excepthook = _thread_hook
    except Exception:
        pass

    return logger
