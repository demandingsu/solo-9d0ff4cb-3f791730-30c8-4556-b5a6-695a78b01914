"""译文编辑器键表差异排查 —— 核心领域引擎（不依赖 Flask）。

本模块只处理纯数据：

* 键表文档结构 ``document``::

    {
      "old": {"panels": {panel_id: {"name": "面板名", "bindings": [binding, ...]}}},
      "new": {"panels": {panel_id: {"name": "面板名", "bindings": [binding, ...]}}}
    }

  每条 binding::

    {"id": "b1", "keys": ["g", "g"], "command": "跳到译文开头", "target": "edit"}

  - ``keys`` 长度为 1（单键序列）或 2（两键序列）；
  - ``target`` 为执行后切到的面板 id，``None`` 表示留在当前面板。

* :func:`simulate_version` 严格按题述规则逐键处理；
* :func:`replay` 同时重放两版并给出每步对比；
* :func:`find_shortest_divergence` 在两版联合状态空间上做 BFS，
  求最短的、使两版在同一步触发不同命令的按键串。
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Any, Iterable

MAX_SEQUENCE_LEN = 2
MAX_KEY_LEN = 16
MAX_COMMAND_LEN = 120
MAX_BINDINGS_PER_PANEL = 300

VERSION_IDS = ("old", "new")
VERSION_LABELS = {"old": "旧版键表", "new": "新版键表"}


class KeymapError(ValueError):
    """键表文档不满足录入约束。"""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ---------------------------------------------------------------------------
# 校验与归一化
# ---------------------------------------------------------------------------

def _clean_text(value: Any, field: str, errors: list[str], *, required: bool = True,
                max_len: int = MAX_COMMAND_LEN) -> str | None:
    if value is None:
        if required:
            errors.append(f"{field}不能为空")
        return None
    if not isinstance(value, str):
        errors.append(f"{field}必须是文本")
        return None
    text = value.strip()
    if required and not text:
        errors.append(f"{field}不能为空")
        return None
    if len(text) > max_len:
        errors.append(f"{field}长度不能超过 {max_len} 个字符")
        return text[:max_len]
    return text


def normalize_document(document: dict[str, Any]) -> dict[str, Any]:
    """校验并返回归一化后的键表文档；非法时抛 :class:`KeymapError`。"""
    if not isinstance(document, dict):
        raise KeymapError(["键表文档必须是对象"])

    errors: list[str] = []
    result: dict[str, Any] = {"old": {"panels": {}}, "new": {"panels": {}}}
    used_ids: set[str] = set()

    def new_id(prefix: str) -> str:
        import uuid
        while True:
            cand = f"{prefix}-{uuid.uuid4().hex[:8]}"
            if cand not in used_ids:
                used_ids.add(cand)
                return cand

    for version in VERSION_IDS:
        vdoc = document.get(version)
        if not isinstance(vdoc, dict):
            errors.append(f"{VERSION_LABELS[version]}缺少 panels 对象")
            continue
        panels_in = vdoc.get("panels")
        if not isinstance(panels_in, dict):
            errors.append(f"{VERSION_LABELS[version]}的 panels 必须是对象")
            continue

        panels_out: dict[str, Any] = {}
        for raw_pid, pdoc in panels_in.items():
            pid = str(raw_pid).strip()
            if not pid:
                errors.append(f"{VERSION_LABELS[version]}存在空的面板 id")
                continue
            if pid in panels_out:
                errors.append(f"{VERSION_LABELS[version]}面板 id 重复：{pid}")
                continue
            if not isinstance(pdoc, dict):
                errors.append(f"{VERSION_LABELS[version]}面板 {pid} 的内容必须是对象")
                continue

            pname = _clean_text(pdoc.get("name"), f"{VERSION_LABELS[version]}面板 {pid} 的名称",
                                errors, max_len=40) or pid
            bindings_in = pdoc.get("bindings", [])
            if not isinstance(bindings_in, list):
                errors.append(f"{VERSION_LABELS[version]}面板 {pid} 的 bindings 必须是数组")
                continue
            if len(bindings_in) > MAX_BINDINGS_PER_PANEL:
                errors.append(
                    f"{VERSION_LABELS[version]}面板 {pid} 的命令数超过上限 {MAX_BINDINGS_PER_PANEL}")
                continue

            bindings_out: list[dict[str, Any]] = []
            seen_sequences: set[tuple[str, ...]] = set()
            panel_target_ids: set[str] = set()

            # 先收集本面板内合法的面板 id（target 引用校验用）
            for raw_b in bindings_in:
                if isinstance(raw_b, dict) and raw_b.get("target"):
                    t = str(raw_b.get("target")).strip()
                    if t:
                        panel_target_ids.add(t)

            for idx, raw_b in enumerate(bindings_in):
                where = f"{VERSION_LABELS[version]}面板「{pname}」第 {idx + 1} 条命令"
                if not isinstance(raw_b, dict):
                    errors.append(f"{where}必须是对象")
                    continue

                raw_keys = raw_b.get("keys")
                if not isinstance(raw_keys, list) or not raw_keys:
                    errors.append(f"{where}缺少按键序列（至少一个键）")
                    continue
                if len(raw_keys) > MAX_SEQUENCE_LEN:
                    errors.append(f"{where}的按键序列最多 {MAX_SEQUENCE_LEN} 键")
                    continue

                keys: list[str] = []
                key_ok = True
                for ki, raw_k in enumerate(raw_keys):
                    if not isinstance(raw_k, str):
                        errors.append(f"{where}第 {ki + 1} 个键必须是文本")
                        key_ok = False
                        continue
                    k = raw_k.strip()
                    if not k:
                        errors.append(f"{where}第 {ki + 1} 个键为空")
                        key_ok = False
                    elif any(ch.isspace() for ch in k):
                        errors.append(f"{where}的键 {raw_k!r} 不能包含空格（空格键请填写 Space）")
                        key_ok = False
                    elif len(k) > MAX_KEY_LEN:
                        errors.append(f"{where}的键 {k!r} 长度超过 {MAX_KEY_LEN}")
                        key_ok = False
                    else:
                        keys.append(k)
                if not key_ok or len(keys) != len(raw_keys):
                    continue

                command = _clean_text(raw_b.get("command"), f"{where}的命令名", errors)
                if command is None:
                    continue

                target_raw = raw_b.get("target")
                target: str | None = None
                if target_raw is not None and str(target_raw).strip():
                    target = str(target_raw).strip()
                    if len(target) > 40:
                        errors.append(f"{where}的目标面板 id 过长")
                        target = None
                    elif target not in panels_in:
                        errors.append(
                            f"{where}指定的切换面板 {target!r} 在{VERSION_LABELS[version]}中不存在")
                        target = None

                seq = tuple(keys)
                if seq in seen_sequences:
                    errors.append(
                        f"{where}：同一面板内按键序列 {format_keys(list(seq))} 已绑定过命令，"
                        f"一个序列只能绑一条命令")
                    continue
                seen_sequences.add(seq)

                bid = raw_b.get("id")
                if not isinstance(bid, str) or not bid.strip():
                    bid = new_id("b")
                else:
                    bid = bid.strip()
                    if bid in used_ids:
                        bid = new_id("b")
                    used_ids.add(bid)

                bindings_out.append({
                    "id": bid,
                    "keys": keys,
                    "command": command,
                    "target": target,
                })

            panels_out[pid] = {"name": pname, "bindings": bindings_out}
        result[version]["panels"] = panels_out

    if errors:
        raise KeymapError(errors)
    return result


def validate_document(document: dict[str, Any]) -> list[str]:
    """不抛异常的校验入口，返回错误列表（空列表表示合法）。"""
    try:
        normalize_document(document)
    except KeymapError as exc:
        return exc.errors
    return []


# ---------------------------------------------------------------------------
# 键的工具
# ---------------------------------------------------------------------------

def format_keys(keys: Iterable[str]) -> str:
    """把键序列格式化成可读串：单字符连写（``gg``），多字符键用空格分隔。"""
    ks = list(keys)
    if all(len(k) == 1 for k in ks):
        return "".join(ks)
    return " ".join(ks)


def parse_key_text(text: str, alphabet: Iterable[str] | None = None) -> list[str]:
    """把网页输入框文本解析成键 token 列表。

    规则：

    * 含空白时按空白切分，每个片段是一个键（如 ``g t``、``Ctrl+s Enter``）；
    * 不含空白时按字符拆分（``gg`` -> ``['g','g']``）；若字母表中存在多字符键，
      则按最长匹配优先做贪心切分（``Enter`` 可整体识别）。
    """
    if text is None:
        return []
    raw = text.strip()
    if not raw:
        return []
    if any(ch.isspace() for ch in raw):
        return [tok for tok in re_split_ws(raw) if tok]

    tokens = sorted(set(alphabet or []), key=lambda k: (-len(k), k))
    out: list[str] = []
    i = 0
    while i < len(raw):
        matched = None
        for tok in tokens:
            if tok and raw.startswith(tok, i):
                matched = tok
                break
        if matched is not None:
            out.append(matched)
            i += len(matched)
        else:
            out.append(raw[i])
            i += 1
    return out


def re_split_ws(text: str) -> list[str]:
    import re
    return re.split(r"\s+", text)


def collect_alphabet(document: dict[str, Any], scope: str = "union") -> list[str]:
    """收集搜索用键表字母表。

    ``scope='union'``（默认）：新旧两版所有面板中出现过的键的并集；
    ``scope='intersection'``：两版都出现过的键；
    ``scope='old'`` / ``'new'``：只取某一版。
    """
    docs = document if "old" in document and "new" in document else None
    if docs is None:
        return []
    per_version: dict[str, set[str]] = {v: set() for v in VERSION_IDS}
    for v in VERSION_IDS:
        for panel in document.get(v, {}).get("panels", {}).values():
            for b in panel.get("bindings", []):
                for k in b.get("keys", []):
                    per_version[v].add(k)
    if scope == "union":
        keys = per_version["old"] | per_version["new"]
    elif scope == "intersection":
        keys = per_version["old"] & per_version["new"]
    elif scope in per_version:
        keys = per_version[scope]
    else:
        keys = per_version["old"] | per_version["new"]
    # 确定性顺序：先按长度再按 Unicode 码位，保证最短串的平局选择可复现。
    return sorted(keys, key=lambda k: (len(k), k))


def all_panel_ids(document: dict[str, Any]) -> list[dict[str, str]]:
    """返回两版出现过的全部面板（按首次出现顺序），附各版名称。"""
    order: list[str] = []
    info: dict[str, dict[str, str]] = {}
    for v in VERSION_IDS:
        for pid, panel in document.get(v, {}).get("panels", {}).items():
            if pid not in info:
                order.append(pid)
                info[pid] = {"id": pid, "old_name": "", "new_name": ""}
            info[pid][f"{v}_name"] = panel.get("name", pid)
    return [info[pid] for pid in order]


# ---------------------------------------------------------------------------
# 单版键表索引与逐键状态机
# ---------------------------------------------------------------------------

class VersionKeymap:
    """某一版键表的只读索引。"""

    def __init__(self, version_doc: dict[str, Any]):
        self.panels: dict[str, dict[str, Any]] = version_doc.get("panels", {})
        self.single: dict[str, dict[str, dict[str, Any]]] = {}
        self.two: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
        for pid, panel in self.panels.items():
            s_map: dict[str, dict[str, Any]] = {}
            t_map: dict[tuple[str, str], dict[str, Any]] = {}
            for b in panel.get("bindings", []):
                ks = b["keys"]
                if len(ks) == 1:
                    s_map[ks[0]] = b
                else:
                    t_map[(ks[0], ks[1])] = b
            self.single[pid] = s_map
            self.two[pid] = t_map

    def panel_name(self, pid: str) -> str:
        panel = self.panels.get(pid)
        return panel.get("name", pid) if panel else pid

    def single_binding(self, panel: str, key: str) -> dict[str, Any] | None:
        return self.single.get(panel, {}).get(key)

    def two_binding(self, panel: str, first: str, second: str) -> dict[str, Any] | None:
        return self.two.get(panel, {}).get((first, second))

    def is_two_prefix(self, panel: str, key: str) -> bool:
        return any(k1 == key for (k1, _k2) in self.two.get(panel, {}))


def _step_dict(**kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "index": 0,
        "key": "",
        "kind": "none",          # execute | wait | none
        "command": None,
        "binding_id": None,
        "matched_keys": None,
        "target_panel": None,
        "target_panel_name": None,
        "panel_before": None,
        "panel_after": None,
        "pending_before": None,
        "pending_after": None,
        "reprocessed": False,
        "note": "",
    }
    base.update(kwargs)
    return base


def _execute_step(km: VersionKeymap, index: int, key: str, binding: dict[str, Any],
                  panel_before: str, pending_before: str | None,
                  reprocessed: bool, note: str) -> dict[str, Any]:
    target = binding.get("target")
    panel_after = target if target else panel_before
    target_name = km.panel_name(target) if target else None
    return _step_dict(
        index=index,
        key=key,
        kind="execute",
        command=binding["command"],
        binding_id=binding.get("id"),
        matched_keys=list(binding["keys"]),
        target_panel=target,
        target_panel_name=target_name,
        panel_before=panel_before,
        panel_after=panel_after,
        pending_before=pending_before,
        pending_after=None,
        reprocessed=reprocessed,
        note=note or f"触发命令「{binding['command']}」"
                     + (f"，执行后切换到面板「{target_name}」" if target else "，留在当前面板"),
    )


def _first_key(km: VersionKeymap, panel: str, key: str, index: int,
               panel_before: str, pending_before: str | None,
               reprocessed: bool = False, note_prefix: str = "") -> tuple[dict[str, Any], str | None]:
    """处理“作为首键”的一次按键，返回 (步骤结果, 新的 pending)。"""
    single = km.single_binding(panel, key)
    if single is not None:
        note = note_prefix
        if not note:
            note = f"首键 {format_keys([key])} 有单键命令，立即执行"
        elif reprocessed:
            note += f"；{key!r} 自身有单键命令，立即执行"
        step = _execute_step(km, index, key, single, panel_before, pending_before,
                             reprocessed, note)
        return step, None

    if km.is_two_prefix(panel, key):
        note = note_prefix or f"首键 {format_keys([key])} 没有单键命令，但它是两键序列的开头，等待续键"
        if reprocessed and not note_prefix:
            note = f"续键重处理：{key!r} 没有单键命令，但它是两键序列的开头，继续等待续键"
        return _step_dict(
            index=index, key=key, kind="wait",
            panel_before=panel_before, panel_after=panel_before,
            pending_before=pending_before, pending_after=key,
            reprocessed=reprocessed, note=note,
        ), key

    note = note_prefix or f"键 {format_keys([key])} 既无单键命令，也不是两键序列开头，无动作"
    if reprocessed and note_prefix:
        note += f"；{key!r} 作为首键仍无绑定，无动作"
    return _step_dict(
        index=index, key=key, kind="none",
        panel_before=panel_before, panel_after=panel_before,
        pending_before=pending_before, pending_after=None,
        reprocessed=reprocessed, note=note,
    ), None


def process_press(km: VersionKeymap, panel: str, pending: str | None, key: str,
                  index: int = 0) -> tuple[dict[str, Any], str | None, str]:
    """处理一次按键。

    返回 ``(step, new_pending, new_panel)``。严格实现题述流程：

    1. 有待续首键时，先查 ``pending + key`` 两键序列；
    2. 匹配则执行该命令；
    3. 不匹配则把本次续键当作首键重新处理（单键优先，否则看是否两键开头）；
    4. 无 pending 时直接按首键规则处理。
    """
    panel_before = panel

    if pending is not None:
        two = km.two_binding(panel, pending, key)
        if two is not None:
            step = _execute_step(
                km, index, key, two, panel_before, pending, False,
                f"续键 {format_keys([key])} 与首键 {format_keys([pending])} 匹配，"
                f"组成序列 {format_keys([pending, key])}，执行命令",
            )
            return step, None, step["panel_after"]

        prefix_note = (f"续键 {format_keys([key])} 与待匹配首键 {format_keys([pending])} "
                       f"不组成两键序列；按规则把 {format_keys([key])} 当作首键重新处理")
        step, new_pending = _first_key(
            km, panel, key, index, panel_before, pending,
            reprocessed=True, note_prefix=prefix_note)
        return step, new_pending, step["panel_after"]

    step, new_pending = _first_key(km, panel, key, index, panel_before, None)
    return step, new_pending, step["panel_after"]


def simulate_version(version_doc: dict[str, Any], start_panel: str,
                     keys: list[str]) -> dict[str, Any]:
    """从指定起始面板出发，逐键模拟一版键表，返回完整轨迹。"""
    km = VersionKeymap(version_doc)
    panel = start_panel
    pending: str | None = None
    steps: list[dict[str, Any]] = []
    for i, key in enumerate(keys):
        step, pending, panel = process_press(km, panel, pending, key, i)
        steps.append(step)
    return {
        "steps": steps,
        "final_panel": panel,
        "final_panel_name": km.panel_name(panel),
        "final_pending": pending,
        "panel_defined": start_panel in km.panels,
    }


# ---------------------------------------------------------------------------
# 双版重放与逐步对比
# ---------------------------------------------------------------------------

def command_signature(step: dict[str, Any], compare_target: bool = False) -> str | None:
    """该步实际触发的“命令身份”。未触发命令（wait/none）为 ``None``。"""
    if step.get("kind") != "execute":
        return None
    sig = (step.get("command") or "").strip()
    if compare_target:
        sig += f"@{step.get('panel_after') or ''}"
    return sig


def replay(document: dict[str, Any], start_panel: str, keys: list[str],
           compare_target: bool = False) -> dict[str, Any]:
    """同时重放两版，并给出每一步的命令对比与首个差异位置。"""
    keys = [str(k) for k in keys]
    old_trace = simulate_version(document["old"], start_panel, keys)
    new_trace = simulate_version(document["new"], start_panel, keys)

    comparison: list[dict[str, Any]] = []
    first_divergence: int | None = None
    for i, (so, sn) in enumerate(zip(old_trace["steps"], new_trace["steps"])):
        co = command_signature(so, compare_target)
        cn = command_signature(sn, compare_target)
        commands_equal = co == cn
        panel_equal = so["panel_after"] == sn["panel_after"]
        if not commands_equal and first_divergence is None:
            first_divergence = i
        comparison.append({
            "index": i,
            "key": keys[i],
            "old_command": co,
            "new_command": cn,
            "commands_equal": commands_equal,
            "panel_equal": panel_equal,
            "divergent": not commands_equal,
            "old_kind": so["kind"],
            "new_kind": sn["kind"],
        })

    return {
        "start_panel": start_panel,
        "start_panel_name": VersionKeymap(document["old"]).panel_name(start_panel)
                           if start_panel in document["old"].get("panels", {})
                           else VersionKeymap(document["new"]).panel_name(start_panel),
        "keys": keys,
        "key_text": format_keys(keys),
        "compare_target": compare_target,
        "old": old_trace,
        "new": new_trace,
        "comparison": comparison,
        "first_divergence": first_divergence,
    }


# ---------------------------------------------------------------------------
# 最短差异按键串搜索（联合状态 BFS）
# ---------------------------------------------------------------------------

def _joint_advance(km_old: VersionKeymap, km_new: VersionKeymap,
                  state: tuple[str, str | None, str, str | None], key: str, index: int):
    """在联合状态上推进一个键，返回 (新状态, old_step, new_step)。"""
    po, qo, pn, qn = state
    so, qo2, po2 = process_press(km_old, po, qo, key, index)
    sn, qn2, pn2 = process_press(km_new, pn, qn, key, index)
    return (po2, qo2, pn2, qn2), so, sn


def find_shortest_divergence(document: dict[str, Any], start_panel: str,
                             alphabet: list[str] | None = None,
                             key_scope: str = "union",
                             compare_target: bool = False) -> dict[str, Any]:
    """BFS 求最短差异按键串。

    联合状态为 ``(旧版当前面板, 旧版待续首键, 新版当前面板, 新版待续首键)``。
    每条边输入一个字母表中的键并同时推进两版；若该步两版触发的命令身份不同
    （含一边执行、另一边 wait/none），即命中。

    BFS 按深度扩展、键按确定顺序遍历，因此首个命中即为最短且字典序最小的串。
    访问过的联合状态只保留首次（最短、字典序最小）到达路径，保证可终止且完备。
    """
    km_old = VersionKeymap(document["old"])
    km_new = VersionKeymap(document["new"])
    if alphabet is None:
        alphabet = collect_alphabet(document, key_scope)
    else:
        alphabet = sorted(set(alphabet), key=lambda k: (len(k), k))

    start_state: tuple[str, str | None, str, str | None] = (start_panel, None,
                                                             start_panel, None)
    # state -> 到达该状态的规范按键路径
    paths: dict[tuple, list[str]] = {start_state: []}
    queue: deque[tuple] = deque([start_state])
    searched_edges = 0
    searched_states = 1

    while queue:
        state = queue.popleft()
        path = paths[state]
        depth = len(path)
        for key in alphabet:
            searched_edges += 1
            next_state, so, sn = _joint_advance(km_old, km_new, state, key, depth)
            co = command_signature(so, compare_target)
            cn = command_signature(sn, compare_target)
            if co != cn:
                answer_keys = path + [key]
                trace = replay(document, start_panel, answer_keys, compare_target)
                div_index = len(answer_keys) - 1
                return {
                    "found": True,
                    "start_panel": start_panel,
                    "alphabet": alphabet,
                    "key_scope": key_scope,
                    "compare_target": compare_target,
                    "keys": answer_keys,
                    "key_text": format_keys(answer_keys),
                    "length": len(answer_keys),
                    "divergence_index": div_index,
                    "divergence_key": key,
                    "old_step": so,
                    "new_step": sn,
                    "trace": trace,
                    "searched_states": searched_states,
                    "searched_edges": searched_edges,
                    "depth": depth + 1,
                }
            if next_state not in paths:
                paths[next_state] = path + [key]
                queue.append(next_state)
                searched_states += 1

    panel_label = ""
    for v in VERSION_IDS:
        if start_panel in document[v].get("panels", {}):
            panel_label = document[v]["panels"][start_panel].get("name", start_panel)
            break
    return {
        "found": False,
        "start_panel": start_panel,
        "start_panel_name": panel_label or start_panel,
        "alphabet": alphabet,
        "key_scope": key_scope,
        "compare_target": compare_target,
        "keys": [],
        "key_text": "",
        "length": 0,
        "message": (f"从「{panel_label or start_panel}」面板出发，"
                    f"在给定键集合（{len(alphabet)} 个键）内枚举所有按键串，"
                    f"两版在每一步触发的命令都一致。"),
        "searched_states": searched_states,
        "searched_edges": searched_edges,
    }


# ---------------------------------------------------------------------------
# 便捷：深拷贝（存储层用）
# ---------------------------------------------------------------------------

def clone_document(document: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(document)
