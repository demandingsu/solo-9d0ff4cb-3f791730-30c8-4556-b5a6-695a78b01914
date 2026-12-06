#!/usr/bin/env python3
"""对正在运行的服务做端到端冒烟自测（仅用标准库）。

用法：
    python3 scripts/smoke_http.py [BASE_URL]

默认 http://127.0.0.1:8000 。会覆盖/重置服务器上的键表，结束时恢复示例数据。
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
PASS = 0
FAIL = 0


def call(method: str, path: str, payload=None, expect_status: int = 200):
    url = BASE + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = resp.status
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        status = exc.code
        body = json.loads(exc.read().decode("utf-8"))
    assert status == expect_status, f"{method} {path} 期望 {expect_status}，实际 {status}: {body}"
    return body


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name} {detail}")


def main() -> int:
    print(f"冒烟测试目标：{BASE}")

    health = call("GET", "/api/health")
    check("health ok", health.get("ok") is True)

    page = urllib.request.urlopen(BASE + "/", timeout=10).read().decode("utf-8")
    check("首页包含标题与脚本", "键表差异排查台" in page and "/static/app.js" in page)

    doc_resp = call("GET", "/api/document")
    check("文档含新旧两版与 edit 面板",
          "old" in doc_resp["document"] and "edit" in doc_resp["document"]["old"]["panels"])
    check("字母表含 g 与 Esc", "g" in doc_resp["alphabet"] and "Esc" in doc_resp["alphabet"])

    # 1) 已保存示例数据上的搜索（不传 document）
    search = call("POST", "/api/search", {"start_panel": "edit"})["result"]
    check("示例搜索最短串为 gg", search["found"] and search["keys"] == ["g", "g"],
          str(search.get("keys")))
    check("差异命令正确",
          search["old_step"]["command"] == "跳到首句段"
          and search["new_step"]["command"] == "打开术语库面板")
    check("新版 gg 后切到 term", search["new_step"]["panel_after"] == "term")
    check("搜索结果带双版轨迹", len(search["trace"]["old"]["steps"]) == 2
          and search["trace"]["first_divergence"] == 1)

    # 2) 重放：续键失配 -> 续键当首键重处理
    replay = call("POST", "/api/replay",
                  {"start_panel": "edit", "key_text": "g x"})["result"]
    s1_old = replay["old"]["steps"][1]
    check("g x 第二步触发 x 单键且标记 reprocessed",
          s1_old["kind"] == "execute" and s1_old["command"] == "剪切选中译文"
          and s1_old["reprocessed"] is True, json.dumps(s1_old, ensure_ascii=False))

    # 3) 找不到差异的提示
    same = {"old": doc_resp["document"]["old"], "new": doc_resp["document"]["old"]}
    miss = call("POST", "/api/search", {"start_panel": "edit", "document": same})["result"]
    check("相同键表返回未找到且提示一致",
          miss["found"] is False and "一致" in miss["message"])

    # 4) 长度 1 的命令差异（内联文档）
    custom = {
        "old": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "旧命令"}]}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "新命令"}]}}},
    }
    s4 = call("POST", "/api/search", {"start_panel": "p", "document": custom})["result"]
    check("内联文档长度1差异 a", s4["found"] and s4["keys"] == ["a"])

    # 5) 命令 vs 无动作
    custom2 = {
        "old": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "有命令"}]}}},
        "new": {"panels": {"p": {"name": "P", "bindings": []}}},
    }
    s5 = call("POST", "/api/search", {"start_panel": "p", "document": custom2})["result"]
    check("一边触发一边无动作算差异",
          s5["found"] and s5["old_step"]["kind"] == "execute"
          and s5["new_step"]["kind"] == "none")

    # 6) 非法文档 400
    bad = {"old": {"panels": {"p": {"name": "P", "bindings": [
        {"keys": ["a", "b", "c"], "command": "超三键"}]}}}, "new": {"panels": {}}}
    err = call("POST", "/api/search", {"start_panel": "p", "document": bad},
               expect_status=400)
    check("超两键返回 400 与错误信息", any("最多 2 键" in e for e in err["errors"]))

    # 7) 保存 -> 持久化 -> 重置
    put = call("PUT", "/api/document", {"document": custom})
    check("PUT 保存成功", put["ok"] is True)
    saved_search = call("POST", "/api/search", {"start_panel": "p"})["result"]
    check("保存后搜索使用持久化文档", saved_search["keys"] == ["a"])
    reset = call("POST", "/api/document/reset")
    check("重置恢复示例", "edit" in reset["document"]["old"]["panels"])

    print(f"\n冒烟结果：{PASS} 通过，{FAIL} 失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
