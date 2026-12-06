"""核心引擎测试：校验规则、逐键状态机、最短差异 BFS（含暴力 oracle）。"""

from __future__ import annotations

import itertools
import random

import pytest

from app.engine import (
    KeymapError,
    collect_alphabet,
    find_shortest_divergence,
    normalize_document,
    parse_key_text,
    replay,
    simulate_version,
)
from app.seed import seed_normalized


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def _doc(old_bindings, new_bindings=None, panels_old=None, panels_new=None):
    if new_bindings is None:
        new_bindings = old_bindings
    return {
        "old": {"panels": panels_old or {"p": {"name": "P", "bindings": old_bindings}}},
        "new": {"panels": panels_new or {"p": {"name": "P", "bindings": new_bindings}}},
    }


def test_valid_document_normalizes_ids():
    doc = _doc([{"keys": ["g", "g"], "command": "GG", "target": None}])
    out = normalize_document(doc)
    b = out["old"]["panels"]["p"]["bindings"][0]
    assert b["id"].startswith("b-")
    assert b["keys"] == ["g", "g"]


def test_duplicate_sequence_same_panel_rejected():
    doc = _doc([
        {"keys": ["g", "g"], "command": "A"},
        {"keys": ["g", "g"], "command": "B"},
    ])
    with pytest.raises(KeymapError) as ei:
        normalize_document(doc)
    assert any("已绑定" in e for e in ei.value.errors)


def test_sequence_max_two_keys():
    doc = _doc([{"keys": ["a", "b", "c"], "command": "X"}])
    with pytest.raises(KeymapError) as ei:
        normalize_document(doc)
    assert any("最多 2 键" in e for e in ei.value.errors)


def test_empty_command_rejected():
    doc = _doc([{"keys": ["a"], "command": "  "}])
    with pytest.raises(KeymapError):
        normalize_document(doc)


def test_target_must_exist_in_same_version():
    doc = _doc([{"keys": ["a"], "command": "X", "target": "ghost"}])
    with pytest.raises(KeymapError) as ei:
        normalize_document(doc)
    assert any("不存在" in e for e in ei.value.errors)


def test_single_and_two_key_same_first_key_allowed():
    # 单键 g 与两键 gg 共存：首键 g 有单键命令时立即执行单键（题述优先级）。
    doc = _doc([
        {"keys": ["g"], "command": "单键G"},
        {"keys": ["g", "g"], "command": "两键GG"},
    ])
    out = normalize_document(doc)
    assert len(out["old"]["panels"]["p"]["bindings"]) == 2


# ---------------------------------------------------------------------------
# 逐键状态机
# ---------------------------------------------------------------------------

def test_single_key_executes_immediately():
    doc = _doc([{"keys": ["a"], "command": "A"}])
    tr = simulate_version(doc["old"], "p", ["a"])
    s = tr["steps"][0]
    assert s["kind"] == "execute"
    assert s["command"] == "A"
    assert s["matched_keys"] == ["a"]
    assert tr["final_pending"] is None


def test_prefix_waits_then_matches():
    doc = _doc([{"keys": ["g", "g"], "command": "GG"}])
    tr = simulate_version(doc["old"], "p", ["g", "g"])
    assert tr["steps"][0]["kind"] == "wait"
    assert tr["steps"][0]["pending_after"] == "g"
    assert tr["steps"][1]["kind"] == "execute"
    assert tr["steps"][1]["command"] == "GG"
    assert tr["final_pending"] is None


def test_continuation_miss_reprocesses_as_first_key_single():
    # g 是 gg 开头但没有 g 单键；gx 未绑定；x 有单键 -> 第二步执行 x。
    doc = _doc([
        {"keys": ["g", "g"], "command": "GG"},
        {"keys": ["x"], "command": "X单键"},
    ])
    tr = simulate_version(doc["old"], "p", ["g", "x"])
    s1 = tr["steps"][1]
    assert s1["kind"] == "execute"
    assert s1["command"] == "X单键"
    assert s1["reprocessed"] is True
    assert s1["matched_keys"] == ["x"]


def test_continuation_miss_reprocesses_into_wait():
    # gx 未绑定；x 是 xy 的开头且无 x 单键 -> 重处理后进入等待。
    doc = _doc([
        {"keys": ["g", "g"], "command": "GG"},
        {"keys": ["x", "y"], "command": "XY"},
    ])
    tr = simulate_version(doc["old"], "p", ["g", "x"])
    s1 = tr["steps"][1]
    assert s1["kind"] == "wait"
    assert s1["pending_after"] == "x"
    assert s1["reprocessed"] is True


