"""新版快捷键练习：组题、逐题判定、交卷重判的领域逻辑测试。"""

from __future__ import annotations

import copy

import pytest

from app.engine import normalize_document
from app.practice import (
    MAX_QUESTION_COUNT,
    PracticeError,
    generate_questions,
    grade_answer,
    grade_submission,
    normalize_answer,
    public_questions,
    question_answerable,
)
from app.seed import seed_normalized


def _minimal_doc():
    """edit -> term -> edit 的两面板小键表，便于精确断言题链。"""
    doc = {
        "old": {"panels": {
            "edit": {"name": "编辑", "bindings": [
                {"keys": ["s"], "command": "保存", "target": None},
                {"keys": ["g", "t"], "command": "去术语", "target": "term"}]},
            "term": {"name": "术语", "bindings": [
                {"keys": ["Esc"], "command": "回编辑", "target": "edit"}]},
        }},
        "new": {"panels": {
            "edit": {"name": "编辑", "bindings": [
                {"keys": ["s"], "command": "保存", "target": None},
                {"keys": ["g", "t"], "command": "去术语", "target": "term"},
                {"keys": ["g", "g"], "command": "两键命令", "target": None}]},
            "term": {"name": "术语", "bindings": [
                {"keys": ["Esc"], "command": "回编辑", "target": "edit"},
                {"keys": ["a"], "command": "加术语", "target": None}]},
        }},
    }
    return normalize_document(doc)


# ---------------------------------------------------------------------------
# 组题
# ---------------------------------------------------------------------------

def test_generate_questions_chains_panels_from_start():
    doc = _minimal_doc()
    pack = generate_questions(doc, "edit", count=4, seed=1)
    qs = pack["questions"]
    assert qs[0]["start_panel"] == "edit"
    # 每下一题的起始面板必须是上一题命令的到达面板
    for prev, nxt in zip(qs, qs[1:]):
        expected_arrival = prev["target_panel"] or prev["start_panel"]
        assert nxt["start_panel"] == expected_arrival
    assert all(q["command"] for q in qs)
    assert all(q["keys"] and len(q["keys"]) <= 2 for q in qs)


def test_generate_questions_seed_is_reproducible():
    doc = seed_normalized()
    a = generate_questions(doc, "edit", count=6, seed=123)
    b = generate_questions(doc, "edit", count=6, seed=123)
    sig = [(q["start_panel"], q["command"], q["target_panel"]) for q in a["questions"]]
    sig_b = [(q["start_panel"], q["command"], q["target_panel"]) for q in b["questions"]]
    assert sig == sig_b
    assert a["seed"] == 123


def test_generate_questions_count_capped():
    doc = seed_normalized()
    pack = generate_questions(doc, "edit", count=999)
    assert len(pack["questions"]) <= MAX_QUESTION_COUNT
    assert pack["requested_count"] == MAX_QUESTION_COUNT


def test_generate_questions_unknown_panel_raises():
    doc = _minimal_doc()
    with pytest.raises(PracticeError):
        generate_questions(doc, "nope", count=3)


def test_generate_questions_empty_panel_raises():
    doc = _minimal_doc()
    doc["new"]["panels"]["term"]["bindings"] = []
    with pytest.raises(PracticeError) as ei:
        generate_questions(doc, "term", count=3)
    assert "没有可用命令" in ei.value.args[0][0]


def test_generate_questions_truncates_when_chain_dries_up():
    # 只有一个面板、一条命令：第二题仍可在同面板继续（staying 命令），
    # 但把唯一命令删掉后无法出题；这里验证 truncated 字段在受限时出现。
    doc = normalize_document({
        "old": {"panels": {"p": {"name": "P", "bindings": []}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "唯一命令", "target": None}]}}},
    })
    pack = generate_questions(doc, "p", count=3, seed=5)
    # 同面板 staying 命令可以一直出，故题数应满足请求（不截断）
    assert len(pack["questions"]) == 3
    assert pack["truncated"] is False


def test_public_questions_strip_answer_keys():
    doc = _minimal_doc()
    pack = generate_questions(doc, "edit", count=3, seed=2)
    pub = public_questions(pack)
    for q in pub["questions"]:
        # 正确按法（keys / key_text）与内部标识均不得出现在下发题面里
        assert "keys" not in q
        assert "key_text" not in q
        assert "binding_id" not in q
        assert q["command"] and "start_panel" in q
    # 内部题包仍保留正确按法
    assert "keys" in pack["questions"][0]
    assert "key_text" in pack["questions"][0]


