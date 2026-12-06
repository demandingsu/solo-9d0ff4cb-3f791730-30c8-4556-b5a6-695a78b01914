"""练习相关 HTTP API 测试（临时数据文件，不污染仓库 data/）。"""

from __future__ import annotations

import copy

import pytest

from app.server import create_app
from app.seed import seed_normalized


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_path=tmp_path / "keymaps.json")
    app.testing = True
    with app.test_client() as c:
        yield c


def test_practice_page_served(client):
    resp = client.get("/practice")
    assert resp.status_code == 200
    assert "新版快捷键练习" in resp.get_data(as_text=True)
    assert "/static/practice.js" in resp.get_data(as_text=True)


def test_index_links_to_practice(client):
    page = client.get("/").get_data(as_text=True)
    assert "/practice" in page and "新版快捷键练习" in page


def test_generate_questions_uses_saved_new_keymap(client):
    resp = client.post("/api/practice/questions",
                       json={"start_panel": "edit", "count": 5, "seed": 42})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    qs = data["practice"]["questions"]
    assert 1 <= len(qs) <= 5
    # 题面不得泄露正确按法（keys / key_text）或内部标识
    for q in qs:
        assert "keys" not in q
        assert "key_text" not in q
        assert "binding_id" not in q
        assert q["command"] and q["start_panel"]
    assert qs[0]["start_panel"] == "edit"
    assert isinstance(data["seed"], int)


def test_generate_questions_validates_inputs(client):
    r1 = client.post("/api/practice/questions", json={})
    assert r1.status_code == 400 and r1.get_json()["ok"] is False
    r2 = client.post("/api/practice/questions",
                     json={"start_panel": "edit", "count": 0})
    assert r2.status_code == 400
    r3 = client.post("/api/practice/questions",
                     json={"start_panel": "ghost", "count": 3})
    assert r3.status_code == 400


def test_grade_correct_and_wrong(client):
    q = client.post("/api/practice/questions",
                    json={"start_panel": "edit", "count": 1, "seed": 1}).get_json()
    question = q["practice"]["questions"][0]
    # 用一个肯定存在的单键命令「保存译文」(s) 构造正确题面判定
    good = client.post("/api/practice/grade", json={
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["s"],
    })
    assert good.status_code == 200
    g = good.get_json()["result"]
    assert g["correct"] is True and g["answerable"] is True
    assert g["actual"]["command"] == "保存译文"

    bad = client.post("/api/practice/grade", json={
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["x"],
    })
    r = bad.get_json()["result"]
    assert r["correct"] is False
    assert r["actual"]["command"] == "剪切选中译文"


def test_grade_rejects_three_keys(client):
    resp = client.post("/api/practice/grade", json={
        "question": {"start_panel": "edit", "command": "保存译文", "target_panel": None},
        "keys": ["a", "b", "c"],
    })
    assert resp.status_code == 400
    assert any("最多输入 2 键" in e for e in resp.get_json()["errors"])


def test_grade_missing_question_400(client):
    resp = client.post("/api/practice/grade", json={"keys": ["s"]})
    assert resp.status_code == 400


def test_submission_all_correct_completes(client):
    gen = client.post("/api/practice/questions",
                      json={"start_panel": "edit", "count": 4, "seed": 5}).get_json()
    questions = gen["practice"]["questions"]
    # 从已保存文档里取回正确按法（测试侧能力，浏览器拿不到 keys）
    doc = client.get("/api/document").get_json()["document"]
    answers = []
    for q in questions:
        bindings = doc["new"]["panels"][q["start_panel"]]["bindings"]
        match = next(b for b in bindings if b["command"] == q["command"]
                     and (b["target"] or None) == (q["target_panel"] or None))
        answers.append(match["keys"])
    resp = client.post("/api/practice/submit",
                       json={"questions": questions, "answers": answers})
    assert resp.status_code == 200
    v = resp.get_json()["verdict"]
    assert v["completed"] is True
    assert v["passed"] == len(questions)
    assert all(r["status"] == "correct" for r in v["results"])