def test_continuation_miss_reprocesses_to_none():
    doc = _doc([{"keys": ["g", "g"], "command": "GG"}])
    tr = simulate_version(doc["old"], "p", ["g", "x"])
    assert tr["steps"][1]["kind"] == "none"
    assert tr["steps"][1]["pending_after"] is None


def test_panel_switch_changes_next_key_context():
    doc = {
        "old": {"panels": {
            "edit": {"name": "编辑", "bindings": [
                {"keys": ["g", "t"], "command": "去术语", "target": "term"}]},
            "term": {"name": "术语", "bindings": [
                {"keys": ["c"], "command": "术语复制", "target": None}]},
        }},
        "new": {"panels": {
            "edit": {"name": "编辑", "bindings": [
                {"keys": ["g", "t"], "command": "去术语", "target": "term"}]},
            "term": {"name": "术语", "bindings": [
                {"keys": ["c"], "command": "术语复制", "target": None}]},
        }},
    }
    tr = simulate_version(doc["old"], "edit", ["g", "t", "c"])
    assert tr["steps"][1]["panel_after"] == "term"
    assert tr["steps"][2]["command"] == "术语复制"
    assert tr["final_panel"] == "term"


def test_pending_survives_only_within_sequence():
    # 等待续键期间不会因为面板外的东西变化；两键执行后 pending 清空。
    doc = _doc([{"keys": ["a", "b"], "command": "AB"}, {"keys": ["b"], "command": "B"}])
    tr = simulate_version(doc["old"], "p", ["a", "b"])
    assert tr["steps"][0]["kind"] == "wait"
    assert tr["steps"][1]["command"] == "AB"  # 优先匹配两键，而不是 b 单键
    assert tr["steps"][1]["matched_keys"] == ["a", "b"]


# ---------------------------------------------------------------------------
# 搜索
# ---------------------------------------------------------------------------

def test_search_finds_length_one_command_change():
    doc = _doc([{"keys": ["a"], "command": "旧命令"}],
               [{"keys": ["a"], "command": "新命令"}])
    res = find_shortest_divergence(doc, "p")
    assert res["found"] is True
    assert res["keys"] == ["a"]
    assert res["length"] == 1
    assert res["divergence_index"] == 0


def test_search_counts_command_vs_no_action():
    doc = _doc([{"keys": ["a"], "command": "有"}], [])
    res = find_shortest_divergence(doc, "p")
    assert res["found"] is True
    assert res["keys"] == ["a"]
    assert res["old_step"]["kind"] == "execute"
    assert res["new_step"]["kind"] == "none"


def test_search_not_found_for_identical_maps():
    doc = seed_normalized()
    same = {"old": doc["old"], "new": doc["old"]}
    res = find_shortest_divergence(same, "edit")
    assert res["found"] is False
    assert "一致" in res["message"]


def test_seed_search_answer_is_gg():
    doc = seed_normalized()
    res = find_shortest_divergence(doc, "edit")
    assert res["found"] is True
    assert res["keys"] == ["g", "g"]
    assert res["divergence_index"] == 1
    assert res["old_step"]["command"] == "跳到首句段"
    assert res["new_step"]["command"] == "打开术语库面板"
    # 新版执行后切到 term，旧版留在 edit
    assert res["new_step"]["panel_after"] == "term"
    assert res["old_step"]["panel_after"] == "edit"


def test_search_other_seed_panels():
    doc = seed_normalized()
    # term 面板 gg 命令不同 -> 答案 gg
    res = find_shortest_divergence(doc, "term")
    assert res["found"] and res["keys"] == ["g", "g"]
    assert res["old_step"]["command"] == "跳到术语库顶部"
    assert res["new_step"]["command"] == "批量导入术语"


def test_replay_comparison_marks_first_divergence():
    doc = seed_normalized()
    r = replay(doc, "edit", ["g", "g"])
    assert r["first_divergence"] == 1
    assert r["comparison"][0]["commands_equal"] is True
    assert r["comparison"][1]["divergent"] is True


def test_parse_key_text_variants():
    assert parse_key_text("gg") == ["g", "g"]
    assert parse_key_text("g t") == ["g", "t"]
    assert parse_key_text("  g  t  ") == ["g", "t"]
    assert parse_key_text("Enter", ["Enter", "E"]) == ["Enter"]
    assert parse_key_text("") == []


