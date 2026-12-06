"""Flask 应用工厂与 HTTP API。

运行（本地自测）::

    python -m flask --app app.server run --host 0.0.0.0 --port 8000

容器内由 gunicorn 加载 ``app.server:app``。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request

from .engine import (
    KeymapError,
    all_panel_ids,
    collect_alphabet,
    find_shortest_divergence,
    parse_key_text,
    replay,
    validate_document,
)
from .practice import (
    PracticeError,
    generate_questions,
    grade_answer,
    grade_submission,
    public_questions,
)
from .store import DocumentStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_PATH = PROJECT_ROOT / "data" / "keymaps.json"


def _data_path() -> Path:
    return Path(os.environ.get("KEYMAP_DATA", str(DEFAULT_DATA_PATH)))


def create_app(data_path: str | Path | None = None) -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False  # 中文直接输出 UTF-8
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2MB 足够键表

    store = DocumentStore(data_path or _data_path())
    app.extensions["keymap_store"] = store

    # ------------------------------------------------------------------ pages

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/practice")
    def practice_page():
        return render_template("practice.html")

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "service": "keymap-diff"})

    # ------------------------------------------------------------- document

    @app.get("/api/document")
    def get_document():
        doc = store.load()
        return jsonify({"ok": True, "document": doc,
                        "panels": all_panel_ids(doc),
                        "alphabet": collect_alphabet(doc)})

    @app.put("/api/document")
    def put_document():
        body = request.get_json(silent=True) or {}
        doc = body.get("document", body)
        try:
            saved = store.save(doc)
        except KeymapError as exc:
            return jsonify({"ok": False, "errors": exc.errors}), 400
        return jsonify({"ok": True, "document": saved,
                        "panels": all_panel_ids(saved),
                        "alphabet": collect_alphabet(saved)})

    @app.post("/api/document/reset")
    def reset_document():
        doc = store.reset()
        return jsonify({"ok": True, "document": doc,
                        "panels": all_panel_ids(doc),
                        "alphabet": collect_alphabet(doc)})

    @app.post("/api/validate")
    def validate():
        body = request.get_json(silent=True) or {}
        doc = body.get("document", body)
        errors = validate_document(doc) if isinstance(doc, dict) else ["键表文档必须是对象"]
        return jsonify({"ok": not errors, "errors": errors})

    # -------------------------------------------------------------- analysis

    def _resolve_doc(body: dict[str, Any]) -> dict[str, Any]:
        """分析请求可携带当前编辑器里的文档；否则用已保存文档。"""
        doc = body.get("document")
        if doc is None:
            return store.load()
        if not isinstance(doc, dict):
            raise KeymapError(["document 必须是对象"])
        # 分析前先做完整校验，保证引擎输入满足约束。
        from .engine import normalize_document
        return normalize_document(doc)

    def _resolve_start_panel(body: dict[str, Any], doc: dict[str, Any]) -> str:
        start = body.get("start_panel")
        if not isinstance(start, str) or not start.strip():
            raise KeymapError(["请选择起始面板"])
        return start.strip()

    def _resolve_keys(body: dict[str, Any], doc: dict[str, Any]) -> list[str]:
        keys = body.get("keys")
        if keys is None:
            text = body.get("key_text", "")
            alphabet = collect_alphabet(doc, body.get("key_scope", "union"))
            keys = parse_key_text(text if isinstance(text, str) else "", alphabet)
        if not isinstance(keys, list) or not keys:
            raise KeymapError(["请提供至少一个按键"])
        if len(keys) > 64:
            raise KeymapError(["一次重放最多 64 键"])
        out: list[str] = []
        for k in keys:
            if not isinstance(k, str) or not k.strip():
                raise KeymapError(["按键序列中存在空键"])
            out.append(k.strip())
        return out

    @app.post("/api/replay")
    def api_replay():
        body = request.get_json(silent=True) or {}
        try:
            doc = _resolve_doc(body)
            start = _resolve_start_panel(body, doc)
            keys = _resolve_keys(body, doc)
            compare_target = bool(body.get("compare_target", False))
            result = replay(doc, start, keys, compare_target=compare_target)
        except KeymapError as exc:
            return jsonify({"ok": False, "errors": exc.errors}), 400
        return jsonify({"ok": True, "result": result})

    @app.post("/api/search")
    def api_search():
        body = request.get_json(silent=True) or {}
        try:
            doc = _resolve_doc(body)
            start = _resolve_start_panel(body, doc)
            scope = body.get("key_scope", "union")
            if scope not in ("union", "intersection", "old", "new"):
                scope = "union"
            compare_target = bool(body.get("compare_target", False))
            alphabet = None
            if isinstance(body.get("alphabet"), list) and body["alphabet"]:
                alphabet = [str(k) for k in body["alphabet"]]
            result = find_shortest_divergence(
                doc, start, alphabet=alphabet, key_scope=scope,
                compare_target=compare_target)
        except KeymapError as exc:
            return jsonify({"ok": False, "errors": exc.errors}), 400
        return jsonify({"ok": True, "result": result})

    # -------------------------------------------------------------- practice
    # 练习接口一律使用**已保存**的新版键表（store.load()），不接受内联文档：
    # 练习途中保存键表后，下一次判定与交卷重判都会自动采用最新保存内容。

    @app.post("/api/practice/questions")
    def api_practice_questions():
        body = request.get_json(silent=True) or {}
        start = body.get("start_panel")
        if not isinstance(start, str) or not start.strip():
            return jsonify({"ok": False, "errors": ["请选择起始面板"]}), 400
        count = body.get("count", 5)
        if not isinstance(count, int) or not (1 <= count <= 20):
            return jsonify({"ok": False, "errors": ["题目数量须为 1~20 的整数"]}), 400
        seed = body.get("seed")
        if seed is not None and not isinstance(seed, int):
            return jsonify({"ok": False, "errors": ["seed 必须是整数"]}), 400
        try:
            pack = generate_questions(store.load(), start.strip(), count=count, seed=seed)
        except PracticeError as exc:
            return jsonify({"ok": False, "errors": exc.args[0]}), 400
        return jsonify({"ok": True, "practice": public_questions(pack),
                        "seed": pack["seed"]})

    @app.post("/api/practice/grade")
    def api_practice_grade():
        body = request.get_json(silent=True) or {}
        question = body.get("question")
        if not isinstance(question, dict):
            return jsonify({"ok": False, "errors": ["缺少题目 question"]}), 400
        try:
            result = grade_answer(store.load(), question, body.get("keys"))
        except PracticeError as exc:
            return jsonify({"ok": False, "errors": exc.args[0]}), 400
        return jsonify({"ok": True, "result": result})

    @app.post("/api/practice/submit")
    def api_practice_submit():
        body = request.get_json(silent=True) or {}
        questions = body.get("questions")
        answers = body.get("answers")
        if not isinstance(questions, list) or not isinstance(answers, list):
            return jsonify({"ok": False, "errors": ["questions 与 answers 必须都是数组"]}), 400
        try:
            verdict = grade_submission(store.load(), questions, answers)
        except PracticeError as exc:
            return jsonify({"ok": False, "errors": exc.args[0]}), 400
        return jsonify({"ok": True, "verdict": verdict})

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "errors": ["接口不存在"]}), 404
        if request.path.startswith("/practice"):
            return render_template("practice.html"), 404
        return render_template("index.html"), 404

    @app.errorhandler(413)
    def too_large(_err):
        return jsonify({"ok": False, "errors": ["请求体过大"]}), 413

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False)
