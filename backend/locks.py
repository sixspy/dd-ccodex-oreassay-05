"""化验台资源争用锁 — lock_events 正式册 + bench_occupancy_intents 影子草案。

互斥口径：
- 「化验台占锁」并发争用只许一路正式成；
- 败阵只落 action='contend' 争用痕，正式占台册零增；
- 影子占台草案与正式占台区分表存放，锁胜后原子升正。
"""
from __future__ import annotations

import os
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list
import db as dbmod

router = APIRouter(prefix="/api/locks", tags=["locks"])

# 并发争用占位键：两班争同一台时先抢这把总锁。
OCCUPANCY_KEY = "化验台占锁"


class LockBody(BaseModel):
    resource_key: str
    reason: str = ""


def bench_resource_key(bench_code: str) -> str:
    return f"bench_occ:{bench_code}"


def _holder(conn, resource_key: str) -> str | None:
    row = conn.execute(
        """
        SELECT holder FROM lock_events
        WHERE resource_key=? AND action='acquire'
        AND id > COALESCE(
          (SELECT MAX(id) FROM lock_events WHERE resource_key=? AND action='release'), 0
        )
        ORDER BY id DESC LIMIT 1
        """,
        (resource_key, resource_key),
    ).fetchone()
    return row["holder"] if row else None


def _write_conn() -> sqlite3.Connection:
    """独立短连接：BEGIN IMMEDIATE 串行化占锁临界区，避免检查-写入窗口。"""
    conn = sqlite3.connect(dbmod.DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _event_code(prefix: str) -> str:
    return f"{prefix}-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"


def occupy_bench_atomic(
    *,
    bench_id: int,
    bench_code: str,
    holder: str,
    reason: str = "",
    actor: str | None = None,
    status_set: str = "busy",
) -> tuple[bool, dict | None]:
    """正式占台整笔事务：占锁事件 + 台位状态 + 审计同处提交，败则整体回滚。

    甲路径口径：第二路整笔拒写；正式占台册维持零增；败方只落 contend 争用痕。
    该痕与正式占台在同一个 BEGIN IMMEDIATE 内写入，判失败即回滚到无痕。
    """
    key = bench_resource_key(bench_code)
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        existing = _holder(db, key)
        if existing and existing != holder:
            db.rollback()
            return False, None
        if existing == holder:
            db.rollback()
            return True, {"holder": holder, "resource_key": key, "idempotent": True}
        now = time.time()
        cur = db.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (_event_code("LK"), key, holder, "acquire", reason, now),
        )
        db.execute("UPDATE lab_benches SET status=? WHERE id=?", (status_set, bench_id))
        db.execute(
            "INSERT INTO audit_logs(code,actor,action,target,detail,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (_event_code("AUD"), actor or holder, "bench.occupy", bench_code, reason, now),
        )
        db.commit()
        return True, {"holder": holder, "resource_key": key, "event_id": cur.lastrowid}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def record_contention(resource_key: str, holder: str, reason: str, detail: str = "") -> None:
    """互斥败阵只记争用痕：独立事务，绝不写成功占台。"""
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (
                _event_code("LKC"),
                resource_key,
                holder,
                "contend",
                f"{reason}|{detail}".strip("|"),
                time.time(),
            ),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def try_acquire(conn, resource_key: str, holder: str, reason: str = "") -> bool:
    """原子占锁。已有他人持有时只记争用痕并返回 False。"""
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        existing = _holder(db, resource_key)
        if existing and existing != holder:
            db.execute(
                "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (
                    _event_code("LKC"),
                    resource_key,
                    holder,
                    "contend",
                    f"{reason}|持有者 {existing}",
                    time.time(),
                ),
            )
            db.commit()
            return False
        if existing == holder:
            db.commit()
            return True
        db.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (_event_code("LK"), resource_key, holder, "acquire", reason, time.time()),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def release(conn, resource_key: str, holder: str | None = None) -> None:
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        cur = _holder(db, resource_key)
        if not cur:
            db.commit()
            return
        if holder and cur != holder:
            db.rollback()
            raise HTTPException(409, "仅持有者方可释放")
        db.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (_event_code("LKR"), resource_key, cur, "release", "", time.time()),
        )
        db.commit()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def acquire_shadow_intent(conn, bench_id: int, holder: str, reason: str = "") -> dict:
    """争用意图只落影子占台草案，正式占台区零改。"""
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT * FROM bench_occupancy_intents "
            "WHERE bench_id=? AND holder=? AND status='shadow' ORDER BY id DESC LIMIT 1",
            (bench_id, holder),
        ).fetchone()
        if existing:
            db.commit()
            return row_to_dict(existing)
        now = time.time()
        cur = db.execute(
            "INSERT INTO bench_occupancy_intents(code,bench_id,holder,status,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (_event_code("BOI"), bench_id, holder, "shadow", reason, now),
        )
        db.commit()
        return row_to_dict(
            db.execute(
                "SELECT * FROM bench_occupancy_intents WHERE id=?", (cur.lastrowid,)
            ).fetchone()
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def promote_shadow_intent(conn, bench_id: int, bench_code: str, holder: str) -> bool:
    """锁胜后原子升正：影子草案→正式占台。占台仍是他人则记争用痕。"""
    key = bench_resource_key(bench_code)
    db = _write_conn()
    try:
        db.execute("BEGIN IMMEDIATE")
        current = _holder(db, key)
        if current and current != holder:
            db.execute(
                "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (_event_code("LKC"), key, holder, "contend", f"升正败阵|持有者 {current}", time.time()),
            )
            db.commit()
            return False
        now = time.time()
        if not current:
            db.execute(
                "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (_event_code("LK"), key, holder, "acquire", "影子升正", now),
            )
        db.execute(
            "UPDATE bench_occupancy_intents SET status='promoted', promoted_at=? "
            "WHERE bench_id=? AND holder=? AND status='shadow'",
            (now, bench_id, holder),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("")
def list_lock_events(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute("SELECT * FROM lock_events ORDER BY id DESC LIMIT 200").fetchall()
        )


@router.get("/active")
def list_active(user=Depends(current_user)):
    with connect() as conn:
        keys = conn.execute("SELECT DISTINCT resource_key FROM lock_events").fetchall()
        out = []
        for k in keys:
            h = _holder(conn, k["resource_key"])
            if h:
                out.append({"resource_key": k["resource_key"], "holder": h})
        return out


@router.post("/acquire")
def acquire_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        ok = try_acquire(conn, body.resource_key, user["username"], body.reason)
        if not ok:
            row = conn.execute(
                "SELECT holder FROM lock_events WHERE resource_key=? AND action='acquire' "
                "ORDER BY id DESC LIMIT 1",
                (body.resource_key,),
            ).fetchone()
            raise HTTPException(409, f"化验台占用中：{row['holder'] if row else '未知'}")
        audit(conn, user["username"], "lock.acquire", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True, "resource_key": body.resource_key}


@router.post("/release")
def release_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        release(conn, body.resource_key, user["username"])
        audit(conn, user["username"], "lock.release", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True}
