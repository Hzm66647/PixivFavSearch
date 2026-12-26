#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""http_kit 自测 —— 零依赖, 直接 `python test_http_kit.py` 就能跑。

为什么要有这个文件:
    小骨架里最容易出事的不是"功能没写", 而是"声明了却没接上" ——
    比如 body 字段的解析循环一不小心被缩进到某个 if 里面, 结果所有参数都是
    默认空值, 接口照样返回 200, 一切看起来都正常。这类 bug 靠手点页面发现不了,
    必须用"断言返回值"的方式测。

运行: python test_http_kit.py        (退出码 0 = 全过)
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import http_kit as hk

PASSED = 0
FAILED = []


def chk(name, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
        print("  ✓ %s%s" % (name, ("  " + detail) if detail else ""))
    else:
        FAILED.append((name, detail))
        print("  ✗ %s  %s" % (name, detail))


class FakeReq:
    """冒充请求 handler: 只需要 send_json。"""

    def __init__(self):
        self.rid = None
        self.code = None
        self.obj = None

    def send_json(self, code, obj):
        self.code = code
        self.obj = obj


def call(method, path, qs="", body=b""):
    r = FakeReq()
    handled = hk.dispatch(method, path, qs, body, r)
    return handled, r


# ============================================================ 1. 路由注册
print("\n[1] 路由表")


@hk.route("GET", "/t/echo", query={
    "q":     hk.Str(default="", maxlen=10),
    "limit": hk.Int(1, 100, default=20),
    "safe":  hk.Bool(default=False),
})
def _t_echo(req, p):
    """测试用回显。"""
    return {"q": p["q"], "limit": p["limit"], "safe": p["safe"]}


@hk.route("POST", "/t/body", body={
    "msg":   hk.Str(default="", maxlen=50),
    "count": hk.Int(0, 10, default=1),
})
def _t_body(req, p):
    return {"msg": p["msg"], "count": p["count"]}


@hk.route("GET", "/t/item/<iid>")
def _t_item(req, p):
    return {"iid": p["iid"]}


h, r = call("GET", "/t/echo")
chk("注册后可分发", h is True and r.code == 200)
chk("未注册路径返回 False", call("GET", "/t/nope")[0] is False)
chk("路由清单含 doc", any(x.path == "/t/echo" and "回显" in x.doc for x in hk.ROUTES.values()))


# ============================================================ 2. 参数校验
print("\n[2] 参数校验")

h, r = call("GET", "/t/echo")
chk("缺省值生效", r.obj == {"q": "", "limit": 20, "safe": False}, str(r.obj))

h, r = call("GET", "/t/echo", "q=abc&limit=5&safe=1")
chk("正常解析+类型转换", r.obj == {"q": "abc", "limit": 5, "safe": True}, str(r.obj))

h, r = call("GET", "/t/echo", "limit=abc")
chk("非法整数 → 400", r.code == 400 and r.obj["code"] == "bad_param", str(r.obj))
chk("非法整数 带 rid", bool(r.obj.get("rid")))

h, r = call("GET", "/t/echo", "limit=999")
chk("超上限 → 400", r.code == 400 and "100" in r.obj["error"], str(r.obj))

h, r = call("GET", "/t/echo", "limit=0")
chk("低于下限 → 400", r.code == 400 and "1" in r.obj["error"], str(r.obj))

h, r = call("GET", "/t/echo", "q=" + "x" * 11)
chk("超长 → 400(不静默截断)", r.code == 400 and "10" in r.obj["error"], str(r.obj))

h, r = call("GET", "/t/echo", "safe=maybe")
chk("非法布尔 → 400(不静默当 False)", r.code == 400, str(r.obj))

h, r = call("GET", "/t/echo", "safe=0")
chk("safe=0 → False", r.obj["safe"] is False)

# 空值不应该当成"没传"
h, r = call("GET", "/t/echo", "q=&limit=")
chk("空值走 default", r.obj["limit"] == 20, str(r.obj))


# ============================================================ 3. 请求体
print("\n[3] 请求体")

payload = json.dumps({"msg": "hello", "count": 3}).encode()
h, r = call("POST", "/t/body", "", payload)
chk("body 字段真的被解析(缩进踩过坑)", r.obj == {"msg": "hello", "count": 3}, str(r.obj))

h, r = call("POST", "/t/body", "", b"{}")
chk("空对象 → default", r.obj == {"msg": "", "count": 1}, str(r.obj))

h, r = call("POST", "/t/body", "", b"")
chk("无 body → default", r.obj == {"msg": "", "count": 1}, str(r.obj))

h, r = call("POST", "/t/body", "", b"{not json")
chk("坏 JSON → 400 bad_json", r.code == 400 and r.obj["code"] == "bad_json", str(r.obj))

h, r = call("POST", "/t/body", "", b"[1,2]")
chk("非对象 JSON → 400", r.code == 400 and r.obj["code"] == "bad_json", str(r.obj))

h, r = call("POST", "/t/body", "", json.dumps({"msg": "x" * 60}).encode())
chk("body 超长 → 400", r.code == 400, str(r.obj))


# ============================================================ 4. 错误出口
print("\n[4] 统一错误出口")


@hk.route("GET", "/t/boom")
def _t_boom(req, p):
    raise hk.ApiError("teapot", "我是一个茶壶", 418)


@hk.route("GET", "/t/crash")
def _t_crash(req, p):
    raise ZeroDivisionError("除以零")


h, r = call("GET", "/t/boom")
chk("ApiError → 指定状态码", r.code == 418, str(r.code))
chk("ApiError → code 透传", r.obj["code"] == "teapot")
chk("ApiError → 含 rid", bool(r.obj.get("rid")))

h, r = call("GET", "/t/crash")
chk("未捕获异常 → 500", r.code == 500, str(r.code))
chk("500 不泄露堆栈", "ZeroDivision" not in json.dumps(r.obj, ensure_ascii=False), str(r.obj))
chk("500 带 rid 供定位", bool(r.obj.get("rid")))


# ============================================================ 5. 路径参数
print("\n[5] 路径参数")

h, r = call("GET", "/t/item/abc123")
chk("路径变量注入", r.obj == {"iid": "abc123"}, str(r.obj))
h, r = call("GET", "/t/item/a/b")
chk("路径变量不跨斜杠", h is False)


# ============================================================ 6. rid
print("\n[6] 请求号")


def _rids(n=200):
    return [hk.new_rid() for _ in range(n)]


ids = _rids()
chk("rid 长度稳定", all(len(x) == 10 for x in ids), ids[0])
chk("rid 唯一(200 个)", len(set(ids)) == 200)
chk("rid 可排序(单调递增)", ids[0] <= ids[-1])

h, r = call("GET", "/t/echo")
chk("dispatch 回填 req.rid", bool(r.rid) and r.rid.startswith("r"), str(r.rid))


# ============================================================ 7. 日志
print("\n[7] 日志与崩溃钩子")

import tempfile
_td = tempfile.mkdtemp(prefix="hk_log_")
lg = hk.install_logging(_td, also_stderr=False)
chk("install_logging 返回 logger", lg is not None)
lg.info("自测写入一行 %s", "OK")
lg.error("自测错误行")
_p = os.path.join(_td, "log", "app.log")
chk("app.log 已生成", os.path.exists(_p), _p)
if os.path.exists(_p):
    _txt = open(_p, encoding="utf-8").read()
    chk("app.log 含 INFO 行", "自测写入一行 OK" in _txt)
    chk("app.log 含 ERROR 行", "自测错误行" in _txt)
chk("sys.excepthook 已替换", sys.excepthook is not sys.__excepthook__)
try:
    chk("threading.excepthook 已挂", __import__("threading").excepthook is not None)
except Exception:
    chk("threading.excepthook 已挂", False)
# 手动触发一次 crash 记录, 确认 crash.log 机制可用
try:
    _crash_path = os.path.join(_td, "log", "crash.log")
    _crash_probe = os.path.join(_td, "log", "app.log")
    # 直接走 excepthook(不真的抛)
    try:
        raise RuntimeError("自测崩溃探针")
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    chk("crash.log 已生成", os.path.exists(_crash_path), _crash_path)
    if os.path.exists(_crash_path):
        chk("crash.log 含堆栈", "自测崩溃探针" in open(_crash_path, encoding="utf-8").read())
except Exception as e:
    chk("crash.log 机制可用", False, repr(e))


# ============================================================ 汇总
print("\n" + "=" * 58)
print("通过 %d/%d" % (PASSED, PASSED + len(FAILED)))
if FAILED:
    print("\n失败项:")
    for n, d in FAILED:
        print("  ✗ %s  %s" % (n, d))
    sys.exit(1)
sys.exit(0)