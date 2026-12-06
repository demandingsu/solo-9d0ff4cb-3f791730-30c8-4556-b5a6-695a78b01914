"""示例键表：某译文编辑器（译境 TransEdit）换版前后的键表。

故事背景：编辑器从旧版升级到新版，维护者重排了 ``g`` 前缀的两键序列。
默认起始面板为「译文编辑」。该数据刻意让最短差异串为 ``gg``：

* 第 1 键 ``g``：两版都没有单键命令，但都是两键序列开头 -> 都等待续键；
* 第 2 键 ``g``：旧版 ``gg`` = 跳到首句段（留在编辑面板），
  新版 ``gg`` = 打开术语库面板（切到术语库）-> 同一步触发不同命令。

另外保留了若干可在网页回放中体验的边界序列（见 README 的演示脚本）。
"""

from __future__ import annotations

from .engine import normalize_document


def seed_document() -> dict:
    """返回未经归一化的示例文档（id 等由 normalize 补全）。"""
    return {
        "old": {
            "panels": {
                "edit": {
                    "name": "译文编辑",
                    "bindings": [
                        {"keys": ["s"], "command": "保存译文", "target": None},
                        {"keys": ["c"], "command": "复制选中译文", "target": None},
                        {"keys": ["x"], "command": "剪切选中译文", "target": None},
                        {"keys": ["v"], "command": "粘贴译文", "target": None},
                        {"keys": ["z"], "command": "撤销上一步", "target": None},
                        {"keys": ["Enter"], "command": "确认当前句段", "target": None},
                        {"keys": ["?"], "command": "查看快捷键帮助", "target": "settings"},
                        {"keys": ["g", "g"], "command": "跳到首句段", "target": "edit"},
                        {"keys": ["g", "t"], "command": "打开术语库面板", "target": "term"},
                        {"keys": ["g", "m"], "command": "打开翻译记忆面板", "target": "memory"},
                        {"keys": ["g", "f"], "command": "打开查找替换面板", "target": "find"},
                        {"keys": ["d", "d"], "command": "删除当前句段", "target": "edit"},
                        {"keys": ["q", "q"], "command": "切换专注模式", "target": "edit"},
                    ],
                },
                "term": {
                    "name": "术语库",
                    "bindings": [
                        {"keys": ["a"], "command": "添加术语", "target": None},
                        {"keys": ["e"], "command": "编辑术语条目", "target": None},
                        {"keys": ["c"], "command": "复制术语译文", "target": None},
                        {"keys": ["Enter"], "command": "插入术语到译文", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "跳到术语库顶部", "target": "term"},
                        {"keys": ["d", "d"], "command": "删除选中术语", "target": "term"},
                    ],
                },
                "memory": {
                    "name": "翻译记忆",
                    "bindings": [
                        {"keys": ["s"], "command": "搜索记忆库", "target": None},
                        {"keys": ["u"], "command": "插入最佳匹配译文", "target": None},
                        {"keys": ["Enter"], "command": "插入选中记忆", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "跳到记忆库顶部", "target": "memory"},
                    ],
                },
                "find": {
                    "name": "查找替换",
                    "bindings": [
                        {"keys": ["Enter"], "command": "查找下一处", "target": None},
                        {"keys": ["Shift+Enter"], "command": "查找上一处", "target": None},
                        {"keys": ["r"], "command": "替换当前匹配", "target": None},
                        {"keys": ["a"], "command": "全部替换", "target": None},
                        {"keys": ["Esc"], "command": "关闭查找并返回编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "跳到第一个匹配", "target": "find"},
                    ],
                },
                "settings": {
                    "name": "偏好设置",
                    "bindings": [
                        {"keys": ["s"], "command": "保存设置", "target": None},
                        {"keys": ["t"], "command": "切换明暗主题", "target": None},
                        {"keys": ["l"], "command": "切换界面语言", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "跳到设置顶部", "target": "settings"},
                    ],
                },
            }
        },
        "new": {
            "panels": {
                "edit": {
                    "name": "译文编辑",
                    "bindings": [
                        # 单键命令两版保持一致：保证最短差异来自两键序列
                        {"keys": ["s"], "command": "保存译文", "target": None},
                        {"keys": ["c"], "command": "复制选中译文", "target": None},
                        {"keys": ["x"], "command": "剪切选中译文", "target": None},
                        {"keys": ["v"], "command": "粘贴译文", "target": None},
                        {"keys": ["z"], "command": "撤销上一步", "target": None},
                        {"keys": ["Enter"], "command": "确认当前句段", "target": None},
                        {"keys": ["?"], "command": "查看快捷键帮助", "target": "settings"},
                        # 重排的 g 前缀序列
                        {"keys": ["g", "g"], "command": "打开术语库面板", "target": "term"},
                        {"keys": ["g", "t"], "command": "打开翻译记忆面板", "target": "memory"},
                        {"keys": ["g", "m"], "command": "打开术语库面板", "target": "term"},
                        {"keys": ["g", "f"], "command": "打开查找替换面板", "target": "find"},
                        {"keys": ["g", "h"], "command": "打开快捷键指南", "target": "settings"},
                        {"keys": ["d", "d"], "command": "删除当前句段", "target": "edit"},
                        # 旧版的 q q 在新版被移除：老用户按 q q 会误触空操作
                    ],
                },
                "term": {
                    "name": "术语库",
                    "bindings": [
                        {"keys": ["a"], "command": "添加术语", "target": None},
                        {"keys": ["e"], "command": "编辑术语条目", "target": None},
                        {"keys": ["c"], "command": "复制术语译文", "target": None},
                        {"keys": ["Enter"], "command": "插入术语到译文", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "批量导入术语", "target": "term"},
                        {"keys": ["d", "d"], "command": "删除选中术语", "target": "term"},
                    ],
                },
                "memory": {
                    "name": "翻译记忆",
                    "bindings": [
                        {"keys": ["s"], "command": "搜索记忆库", "target": None},
                        {"keys": ["u"], "command": "插入最佳匹配译文", "target": None},
                        {"keys": ["Enter"], "command": "插入选中记忆", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "清空搜索条件", "target": "memory"},
                    ],
                },
                "find": {
                    "name": "查找替换",
                    "bindings": [
                        {"keys": ["Enter"], "command": "查找下一处", "target": None},
                        {"keys": ["Shift+Enter"], "command": "查找上一处", "target": None},
                        {"keys": ["r"], "command": "替换当前匹配", "target": None},
                        {"keys": ["a"], "command": "全部替换", "target": None},
                        {"keys": ["Esc"], "command": "关闭查找并返回编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "跳到第一个匹配", "target": "find"},
                    ],
                },
                "settings": {
                    "name": "偏好设置",
                    "bindings": [
                        {"keys": ["s"], "command": "保存设置", "target": None},
                        {"keys": ["t"], "command": "切换明暗主题", "target": None},
                        {"keys": ["l"], "command": "切换界面语言", "target": None},
                        {"keys": ["Esc"], "command": "返回译文编辑", "target": "edit"},
                        {"keys": ["g", "g"], "command": "重置全部设置", "target": "settings"},
                    ],
                },
            }
        },
    }


def seed_normalized() -> dict:
    """返回带 id、已校验的示例文档。"""
    return normalize_document(seed_document())
