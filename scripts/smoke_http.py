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

    # 8) 新版快捷键练习：组题、判定、交卷、改键后重判与失效作废
    practice_doc = call("GET", "/api/document")["document"]
    practice_page = urllib.request.urlopen(BASE + "/practice", timeout=10).read().decode("utf-8")
    check("练习页可访问且加载 practice.js",
          "新版快捷键练习" in practice_page and "/static/practice.js" in practice_page)

    gen = call("POST", "/api/practice/questions",
               {"start_panel": "edit", "count": 5, "seed": 42})
    questions = gen["practice"]["questions"]
    check("练习组题返回 1~5 题且题面不含正确按法",
          1 <= len(questions) <= 5 and all("keys" not in q for q in questions))
    check("题目从所选起始面板开始", questions[0]["start_panel"] == "edit")
    # 题链衔接：下一题起始面板 = 上一题到达面板
    chained = all(
        nxt["start_panel"] == (prev["target_panel"] or prev["start_panel"])
        for prev, nxt in zip(questions, questions[1:]))
    check("题链沿面板切换衔接", chained)

    # 从已保存新版反查正确按法（仅测试侧；浏览器题面拿不到 keys）
    def correct_keys(q):
        bindings = practice_doc["new"]["panels"][q["start_panel"]]["bindings"]
        return next(b["keys"] for b in bindings
                    if b["command"] == q["command"]
                    and (b["target"] or None) == (q["target_panel"] or None))

    good_grade = call("POST", "/api/practice/grade", {
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["s"]})["result"]
    check("逐题判定：正确按法通过", good_grade["correct"] is True
          and good_grade["actual"]["command"] == "保存译文")
    bad_grade = call("POST", "/api/practice/grade", {
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["x"]})["result"]
    check("逐题判定：错误命令不通过且留在原题",
          bad_grade["correct"] is False and bad_grade["actual"]["command"] == "剪切选中译文")
    over = call("POST", "/api/practice/grade", {
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["a", "b", "c"]}, expect_status=400)
    check("每题最多两键：三键返回 400", any("最多输入 2 键" in e for e in over["errors"]))

    answers = [correct_keys(q) for q in questions]
    ok_submit = call("POST", "/api/practice/submit",
                     {"questions": questions, "answers": answers})["verdict"]
    check("整组答对交卷：全部通过才完成",
          ok_submit["completed"] is True and ok_submit["passed"] == len(questions))

    # 练习途中改键并保存 -> 交卷重判采用新保存版：改名让第 1 题命令不符
    import copy
    changed = copy.deepcopy(practice_doc)
    q0 = questions[0]
    for b in changed["new"]["panels"][q0["start_panel"]]["bindings"]:
        if b["command"] == q0["command"]:
            b["command"] = "改键后的命令名"
    call("PUT", "/api/document", {"document": changed})
    changed_submit = call("POST", "/api/practice/submit",
                          {"questions": questions, "answers": answers})["verdict"]
    check("改键保存后交卷：按新保存版重判，第 1 题失败",
          changed_submit["completed"] is False and changed_submit["first_failure"] == 0
          and changed_submit["results"][0]["status"] == "wrong")

    # 失效题：清空第 1 题起始面板命令 -> 该题及之后全部作废
    reset2 = call("POST", "/api/document/reset")["document"]
    gen2 = call("POST", "/api/practice/questions",
                {"start_panel": "edit", "count": 4, "seed": 7})
    questions2 = gen2["practice"]["questions"]
    answers2 = []
    for q in questions2:
        bindings = reset2["new"]["panels"][q["start_panel"]]["bindings"]
        answers2.append(next(b["keys"] for b in bindings
                             if b["command"] == q["command"]
                             and (b["target"] or None) == (q["target_panel"] or None)))
    dead_doc = copy.deepcopy(reset2)
    dead_doc["new"]["panels"][questions2[0]["start_panel"]]["bindings"] = []
    call("PUT", "/api/document", {"document": dead_doc})
    void_submit = call("POST", "/api/practice/submit",
                       {"questions": questions2, "answers": answers2})["verdict"]
    check("失效题作废该题及之后成绩",
          void_submit["completed"] is False and void_submit["first_failure"] == 0
          and void_submit["results"][0]["status"] == "invalid"
          and all(r["voided"] for r in void_submit["results"]))

    # 空面板出题报错（提示重新选题）
    call("POST", "/api/document/reset")
    empty_panel_doc = copy.deepcopy(call("GET", "/api/document")["document"])
    empty_panel_doc["new"]["panels"]["find"]["bindings"] = []
    call("PUT", "/api/document", {"document": empty_panel_doc})
    no_cmd = call("POST", "/api/practice/questions",
                  {"start_panel": "find", "count": 3}, expect_status=400)
    check("无可用命令的面板出题返回 400 并提示换面板",
          any("没有可用命令" in e for e in no_cmd["errors"]))

    # 收尾：恢复示例数据，保证仓库数据文件回到内置示例
    final_reset = call("POST", "/api/document/reset")
    check("收尾恢复示例数据",
          final_reset["document"]["new"]["panels"]["edit"]["bindings"][0]["command"] == "保存译文")

    print(f"\n冒烟结果：{PASS} 通过，{FAIL} 失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