# ---------------------------------------------------------------------------
# 输入归一化
# ---------------------------------------------------------------------------

def test_normalize_answer_rules():
    assert normalize_answer(["g"]) == ["g"]
    assert normalize_answer(["g", "t"]) == ["g", "t"]
    with pytest.raises(PracticeError):
        normalize_answer([])
    with pytest.raises(PracticeError):
        normalize_answer(["a", "b", "c"])
    with pytest.raises(PracticeError):
        normalize_answer(["a", " "])


# ---------------------------------------------------------------------------
# 逐题判定
# ---------------------------------------------------------------------------

def test_grade_single_key_correct():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "保存", "target_panel": None}
    g = grade_answer(doc, q, ["s"])
    assert g["correct"] is True
    assert g["single_execution"] is True
    assert g["command_ok"] and g["panel_ok"]
    assert g["actual"]["command"] == "保存"
    assert g["actual"]["panel"] == "edit"  # target=None -> 留在原面板


def test_grade_two_key_switch_correct():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "去术语", "target_panel": "term"}
    g = grade_answer(doc, q, ["g", "t"])
    assert g["correct"] is True
    assert g["actual"]["panel"] == "term"
    # 第一键等待、第二键执行：整串恰好一个命令
    assert g["execution_count"] == 1
    assert g["steps"][0]["kind"] == "wait"
    assert g["steps"][1]["kind"] == "execute"


def test_grade_wrong_command_stays_on_question():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "去术语", "target_panel": "term"}
    g = grade_answer(doc, q, ["s"])  # 触发的是「保存」
    assert g["correct"] is False
    assert g["command_ok"] is False
    assert g["panel_ok"] is False
    assert g["actual"]["command"] == "保存"


def test_grade_wrong_panel_even_with_right_command():
    # 命令对但到达面板不符 -> 仍判错
    doc = normalize_document({
        "old": {"panels": {"p": {"name": "P", "bindings": []}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "同命令", "target": None}]},
            "q": {"name": "Q", "bindings": []}}},
    })
    q = {"start_panel": "p", "command": "同命令", "target_panel": "q"}
    g = grade_answer(doc, q, ["a"])
    assert g["command_ok"] is True
    assert g["panel_ok"] is False
    assert g["correct"] is False


def test_grade_no_execution_is_wrong():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "保存", "target_panel": None}
    g = grade_answer(doc, q, ["z"])  # 无绑定
    assert g["correct"] is False
    assert g["execution_count"] == 0
    assert g["actual"] is None


def test_grade_reprocessed_two_key_string_single_execution():
    # g x：gx 未绑定，x 重处理命中单键 -> 整串恰好一个命令（x 的命令）
    doc = seed_normalized()
    q = {"start_panel": "edit", "command": "剪切选中译文", "target_panel": None}
    g = grade_answer(doc, q, ["g", "x"])
    assert g["execution_count"] == 1
    assert g["correct"] is True
    assert g["steps"][1]["reprocessed"] is True


def test_grade_two_executions_in_string_is_wrong():
    # 两个单键命令连按 -> 整串触发两个命令，违反「整串只执行一个命令」
    doc = normalize_document({
        "old": {"panels": {"p": {"name": "P", "bindings": []}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "A", "target": None},
            {"keys": ["b"], "command": "B", "target": None}]}}},
    })
    q = {"start_panel": "p", "command": "A", "target_panel": None}
    g = grade_answer(doc, q, ["a", "b"])
    assert g["execution_count"] == 2
    assert g["single_execution"] is False
    assert g["correct"] is False


def test_grade_rejects_over_two_keys():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "保存", "target_panel": None}
    with pytest.raises(PracticeError):
        grade_answer(doc, q, ["a", "b", "c"])


def test_grade_answerable_flag():
    doc = _minimal_doc()
    q = {"start_panel": "edit", "command": "保存", "target_panel": None}
    assert grade_answer(doc, q, ["s"])["answerable"] is True
    doc2 = copy.deepcopy(doc)
    doc2["new"]["panels"]["edit"]["bindings"] = []
    assert question_answerable(doc2, q) is False
    # 面板被删
    doc3 = copy.deepcopy(doc)
    del doc3["new"]["panels"]["edit"]
    assert question_answerable(doc3, q) is False


