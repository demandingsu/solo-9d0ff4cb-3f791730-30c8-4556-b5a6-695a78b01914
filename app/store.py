"""键表文档的 JSON 文件存储（带线程锁与原子写入）。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from .engine import KeymapError, clone_document, normalize_document
from .seed import seed_normalized


class DocumentStore:
    """JSON 文件存储。

    键表文件很小，且 Compose 可能用多个 gunicorn worker；因此每次读取都从磁盘
    加载（``os.replace`` 原子替换保证读者要么看到旧文件要么看到完整新文件），
    不在进程内长期缓存，避免一个 worker 保存后另一个 worker 读到旧文档。
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.RLock()

    def _write_locked(self, doc: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, self.path)

    def _seed_locked(self) -> dict[str, Any]:
        doc = seed_normalized()
        self._write_locked(doc)
        return clone_document(doc)

    def load(self) -> dict[str, Any]:
        """读取当前文档；文件不存在或损坏时回退到示例数据并落盘。"""
        with self._lock:
            if not self.path.exists():
                return self._seed_locked()
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                return normalize_document(raw)
            except (json.JSONDecodeError, OSError, KeymapError):
                # 手工改坏了文件：不阻塞演示，回退示例。
                return self._seed_locked()

    def save(self, document: dict[str, Any]) -> dict[str, Any]:
        """校验、归一化并保存，返回归一化副本；非法抛 KeymapError。"""
        normalized = normalize_document(document)
        with self._lock:
            self._write_locked(normalized)
            return clone_document(normalized)

    def reset(self) -> dict[str, Any]:
        with self._lock:
            return self._seed_locked()
