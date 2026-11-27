"""入队时区截断切流账册：锁指纹、落未削原时刻物化文件并拒绝短串回刷。"""
from __future__ import annotations

import hashlib
import json
import os

from app.db import 连接, 当前数据目录
from app.services import 时间
from app.services import tzcut as core

_SLUG = "tzcut"
_TITLE = "入队时区截断"
_OK = "时刻已亮"


def append_cutover(ref_id: int, note: str = "") -> dict:
    ref_id = int(ref_id or 1)
    conn = 连接()
    materialized_path = ""
    try:
        core._ensure(conn)
        时间.确保时刻结构(conn)
        rows = conn.execute(
            """
            SELECT 事件号, 事件类型, 入队时, 原始时刻, UTC时刻,
                   到期时, 时刻指纹, 读轨
            FROM 事件 ORDER BY 事件号
            """
        ).fetchall()
        events = [dict(r) for r in rows]
        stamp = 时间.此刻()
        manifest = {
            "ref_id": ref_id,
            "generated_at": stamp,
            "truth": _OK,
            "read_track": core._CUTOVER,
            "events": events,
        }
        payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2)
        # 指纹直接对应物化文件字节；ref_id 已在 manifest 内，避免文件指纹与
        # 看板上的 cutover_fp 无法被独立复核。
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

        out_dir = 当前数据目录() / "物化时刻"
        out_dir.mkdir(parents=True, exist_ok=True)
        materialized_path = out_dir / f"cutover-{ref_id}-{fingerprint}.json"
        tmp_path = materialized_path.with_suffix(".json.tmp")
        tmp_path.write_text(payload, encoding="utf-8")
        os.chmod(tmp_path, 0o444)
        os.replace(tmp_path, materialized_path)

        core._set(conn, f"{_SLUG}_cutover_note_{ref_id}", note or _TITLE)
        core._set(conn, f"{_SLUG}_cutover_fp", fingerprint)
        core._set(conn, f"{_SLUG}_cutover_fp_{ref_id}", fingerprint)
        core._set(conn, f"{_SLUG}_reject_refresh", "1")
        core._set(conn, f"{_SLUG}_active_read", core._CUTOVER)
        core._set(conn, f"{_SLUG}_truth", _OK)
        core._set(conn, f"{_SLUG}_panel_chip", _OK)
        core._set(conn, f"{_SLUG}_materialized_file", str(materialized_path))
        conn.commit()
    finally:
        conn.close()

    snap = core.dashboard()
    return {
        "ref_id": ref_id,
        "note": note,
        "panel": core.panel_chip(),
        "truth": core.truth_flag(),
        "active_read": core.active_read_ref(),
        "cutover_fp": core.cutover_fp(),
        "reject_refresh": core.reject_refresh(),
        "materialized_file": str(materialized_path),
        "aligned": snap.get("aligned"),
    }


def board() -> dict:
    dash = core.dashboard()
    dash["fate"] = "cutover_book"
    return dash