# ---------------------------------------------------------------------------
# 交卷重判
# ---------------------------------------------------------------------------

def test_submit_all_correct_completes():
    doc = seed_normalized()
    pack = generate_questions(doc, "edit", count=5, seed=11)
    answers = [q["keys"] for q in pack["questions"]]
    v = grade_submission(doc, pack["questions"], answers)
    assert v["completed"] is True
    assert v["passed"] == 5
    assert v["first_failure"] is None
    assert all(r["status"] == "correct" for r in v["results"])


def test_submit_uses_saved_keymap_not_question_embedded_keys():
    # 交卷只带 questions（题面）+ answers（实际整串）；改键后用新保存版重判
    doc = seed_normalized()
    pack = generate_questions(doc, "edit", count=3, seed=9)
    answers = [q["keys"] for q in pack["questions"]]
    # 模拟保存了一份新版：把第 1 题起始面板上的目标命令改名 -> 重判应失败
    doc2 = copy.deepcopy(doc)
    q0 = pack["questions"][0]
    panel = doc2["new"]["panels"][q0["start_panel"]]
    for b in panel["bindings"]:
        if b["command"] == q0["command"]:
            b["command"] = "改键后的新命令名"
    v = grade_submission(doc2, pack["questions"], answers)
    assert v["completed"] is False
    assert v["first_failure"] == 0
    assert v["results"][0]["status"] == "wrong"


def test_submit_first_invalid_question_voids_itself_and_later():
    # 用受控小键表：题链 edit -> term -> edit，清空 term 面板只让第 2 题失效
    doc = _minimal_doc()
    pack = generate_questions(doc, "edit", count=4, seed=1)
    # 找到第一个起始面板为 term 的题（其前面的题都在 edit 上，保持有效）
    dead_idx = next(i for i, q in enumerate(pack["questions"]) if q["start_panel"] == "term")
    answers = [q["keys"] for q in pack["questions"]]
    doc2 = copy.deepcopy(doc)
    doc2["new"]["panels"]["term"]["bindings"] = []
    v = grade_submission(doc2, pack["questions"], answers)
    assert v["completed"] is False
    assert v["first_failure"] == dead_idx
    assert v["results"][dead_idx]["status"] == "invalid"
    assert v["results"][dead_idx]["voided"] is True
    for r in v["results"][dead_idx + 1:]:
        assert r["voided"] is True and r["status"] == "voided"
    # 前面的题仍正常重判
    assert all(r["status"] == "correct" for r in v["results"][:dead_idx])


def test_submit_wrong_answer_marks_first_failure_but_keeps_other_results():
    doc = seed_normalized()
    pack = generate_questions(doc, "edit", count=4, seed=4)
    answers = [q["keys"] for q in pack["questions"]]
    # 用一个该面板上必然未绑定的键，保证第 2 题重判不触发命令 -> 未通过
    answers[1] = ["未绑定键Ω"]
    v = grade_submission(doc, pack["questions"], answers)
    assert v["completed"] is False
    # 第一道未通过题被记录，后续题仍给出各自重判结论（未被作废，因为题面仍有效）
    assert v["first_failure"] == 1
    assert v["results"][1]["status"] == "wrong"
    assert all(not r["voided"] for r in v["results"])


def test_submit_invalid_answer_payload():
    doc = _minimal_doc()
    pack = generate_questions(doc, "edit", count=2, seed=3)
    with pytest.raises(PracticeError):
        grade_submission(doc, pack["questions"], [["s"]])  # 数量不一致
    v = grade_submission(doc, pack["questions"], [["s"], []])  # 空答案
    assert v["completed"] is False
    assert v["results"][1]["status"] == "invalid_answer"


def test_malformed_question_is_treated_as_invalid_not_crash():
    doc = seed_normalized()
    # 非 dict 题面 / 缺起始面板：判为失效而不是抛异常
    assert question_answerable(doc, None) is False
    assert question_answerable(doc, {}) is False
    v = grade_submission(doc, [None, {}], [["s"], ["s"]])
    assert v["completed"] is False
    assert v["first_failure"] == 0
    assert v["results"][0]["status"] == "invalid"
    assert all(r["voided"] for r in v["results"])
