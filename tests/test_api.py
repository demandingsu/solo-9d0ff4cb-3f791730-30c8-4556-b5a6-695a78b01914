"""Flask HTTP API 测试（使用临时数据文件，不污染仓库 data/）。"""

from __future__ import annotations

import json

import pytest

from app.server import create_app
from app.seed import seed_document


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_path=tmp_path / "keymaps.json")
    app.testing = True
    with app.test_client() as c:
        yield c


def test_index_page_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "键表" in resp.get_data(as_text=True)


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


def test_document_seeded_on_first_read(client):
    resp = client.get("/api/document")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert "old" in data["document"] and "new" in data["document"]
    assert any(p["id"] == "edit" for p in data["panels"])
    assert "g" in data["alphabet"]


def test_search_seed_gg(client):
    resp = client.post("/api/search", json={"start_panel": "edit"})
    assert resp.status_code == 200
    res = resp.get_json()["result"]
    assert res["found"] is True
    assert res["keys"] == ["g", "g"]
    assert res["trace"]["old"]["steps"][1]["command"] == "跳到首句段"
    assert res["trace"]["new"]["steps"][1]["command"] == "打开术语库面板"


def test_search_with_inline_document_and_length_one(client):
    doc = seed_document()
    # 直接构造一个最小差异文档随请求提交（不依赖已保存内容）
    custom = {
        "old": {"panels": {"p": {"name": "面板P", "bindings": [
            {"keys": ["a"], "command": "旧命令"}]}}},
        "new": {"panels": {"p": {"name": "面板P", "bindings": [
            {"keys": ["a"], "command": "新命令"}]}}},
    }
    resp = client.post("/api/search", json={"start_panel": "p", "document": custom})
    assert resp.status_code == 200
    res = resp.get_json()["result"]
    assert res["found"] is True and res["keys"] == ["a"]


def test_search_not_found_message(client):
    same = {"old": seed_document()["old"], "new": seed_document()["old"]}
    resp = client.post("/api/search", json={"start_panel": "edit", "document": same})
    res = resp.get_json()["result"]
    assert res["found"] is False
    assert "一致" in res["message"]


def test_search_missing_start_panel_400(client):
    resp = client.post("/api/search", json={})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False


def test_search_invalid_document_400(client):
    bad = {"old": {"panels": {"p": {"name": "P", "bindings": [
        {"keys": ["a", "b", "c"], "command": "太长序列"}]}}},
        "new": {"panels": {}}}
    resp = client.post("/api/search", json={"start_panel": "p", "document": bad})
    assert resp.status_code == 400
    assert any("最多 2 键" in e for e in resp.get_json()["errors"])


def test_replay_endpoint_accepts_key_text_compact(client):
    resp = client.post("/api/replay", json={"start_panel": "edit", "key_text": "gg"})
    assert resp.status_code == 200
    r = resp.get_json()["result"]
    assert r["keys"] == ["g", "g"]
    assert r["first_divergence"] == 1
    assert len(r["old"]["steps"]) == 2
    assert len(r["new"]["steps"]) == 2


def test_replay_endpoint_accepts_key_array(client):
    resp = client.post("/api/replay", json={"start_panel": "edit", "keys": ["g", "x"]})
    assert resp.status_code == 200
    r = resp.get_json()["result"]
    assert r["old"]["steps"][1]["reprocessed"] is True


def test_put_document_validates_and_persists(client):
    custom = {
        "old": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["g", "g"], "command": "GG", "target": None}]}}},
        "new": {"panels": {"p": {"name": "P", "bindings": [
            {"keys": ["g", "g"], "command": "GG2", "target": None}]}}},
    }
    resp = client.put("/api/document", json={"document": custom})
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    got = client.get("/api/document").get_json()["document"]
    assert got["old"]["panels"]["p"]["bindings"][0]["command"] == "GG"

    # 保存后搜索使用持久化文档
    s = client.post("/api/search", json={"start_panel": "p"}).get_json()["result"]
    assert s["keys"] == ["g", "g"]


def test_put_document_duplicate_sequence_400(client):
    bad = {"old": {"panels": {"p": {"name": "P", "bindings": [
        {"keys": ["a"], "command": "A"},
        {"keys": ["a"], "command": "A2"}]}}},
        "new": {"panels": {}}}
    resp = client.put("/api/document", json={"document": bad})
    assert resp.status_code == 400
    assert any("已绑定" in e for e in resp.get_json()["errors"])


def test_validate_endpoint(client):
    good = {"old": {"panels": {"p": {"name": "P", "bindings": [
        {"keys": ["a"], "command": "A"}]}}}, "new": {"panels": {}}}
    r1 = client.post("/api/validate", json={"document": good})
    assert r1.get_json()["ok"] is True

    bad = {"old": {"panels": {"p": {"name": "P", "bindings": [
        {"keys": [], "command": "A"}]}}}, "new": {"panels": {}}}
    r2 = client.post("/api/validate", json={"document": bad})
    assert r2.get_json()["ok"] is False


def test_reset_restores_seed(client):
    custom = {"old": {"panels": {"p": {"name": "P", "bindings": []}}},
              "new": {"panels": {"p": {"name": "P", "bindings": []}}}}
    client.put("/api/document", json={"document": custom})
    r = client.post("/api/document/reset")
    assert r.status_code == 200
    doc = r.get_json()["document"]
    assert "edit" in doc["old"]["panels"]


def test_api_404_json(client):
    resp = client.get("/api/nope")
    assert resp.status_code == 404
    assert resp.get_json()["ok"] is False
