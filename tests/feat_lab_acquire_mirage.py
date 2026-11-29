"""失败测乙 — 总览把双占台当成齐套可用假绿。

乙路径（影子占台草案）：
- 争用意图只落影子占台草案，正式占台区零改；
- 待锁胜后原子升正；
- 总览须显式标出占台冲突，不得把双占当「齐全可用」。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod  # noqa: E402

from app import app  # noqa: E402

BENCH_CODE = "BENCH-A"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "feat_lab_acquire_mirage.db")
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def login(client, username="assayer", password="assay123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def bench_id(client, headers):
    for row in client.get("/api/labs", headers=headers).json():
        if row["code"] == BENCH_CODE:
            return row["id"]
    raise AssertionError("BENCH-A 不存在")


def test_shadow_intent_does_not_touch_formal_area(client):
    """争用意图只落影子草案，正式占台区零改。"""
    h1 = login(client, "assayer", "assay123")
    h2 = login(client, "admin", "admin123")
    bid = bench_id(client, h1)

    assert client.post(f"/api/labs/{bid}/acquire", headers=h1, json={}).status_code == 200
    formal_before = client.get(f"/api/labs/{bid}/occupation", headers=h1).json()["active"]

    # 乙班提出争用意图（影子占台草案），不得改正式占台区
    intent = client.post(
        f"/api/labs/{bid}/acquire-intent", headers=h2, json={"reason": "乙班待台"}
    )
    assert intent.status_code == 202, intent.text
    assert intent.json()["status"] == "shadow"

    after = client.get(f"/api/labs/{bid}/occupation", headers=h1).json()
    assert after["active"] == formal_before, "正式占台区零改"
    shadows = [s for s in after["shadow"] if s["holder"] == "admin"]
    assert len(shadows) == 1, "争用意图须落到影子草案"


def test_dashboard_flags_double_occupation_not_green(client):
    """总览不得把双占台标成齐套可用假绿。"""
    h1 = login(client, "assayer", "assay123")
    h2 = login(client, "admin", "admin123")
    bid = bench_id(client, h1)

    client.post(f"/api/labs/{bid}/acquire", headers=h1, json={"reason": "甲班开台"})
    client.post(f"/api/labs/{bid}/acquire", headers=h2, json={"reason": "乙班抢台"})

    d = client.get("/api/dashboard", headers=h1).json()
    assert d["bench_conflicts"] >= 1, "总览须显式报占台冲突"
    assert d["bench_occupancy"]["all_clear"] is False
    assert d["bench_occupancy"]["conflict_keys"], "冲突键须点名"
