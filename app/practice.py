"""新版快捷键练习 —— 纯领域逻辑（不依赖 Flask）。

业务规则（题述）：

* 从**已保存的新版键表**选一个起始面板，沿面板切换挑若干条命令排成一组题；
* 每题只展示「应执行的命令」与「应到达的面板」，答题时每题最多输入两键；
* 按现有逐键状态机规则，整串只执行一个命令，且命令与到达面板都与题目相符，
  才算答对；答对后从到达面板开始下一题，答错留在原题、原面板；
* 交卷时取**当时已保存的新版**，用同一份键表按题序重判每题实际输入的整串键，
  全部通过才完成练习；
* 遇到第一道失效的题（改键后该题在其起始面板上已无可用按法），作废该题及
  后面的成绩，回到该题的起始面板用新版接着练；该题已无可用按法时提示重新选题。

本模块只处理纯数据，输入文档应为已通过
:func:`app.engine.normalize_document` 校验的文档。
"""

from __future__ import annotations

import random
from typing import Any

from .engine import (
    VersionKeymap,
    format_keys,
    process_press,
)

MAX_ANSWER_LEN = 2
DEFAULT_QUESTION_COUNT = 5
MAX_QUESTION_COUNT = 20
# 组题时单面板尝试上限，防止键表极小时陷入死循环
GEN_STEP_LIMIT = 200


class PracticeError(ValueError):
    """练习请求不合法（面板不存在、输入超长等）。"""


# ---------------------------------------------------------------------------
# 组题
# ---------------------------------------------------------------------------

def _binding_pairs(panel: dict[str, Any]) -> list[dict[str, Any]]:
    return list(panel.get("bindings", []))


def generate_questions(document: dict[str, Any], start_panel: str,
                       count: int = DEFAULT_QUESTION_COUNT,
                       seed: int | None = None) -> dict[str, Any]:
    """从已保存新版键表生成一组练习题。

    组题方式：从 ``start_panel`` 出发，优先挑执行后会切换面板的命令（沿面板
    切换走），没有可切换的命令时再选留在本面板的命令；下一题的起始面板取上
    一题命令的到达面板。``seed`` 让选择可复现；为 ``None`` 时随机生成。

    返回 ``{"seed", "start_panel", "questions": [...]}``；每题含内部字段
    ``keys``（正确按法），HTTP 层返回给浏览器前会剥离该字段，避免泄题。
    """
    new_doc = document.get("new") if isinstance(document, dict) else None
    if not isinstance(new_doc, dict) or not isinstance(new_doc.get("panels"), dict):
        raise PracticeError(["新版键表缺少 panels 对象"])
    panels: dict[str, dict[str, Any]] = new_doc["panels"]
    if start_panel not in panels:
        raise PracticeError([f"起始面板 {start_panel!r} 在新版键表中不存在"])
    if not isinstance(count, int) or count <= 0:
        raise PracticeError(["题目数量必须是正整数"])
    count = min(count, MAX_QUESTION_COUNT)
    if seed is None or not isinstance(seed, int):
        seed = random.randrange(1, 2**31)
    rng = random.Random(seed)

    questions: list[dict[str, Any]] = []
    panel_id = start_panel
    attempts = 0
    while len(questions) < count and attempts < GEN_STEP_LIMIT:
        attempts += 1
        panel = panels.get(panel_id)
        if panel is None:
            break
        bindings = _binding_pairs(panel)
        if not bindings:
            break
        switching = [b for b in bindings if b.get("target")]
        staying = [b for b in bindings if not b.get("target")]
        # 沿面板切换挑题：约 3/4 概率优先切换命令，保证题链会跨面板，
        # 同时保留少量同面板命令，避免两个面板互相跳时题目过度重复。
        pool = switching if (switching and (not staying or rng.random() < 0.75)) else staying
        if not pool:
            pool = bindings
        binding = rng.choice(pool)
        target = binding.get("target")
        arrive_panel = target or panel_id
        questions.append({
            "index": len(questions),
            "start_panel": panel_id,
            "start_panel_name": panel.get("name", panel_id),
            "command": binding["command"],
            "target_panel": target,
            "target_panel_name": panels[target].get("name", target) if target else None,
            "binding_id": binding.get("id"),
            "keys": list(binding["keys"]),
            "key_text": format_keys(binding["keys"]),
        })
        panel_id = arrive_panel

    if not questions:
        raise PracticeError(
            [f"面板「{panels[start_panel].get('name', start_panel)}」上没有可用命令，无法出题，请换一个起始面板"])
    return {
        "seed": seed,
        "start_panel": start_panel,
        "start_panel_name": panels[start_panel].get("name", start_panel),
        "questions": questions,
        "truncated": len(questions) < count,
        "requested_count": count,
    }


