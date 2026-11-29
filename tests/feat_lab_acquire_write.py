"""失败测甲 — BENCH-A 双会话同时正式占台。

正确性口径（甲路径）：
- 同一化验台第二路占台整笔拒写；
- 占台正式册维持零增，事务回滚；
- 败方只留争用痕，不得写成功占台。
"""
from __future__ import annotations

import os
import threading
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
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "feat_lab_acquire_write.db")
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def login(client, username="assayer", password="assay123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def bench_id(client, headers, code=BENCH_CODE):
    for row in client.get("/api/labs", headers=headers).json():
        if row["code"] == code:
            return row["id"]
    raise AssertionError(f"化验台 {code} 不存在")


def occupation(client, headers, bid):
    r = client.get(f"/api/labs/{bid}/occupation", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_second_session_acquire_rejected_wholesale(client):
    """甲路径：第二路正式占台整笔拒写，正式册零增并回滚。"""
    h1 = login(client, "assayer", "assay123")
    h2 = login(client, "admin", "admin123")
    bid = bench_id(client, h1)

    first = client.post(f"/api/labs/{bid}/acquire", headers=h1, json={"reason": "甲班开台"})
    assert first.status_code == 200, first.text
    before = occupation(client, h1, bid)
    assert len(before["active"]) == 1

    second = client.post(f"/api/labs/{bid}/acquire", headers=h2, json={"reason": "乙班抢台"})
    assert second.status_code == 409, second.text

    after = occupation(client, h1, bid)
    assert len(after["active"]) == 1, "败方不得写占台正式册"
    assert after["active"][0]["holder"] == "assayer"
    assert after["contention_traces"], "败占须留争用痕"
    acquired = [e for e in after["lock_events"] if e["action"] == "acquire"]
    assert len(acquired) == 1, "双会话不得都记成功占台"


def test_concurrent_double_acquire_writes_one_formal(client):
    """双路同时 acquire：仅一方正式占台，另一方 409。"""
    h1 = login(client, "assayer", "assay123")
    h2 = login(client, "admin", "admin123")
    bid = bench_id(client, h1)

    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def contend(name, headers):
        barrier.wait(timeout=10)
        resp = client.post(
            f"/api/labs/{bid}/acquire", headers=headers, json={"reason": f"{name}班占台"}
        )
        results[name] = resp.status_code

    threads = [
        threading.Thread(target=contend, args=("甲", h1)),
        threading.Thread(target=contend, args=("乙", h2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(results.values()) == [200, 409], results
    after = occupation(client, h1, bid)
    assert len(after["active"]) == 1, "同台不得双正式占台"