def test_alphabet_scopes():
    doc = seed_normalized()
    union = collect_alphabet(doc, "union")
    inter = collect_alphabet(doc, "intersection")
    assert "Shift+Enter" in union
    # Shift+Enter 只在新版? 实际两版 find 都有；构造一个仅新版的键验证并集/交集
    doc2 = {
        "old": {"panels": {"p": {"name": "P", "bindings": [{"keys": ["a"], "command": "A"}]}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["a"], "command": "A"}, {"keys": ["z"], "command": "Z"}]}}},
    }
    assert "z" in collect_alphabet(doc2, "union")
    assert "z" not in collect_alphabet(doc2, "intersection")


# ---------------------------------------------------------------------------
# 暴力 oracle：对随机小键表枚举所有短串，验证 BFS 的最短性与字典序
# ---------------------------------------------------------------------------

def _brute_force_shortest(doc, start_panel, alphabet, max_len):
    """枚举长度 1..max_len 的所有串，返回首个（按长度、字典序）差异串。"""
    for length in range(1, max_len + 1):
        for combo in itertools.product(alphabet, repeat=length):
            r = replay(doc, start_panel, list(combo))
            if r["first_divergence"] is not None:
                return list(combo)
    return None


@pytest.mark.parametrize("seed", range(60))
def test_bfs_matches_brute_force_oracle(seed):
    rng = random.Random(seed)
    alphabet = ["a", "b", "c"]
    panel = "p"
    commands = [f"cmd-{i}" for i in range(6)]

    def random_version(tag):
        r = random.Random(9000 + seed * 7 + tag)
        bindings = []
        # 随机单键：约一半概率绑定，命令取自共享池（两版可能相同也可能不同）
        for k in alphabet:
            if r.random() < 0.6:
                bindings.append({"keys": [k], "command": r.choice(commands), "target": None})
        # 随机两键
        for k1 in alphabet:
            for k2 in alphabet:
                if r.random() < 0.25:
                    bindings.append({"keys": [k1, k2], "command": r.choice(commands),
                                     "target": None})
        return {"panels": {panel: {"name": panel, "bindings": bindings}}}

    doc = normalize_document({"old": random_version(1), "new": random_version(2)})

    bfs = find_shortest_divergence(doc, panel, alphabet=alphabet)
    oracle = _brute_force_shortest(doc, panel, alphabet, max_len=5)

    if oracle is not None:
        # 暴力枚举在深度 5 内找到的最短串，必须与 BFS 答案完全一致
        assert bfs["found"] is True
        assert bfs["keys"] == oracle
        return

    if bfs["found"]:
        # BFS 说更深处才有：直接验证其答案确实在最后一步产生差异，
        # 且所有更短串（深度 < L，L 通常很小）都无差异。
        L = len(bfs["keys"])
        assert L > 5
        trace = replay(doc, panel, bfs["keys"])
        assert trace["first_divergence"] == L - 1
        for length in range(1, min(L, 6)):
            for combo in itertools.product(alphabet, repeat=length):
                r = replay(doc, panel, list(combo))
                assert r["first_divergence"] is None, f"存在更短差异 {combo}"
    else:
        # 两边状态空间有限且 BFS 已遍历联合状态图；深度 5 枚举也无差异
        assert oracle is None


def test_bfs_follows_panel_switch_into_divergent_panel():
    # 从 find 面板出发：find 两版完全一致，但 Esc 会把两版都带回 edit，
    # edit 的 gg 已改版 -> 最短差异串为 Esc g g（3 键），验证面板上下文参与搜索。
    doc = seed_normalized()
    res = find_shortest_divergence(doc, "find")
    assert res["found"] is True
    assert res["keys"] == ["Esc", "g", "g"]
    assert res["divergence_index"] == 2


def test_bfs_not_found_when_reachable_graph_identical():
    # 孤立面板且两版键表逐字相同：遍历整个联合状态图也找不到差异。
    doc = _doc([
        {"keys": ["a"], "command": "A"},
        {"keys": ["g", "g"], "command": "GG"},
    ])
    same = {"old": doc["old"], "new": doc["old"]}
    res = find_shortest_divergence(same, "p")
    assert res["found"] is False
    assert "一致" in res["message"]