def test_submission_regraded_against_newly_saved_keymap(client):
    # 先用已保存键表出题
    gen = client.post("/api/practice/questions",
                      json={"start_panel": "edit", "count": 3, "seed": 8}).get_json()
    questions = gen["practice"]["questions"]
    doc = client.get("/api/document").get_json()["document"]
    answers = []
    for q in questions:
        bindings = doc["new"]["panels"][q["start_panel"]]["bindings"]
        match = next(b for b in bindings if b["command"] == q["command"]
                     and (b["target"] or None) == (q["target_panel"] or None))
        answers.append(match["keys"])

    # 练习途中改键并保存：把第 1 题起始面板的目标命令改名
    changed = copy.deepcopy(doc)
    q0 = questions[0]
    for b in changed["new"]["panels"][q0["start_panel"]]["bindings"]:
        if b["command"] == q0["command"]:
            b["command"] = "改名后的命令"
    saved = client.put("/api/document", json={"document": changed})
    assert saved.status_code == 200

    # 交卷重判必须采用新保存版 -> 第 1 题失败
    resp = client.post("/api/practice/submit",
                       json={"questions": questions, "answers": answers})
    v = resp.get_json()["verdict"]
    assert v["completed"] is False
    assert v["first_failure"] == 0
    assert v["results"][0]["status"] == "wrong"


def test_submission_invalid_question_voids_later(client):
    gen = client.post("/api/practice/questions",
                      json={"start_panel": "edit", "count": 4, "seed": 7}).get_json()
    questions = gen["practice"]["questions"]
    doc = client.get("/api/document").get_json()["document"]
    answers = []
    for q in questions:
        bindings = doc["new"]["panels"][q["start_panel"]]["bindings"]
        match = next(b for b in bindings if b["command"] == q["command"]
                     and (b["target"] or None) == (q["target_panel"] or None))
        answers.append(match["keys"])

    # 让第一道题的起始面板在新版上无命令可用
    dead = questions[0]["start_panel"]
    changed = copy.deepcopy(doc)
    changed["new"]["panels"][dead]["bindings"] = []
    client.put("/api/document", json={"document": changed})

    v = client.post("/api/practice/submit",
                    json={"questions": questions, "answers": answers}).get_json()["verdict"]
    assert v["completed"] is False
    assert v["first_failure"] == 0
    assert v["results"][0]["status"] == "invalid"
    assert all(r["voided"] for r in v["results"])


def test_submission_payload_shape_validation(client):
    r1 = client.post("/api/practice/submit", json={"questions": [], "answers": []})
    assert r1.status_code == 400
    r2 = client.post("/api/practice/submit",
                     json={"questions": [{"x": 1}], "answers": [["s"], ["x"]]})
    assert r2.status_code == 400


def test_practice_does_not_accept_inline_document(client):
    # 练习接口没有 document 入参；传了也应被忽略，仍以已保存文档为准
    resp = client.post("/api/practice/questions",
                       json={"start_panel": "edit", "count": 1,
                             "document": {"old": {"panels": {}}, "new": {"panels": {}}}})
    assert resp.status_code == 200
    assert resp.get_json()["practice"]["questions"][0]["start_panel"] == "edit"


def test_seed_reproducible_across_requests(client):
    a = client.post("/api/practice/questions",
                    json={"start_panel": "term", "count": 4, "seed": 2024}).get_json()
    b = client.post("/api/practice/questions",
                    json={"start_panel": "term", "count": 4, "seed": 2024}).get_json()
    sig = [(q["start_panel"], q["command"], q["target_panel"]) for q in a["practice"]["questions"]]
    sig_b = [(q["start_panel"], q["command"], q["target_panel"]) for q in b["practice"]["questions"]]
    assert sig == sig_b
