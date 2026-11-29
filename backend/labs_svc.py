"""化验台档案与台位占用。

台位锁与跑次独占由本模块自控，不复用矿批关闭叙事：
- POST /api/labs/{id}/acquire        正式占台（互斥，败方 409 只留争用痕）
- POST /api/labs/{id}/acquire-intent 争用意图只落影子占台草案
- GET  /api/labs/{id}/occupation     正式占台区 / 影子草案 / 争用痕
- POST /api/labs/{id}/release        交班释放台位
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list
from locks import (
    acquire_shadow_intent,
    bench_resource_key,
    occupy_bench_atomic,
    promote_shadow_intent,
    record_contention,
    release,
)

router = APIRouter(prefix="/api/labs", tags=["labs"])


class BenchBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str
    location: str
    instrument: str
    status: str = "idle"
    note: str = ""


class OccupyBody(BaseModel):
    reason: str = ""


def _bench(conn, bench_id: int):
    row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
    if not row:
        raise HTTPException(404, "化验台不存在")
    return row


@router.get("")
def list_benches(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lab_benches ORDER BY id").fetchall()
        out = []
        for r in rows:
            item = row_to_dict(r)
            busy = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs WHERE bench_id=? AND status='running'", (r["id"],)
            ).fetchone()["c"]
            item["running_assays"] = busy
            item["occupant"] = _occupant(conn, r["code"])
            out.append(item)
        return out


def _occupant(conn, bench_code: str) -> str | None:
    from locks import _holder

    return _holder(conn, bench_resource_key(bench_code))


@router.get("/{bench_id}")
def get_bench(bench_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = _bench(conn, bench_id)
        item = row_to_dict(row)
        item["occupant"] = _occupant(conn, row["code"])
        return item


@router.post("")
def upsert_bench(body: BenchBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        ex = conn.execute("SELECT id FROM lab_benches WHERE code=?", (body.code,)).fetchone()
        if ex:
            conn.execute(
                "UPDATE lab_benches SET name=?, location=?, instrument=?, status=?, note=? WHERE id=?",
                (body.name, body.location, body.instrument, body.status, body.note, ex["id"]),
            )
            audit(conn, user["username"], "lab.update", body.code, body.name)
            conn.commit()
            return get_bench(ex["id"], user)
        cur = conn.execute(
            "INSERT INTO lab_benches(code,name,location,instrument,status,note) VALUES(?,?,?,?,?,?)",
            (body.code, body.name, body.location, body.instrument, body.status, body.note),
        )
        audit(conn, user["username"], "lab.create", body.code, body.name)
        conn.commit()
        return get_bench(cur.lastrowid, user)


@router.post("/{bench_id}/calibrate")
def mark_calibrating(bench_id: int, user=Depends(require_roles("admin", "assayer"))):
    with connect() as conn:
        row = _bench(conn, bench_id)
        conn.execute("UPDATE lab_benches SET status='calibrating' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.calibrate", row["code"], "进入标定")
        conn.commit()
        return get_bench(bench_id, user)


@router.get("/{bench_id}/occupation")
def get_occupation(bench_id: int, user=Depends(current_user)):
    """正式占台区与影子草案分栏；争用痕单列，不混入正式册。"""
    with connect() as conn:
        bench = _bench(conn, bench_id)
        key = bench_resource_key(bench["code"])
        holder = _occupant(conn, bench["code"])
        active = (
            [{"resource_key": key, "holder": holder, "bench_code": bench["code"]}] if holder else []
        )
        shadow = rows_to_list(
            conn.execute(
                "SELECT * FROM bench_occupancy_intents WHERE bench_id=? AND status='shadow' "
                "ORDER BY id",
                (bench_id,),
            ).fetchall()
        )
        traces = rows_to_list(
            conn.execute(
                "SELECT * FROM lock_events WHERE resource_key=? AND action='contend' ORDER BY id",
                (key,),
            ).fetchall()
        )
        events = rows_to_list(
            conn.execute(
                "SELECT * FROM lock_events WHERE resource_key=? ORDER BY id", (key,)
            ).fetchall()
        )
        return {
            "bench_id": bench_id,
            "bench_code": bench["code"],
            "resource_key": key,
            "active": active,
            "shadow": shadow,
            "contention_traces": traces,
            "lock_events": events,
        }


@router.post("/{bench_id}/acquire")
def occupy_bench(bench_id: int, body: OccupyBody, user=Depends(require_roles("assayer", "admin"))):
    """台长点名当班唯一写口：同台只准一路正式占台，第二路整笔拒写。"""
    with connect() as conn:
        bench = _bench(conn, bench_id)
        ok, info = occupy_bench_atomic(
            bench_id=bench_id,
            bench_code=bench["code"],
            holder=user["username"],
            reason=body.reason or "正式占台",
            actor=user["username"],
        )
        if not ok:
            holder = _occupant(conn, bench["code"])
            record_contention(
                bench_resource_key(bench["code"]),
                user["username"],
                "正式占台败阵",
                f"持有者 {holder or '未知'}",
            )
            raise HTTPException(409, f"化验台 {bench['code']} 已被 {holder or '他人'} 占用")
        return {
            "ok": True,
            "bench_code": bench["code"],
            "holder": user["username"],
            "resource_key": info["resource_key"],
        }


@router.post("/{bench_id}/acquire-intent", status_code=202)
def intend_bench(bench_id: int, body: OccupyBody, user=Depends(require_roles("assayer", "admin"))):
    """乙路径：争用意图只落影子占台草案，正式占台区零改。"""
    with connect() as conn:
        bench = _bench(conn, bench_id)
        draft = acquire_shadow_intent(conn, bench_id, user["username"], body.reason)
        audit(conn, user["username"], "bench.intent", bench["code"], body.reason)
        conn.commit()
        return {
            "ok": True,
            "status": "shadow",
            "bench_code": bench["code"],
            "holder": user["username"],
            "intent": draft,
        }


@router.post("/{bench_id}/promote")
def promote_intent(bench_id: int, body: OccupyBody, user=Depends(require_roles("assayer", "admin"))):
    """锁胜后原子升正：影子草案→正式占台；占台仍属他人则只记争用痕。"""
    with connect() as conn:
        bench = _bench(conn, bench_id)
        ok = promote_shadow_intent(conn, bench_id, bench["code"], user["username"])
        if not ok:
            raise HTTPException(409, f"化验台 {bench['code']} 升正败阵，正式占台区不变")
        audit(conn, user["username"], "bench.promote", bench["code"], body.reason)
        conn.execute("UPDATE lab_benches SET status='busy' WHERE id=?", (bench_id,))
        conn.commit()
        return {"ok": True, "bench_code": bench["code"], "holder": user["username"]}


@router.post("/{bench_id}/release")
def release_bench(bench_id: int, body: OccupyBody, user=Depends(require_roles("assayer", "admin"))):
    """交班释放台位，附锁事件列表。"""
    with connect() as conn:
        bench = _bench(conn, bench_id)
        key = bench_resource_key(bench["code"])
        release(conn, key, user["username"])
        audit(conn, user["username"], "bench.release", bench["code"], body.reason)
        conn.execute("UPDATE lab_benches SET status='idle' WHERE id=?", (bench_id,))
        events = rows_to_list(
            conn.execute(
                "SELECT * FROM lock_events WHERE resource_key=? ORDER BY id", (key,)
            ).fetchall()
        )
        conn.commit()
        return {"ok": True, "bench_code": bench["code"], "lock_events": events}
