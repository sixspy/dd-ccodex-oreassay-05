"""化验台总览。

台位占用必须显式对账：同一台出现多路正式占台或影子草案与正式占台相撞时，
须报 bench_conflicts / bench_occupancy 冲突，不得当「齐套可用」假绿。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import PRODUCT_META, connect
from locks import _holder, bench_resource_key
from models import CASE_NO, H3_CANDIDATES, MAIN_CHAIN, SKELETON

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _bench_occupancy(conn) -> dict:
    """逐台对账正式占台区、影子草案，并点名冲突键。"""
    benches = conn.execute("SELECT id, code, name FROM lab_benches ORDER BY id").fetchall()
    rows = []
    conflict_keys: list[str] = []
    for b in benches:
        key = bench_resource_key(b["code"])
        holder = _holder(conn, key)
        shadow = conn.execute(
            "SELECT COUNT(*) c FROM bench_occupancy_intents WHERE bench_id=? AND status='shadow'",
            (b["id"],),
        ).fetchone()["c"]
        # 影子草案来自他人且台位已被占 → 争用未决，冲突
        shadow_others = conn.execute(
            "SELECT COUNT(*) c FROM bench_occupancy_intents "
            "WHERE bench_id=? AND status='shadow' AND holder<>?",
            (b["id"], holder or ""),
        ).fetchone()["c"]
        acquired_cnt = conn.execute(
            """
            SELECT COUNT(*) c FROM lock_events le
            WHERE le.resource_key=? AND le.action='acquire'
            AND le.id > COALESCE(
              (SELECT MAX(id) FROM lock_events WHERE resource_key=? AND action='release'), 0
            )
            """,
            (key, key),
        ).fetchone()["c"]
        # 争用未决：台位在持期间有他人败占痕，属互斥痕，须显式报冲突。
        unresolved_contend = conn.execute(
            """
            SELECT COUNT(*) c FROM lock_events
            WHERE resource_key=? AND action='contend'
            AND id > COALESCE(
              (SELECT MAX(id) FROM lock_events WHERE resource_key=? AND action IN ('acquire','release')), 0
            )
            """,
            (key, key),
        ).fetchone()["c"]
        conflicted = (
            acquired_cnt > 1
            or (holder is not None and shadow_others > 0)
            or (holder is not None and unresolved_contend > 0)
        )
        if conflicted:
            conflict_keys.append(key)
        rows.append(
            {
                "bench_id": b["id"],
                "bench_code": b["code"],
                "bench_name": b["name"],
                "resource_key": key,
                "holder": holder,
                "shadow_intents": shadow,
                "contend_traces": unresolved_contend,
                "double_formal": acquired_cnt > 1,
                "conflict": conflicted,
            }
        )
    return {
        "all_clear": not conflict_keys,
        "conflict_keys": conflict_keys,
        "conflicts": sum(1 for r in rows if r["conflict"]),
        "benches": rows,
    }


@router.get("")
def dashboard(user=Depends(current_user)):
    with connect() as conn:
        def c(sql: str, args=()) -> int:
            return conn.execute(sql, args).fetchone()[0]

        lots_by = {
            r["status"]: r["c"]
            for r in conn.execute("SELECT status, COUNT(*) c FROM ore_lots GROUP BY status").fetchall()
        }
        samples_sealed = c("SELECT COUNT(*) FROM sample_seals WHERE status='sealed'")
        samples_draft = c("SELECT COUNT(*) FROM sample_seals WHERE status='draft'")
        official_certs = c(
            "SELECT COUNT(*) FROM grade_certs WHERE cert_kind='official' AND status='active'"
        )
        moisture_locked = c("SELECT COUNT(*) FROM moisture_cuts WHERE status='locked'")
        settle_posted = c("SELECT COUNT(*) FROM settle_tonnes WHERE status='posted'")
        ship_released = c("SELECT COUNT(*) FROM ship_releases WHERE status='released'")
        pending_assay = c("SELECT COUNT(*) FROM assay_runs WHERE status='running'")
        occupancy = _bench_occupancy(conn)
        return {
            "product": PRODUCT_META["name"],
            "domain": PRODUCT_META["domain"],
            "sub": PRODUCT_META["sub"],
            "case_no": CASE_NO,
            "main_chain": MAIN_CHAIN,
            "skeleton": SKELETON,
            "h3_candidates": list(H3_CANDIDATES),
            "mines": c("SELECT COUNT(*) FROM mines"),
            "ore_lots": c("SELECT COUNT(*) FROM ore_lots"),
            "lots_by_status": lots_by,
            "samples_sealed": samples_sealed,
            "samples_draft": samples_draft,
            "official_grade_certs": official_certs,
            "moisture_locked": moisture_locked,
            "settle_posted": settle_posted,
            "ship_released": ship_released,
            "assay_running": pending_assay,
            "open_rejects": c("SELECT COUNT(*) FROM reject_reasays WHERE status='open'"),
            "lab_benches": c("SELECT COUNT(*) FROM lab_benches"),
            "bench_conflicts": occupancy["conflicts"],
            "bench_occupancy": occupancy,
        }