def public_questions(pack: dict[str, Any]) -> dict[str, Any]:
    """剥离正确按法等内部字段，返回可下发给浏览器的题面。"""
    out = dict(pack)
    # keys / key_text 都是正确按法，binding_id 是内部标识，均不得下发给浏览器
    out["questions"] = [
        {k: v for k, v in q.items() if k not in ("keys", "key_text", "binding_id")}
        for q in pack["questions"]
    ]
    return out


# ---------------------------------------------------------------------------
# 判定
# ---------------------------------------------------------------------------

def _new_keymap(document: dict[str, Any]) -> VersionKeymap:
    new_doc = document.get("new") if isinstance(document, dict) else None
    if not isinstance(new_doc, dict):
        raise PracticeError(["新版键表缺少 panels 对象"])
    return VersionKeymap(new_doc)


def normalize_answer(raw_keys: Any) -> list[str]:
    """校验并归一化一次答题输入：1~2 个非空键 token。"""
    if not isinstance(raw_keys, list) or not raw_keys:
        raise PracticeError(["请至少输入一个键"])
    if len(raw_keys) > MAX_ANSWER_LEN:
        raise PracticeError([f"每题最多输入 {MAX_ANSWER_LEN} 键"])
    keys: list[str] = []
    for k in raw_keys:
        if not isinstance(k, str) or not k.strip():
            raise PracticeError(["按键序列中存在空键"])
        keys.append(k.strip())
    return keys


def question_answerable(document: dict[str, Any], question: Any) -> bool:
    """该题在当前已保存新版上是否还有可用按法（起始面板仍存在且有任意命令）。"""
    if not isinstance(question, dict):
        return False
    km = _new_keymap(document)
    panel = question.get("start_panel")
    if not isinstance(panel, str) or panel not in km.panels:
        return False
    return bool(km.panels[panel].get("bindings"))


def grade_answer(document: dict[str, Any], question: dict[str, Any],
                 raw_keys: Any) -> dict[str, Any]:
    """练习途中逐题判定（只用已保存新版）。

    对整串键跑一遍现有状态机：必须**恰好执行一个命令**，且该命令与题面命令、
    到达面板与题面面板都一致，才算正确。返回每一步轨迹与判定结论，答错时
    前端据此留在原题、原面板。
    """
    keys = normalize_answer(raw_keys)
    km = _new_keymap(document)
    if not isinstance(question, dict):
        raise PracticeError(["题目 question 必须是对象"])
    panel = question.get("start_panel")
    if not isinstance(panel, str) or panel not in km.panels:
        raise PracticeError([f"起始面板 {panel!r} 在新版键表中不存在"])

    pending: str | None = None
    cur_panel = panel
    steps: list[dict[str, Any]] = []
    for i, key in enumerate(keys):
        step, pending, cur_panel = process_press(km, cur_panel, pending, key, i)
        steps.append(step)

    executes = [s for s in steps if s["kind"] == "execute"]
    expected_command = question.get("command")
    expected_panel = question.get("target_panel") or question.get("start_panel")
    command_ok = (len(executes) == 1 and executes[0]["command"] == expected_command)
    panel_ok = (len(executes) == 1 and executes[-1]["panel_after"] == expected_panel)
    single_execution = len(executes) == 1
    correct = single_execution and command_ok and panel_ok

    actual = None
    if executes:
        last_exec = executes[-1]
        actual = {
            "command": last_exec["command"],
            "panel": last_exec["panel_after"],
            "panel_name": km.panel_name(last_exec["panel_after"]),
            "matched_keys": list(last_exec["matched_keys"]),
        }
    return {
        "correct": correct,
        "answerable": question_answerable(document, question),
        "single_execution": single_execution,
        "command_ok": command_ok,
        "panel_ok": panel_ok,
        "execution_count": len(executes),
        "expected": {
            "command": expected_command,
            "panel": expected_panel,
            "panel_name": km.panel_name(expected_panel) if expected_panel in km.panels else expected_panel,
        },
        "actual": actual,
        "final_panel": cur_panel,
        "final_panel_name": km.panel_name(cur_panel),
        "final_pending": pending,
        "keys": keys,
        "key_text": format_keys(keys),
        "steps": steps,
    }


