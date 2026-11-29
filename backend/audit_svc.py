"""审计日志只读 + 台位占锁对账。

台位锁与跑次须联查：/api/audit/bench-reconcile 把影子占台草案、正式占台与
争用痕并到一处，供班长交班核对。邻线矿批关闭叙事不入本卷。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, rows_to_list
from locks import _holder, bench_resource_key

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/bench-reconcile")
def bench_reconcile(user=Depends(current_user)):
    """台位锁与跑次联查：正式占台、影子草案、争用痕三栏对账。"""
    with connect() as conn:
        benches = conn.execute("SELECT id, code, name FROM lab_benches ORDER BY id").fetchall()
        out = []
        for b in benches:
            key = bench_resource_key(b["code"])
            holder = _holder(conn, key)
            shadow = rows_to_list(
                conn.execute(
                    "SELECT * FROM bench_occupancy_intents WHERE bench_id=? ORDER BY id",
                    (b["id"],),
                ).fetchall()
            )
            traces = rows_to_list(
                conn.execute(
                    "SELECT * FROM lock_events WHERE resource_key=? AND action='contend' ORDER BY id",
                    (key,),
                ).fetchall()
            )
            running = rows_to_list(
                conn.execute(
                    "SELECT code, status, operator FROM assay_runs WHERE bench_id=? "
                    "AND status='running' ORDER BY id",
                    (b["id"],),
                ).fetchall()
            )
            out.append(
                {
                    "bench_id": b["id"],
                    "bench_code": b["code"],
                    "bench_name": b["name"],
                    "resource_key": key,
                    "formal_holder": holder,
                    "shadow_intents": [s for s in shadow if s["status"] == "shadow"],
                    "promoted_intents": [s for s in shadow if s["status"] == "promoted"],
                    "contention_traces": traces,
                    "running_assays": running,
                    "consistent": (holder is not None) == (len(running) > 0) or not running,
                }
            )
        return out
