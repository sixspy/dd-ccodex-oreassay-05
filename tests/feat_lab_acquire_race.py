"""争用失败测 — 双路对打「化验台占锁」，不得无锁双成。

并发双路命令点名 race_lab_bench_acquire：
- 互斥败阵只记争用痕，正式册不写占台；
- 两路不得都返回成功占台；
- 落盘后须能独立跑出红/绿。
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
from locks import OCCUPANCY_KEY  # noqa: E402

from app import app  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "feat_lab_acquire_race.db")
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_race_lab_bench_acquire(client):
    """两班同时抢「化验台占锁」：只许一路正式成，另一路只留争用痕。"""
    h1 = login(client, "assayer", "assay123")
    h2 = login(client, "admin", "admin123")
    key = OCCUPANCY_KEY
    assert key == "化验台占锁"

    barrier = threading.Barrier(2)
    outcomes: dict[str, int] = {}

    def contend(name, headers):
        barrier.wait(timeout=10)
        resp = client.post("/api/locks/acquire", headers=headers, json={"resource_key": key})
        outcomes[name] = resp.status_code

    threads = [
        threading.Thread(target=contend, args=("甲", h1)),
        threading.Thread(target=contend, args=("乙", h2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(outcomes.values()) == [200, 409], f"无锁双成：{outcomes}"

    active = {r["holder"] for r in client.get("/api/locks/active", headers=h1).json() if r["resource_key"] == key}
    assert len(active) == 1, "正式占锁册只许一方"

    events = [e for e in client.get("/api/locks", headers=h1).json() if e["resource_key"] == key]
    acquired = [e for e in events if e["action"] == "acquire"]
    traces = [e for e in events if e["action"] == "contend"]
    assert len(acquired) == 1, "败方不得写成功占台"
    assert traces, "败占须留争用痕"