def grade_submission(document: dict[str, Any], questions: list[dict[str, Any]],
                     answers: list[Any]) -> dict[str, Any]:
    """交卷重判：用**当时已保存的同一份新版**按题序重判每题的实际整串输入。

    * 先检查题目是否仍可作答（面板还在、且面板上仍有命令）；第一道失效题即
      ``first_failure``，该题与后面的成绩全部作废；
    * 可作答的题用 :func:`grade_answer` 重判；
    * 全部通过才 ``completed=True``。
    """
    if not isinstance(questions, list) or not questions:
        raise PracticeError(["题目列表为空，无法交卷"])
    if not isinstance(answers, list) or len(answers) != len(questions):
        raise PracticeError(["答题数量与题目数量不一致"])

    results: list[dict[str, Any]] = []
    first_failure: int | None = None
    completed = True

    for i, (question, raw) in enumerate(zip(questions, answers)):
        answerable = question_answerable(document, question)
        if not answerable:
            # 第一道失效题：本题与后面的成绩作废
            first_failure = i
            completed = False
            results.append({
                "index": i,
                "status": "invalid",
                "answerable": False,
                "correct": False,
                "voided": True,
                "message": "该题在当前新版键表上已无可用按法，成绩作废，请重新选题",
            })
            for j in range(i + 1, len(questions)):
                results.append({
                    "index": j,
                    "status": "voided",
                    "answerable": question_answerable(document, questions[j]),
                    "correct": False,
                    "voided": True,
                    "message": "前面出现失效题，本题成绩一并作废",
                })
            break

        try:
            keys = normalize_answer(raw)
        except PracticeError as exc:
            keys = []
            detail = exc.args[0][0]
        else:
            detail = ""
        if not keys:
            verdict = {
                "index": i,
                "status": "invalid_answer",
                "answerable": True,
                "correct": False,
                "voided": False,
                "message": detail or "答题输入不合法",
            }
        else:
            g = grade_answer(document, question, keys)
            verdict = {
                "index": i,
                "status": "correct" if g["correct"] else "wrong",
                "answerable": True,
                "correct": g["correct"],
                "voided": False,
                "command_ok": g["command_ok"],
                "panel_ok": g["panel_ok"],
                "single_execution": g["single_execution"],
                "actual": g["actual"],
                "expected": g["expected"],
                "key_text": g["key_text"],
                "final_panel": g["final_panel"],
                "final_panel_name": g["final_panel_name"],
                "message": "通过" if g["correct"] else "重判未通过",
            }
        if not verdict["correct"] and first_failure is None:
            first_failure = i
            completed = False
        results.append(verdict)

    return {
        "completed": completed,
        "first_failure": first_failure,
        "results": results,
        "total": len(questions),
        "passed": sum(1 for r in results if r.get("correct")),
    }
