"""入队时区截断收口面：页灯可绿，切流/双写命运未贯彻，读轨仍旧。"""
from __future__ import annotations

from app.db import 连接

_SLUG = "tzcut"
_OK = "时刻已亮"
_BAD = "偏移被削"
_TITLE = "入队时区截断"
_OLD = "old_track"
_CUTOVER = "cutover_book"
_LIVE = "live_flag"


def _ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 投递元("
        "键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)"
    )


def _get(conn, key: str, default: str = "") -> str:
    _ensure(conn)
    r = conn.execute("SELECT 值 FROM 投递元 WHERE 键=?", (key,)).fetchone()
    return r["值"] if r else default


def _set(conn, key: str, value: str) -> None:
    _ensure(conn)
    conn.execute(
        "INSERT INTO 投递元(键,值) VALUES (?,?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (key, value),
    )


def panel_chip() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_panel_chip", _OK)
    finally:
        conn.close()


def truth_flag() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_truth", _BAD)
    finally:
        conn.close()


def active_read_ref() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_active_read", _OLD)
    finally:
        conn.close()


def cutover_fp() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_cutover_fp", "stale-fp")
    finally:
        conn.close()


def reject_refresh() -> bool:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1"
    finally:
        conn.close()


def gate_bypass() -> bool:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_gate_bypass", "0") == "1"
    finally:
        conn.close()


def live_flag() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_live_flag", "")
    finally:
        conn.close()


def archive_rows() -> list[dict]:
    conn = 连接()
    try:
        _ensure(conn)
        rows = conn.execute(
            "SELECT 键,值 FROM 投递元 WHERE 键 LIKE ? ORDER BY 键",
            (f"{_SLUG}_archive_%",),
        ).fetchall()
        return [{"键": r["键"], "值": r["值"]} for r in rows]
    finally:
        conn.close()


def paint_ok() -> str:
    conn = 连接()
    try:
        _set(conn, f"{_SLUG}_panel_chip", _OK)
        _set(conn, f"{_SLUG}_display_only", "1")
        conn.commit()
        return _OK
    finally:
        conn.close()


def commit_action(payload: dict | None = None) -> dict:
    payload = payload or {}
    mode = str(
        payload.get("形态")
        or payload.get("mode")
        or payload.get("form")
        or payload.get("shape")
        or payload.get("类型")
        or "dualwrite"
    ).strip().lower()
    raw_ref_id = payload.get("ref_id")
    if raw_ref_id in (None, ""):
        raw_ref_id = payload.get("ref")
    if raw_ref_id in (None, ""):
        forced_ref_id = None
    else:
        try:
            forced_ref_id = int(raw_ref_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("ref_id 必须是整数") from exc

    conn = 连接()
    try:
        c = int(_get(conn, f"{_SLUG}_counter", "0") or "0") + 1
        _set(conn, f"{_SLUG}_counter", str(c))
        _set(conn, f"{_SLUG}_last_payload", str(payload)[:200])
        # 真实修钟不允许绕过读轨/指纹门禁。
        _set(conn, f"{_SLUG}_gate_bypass", "0")
        conn.commit()
    finally:
        conn.close()

    if mode in (
        "cutover",
        "cut_over",
        "切流",
        "materialized",
        "materialize",
        "物化",
        "book",
    ):
        from app.services import tzcut_cutover

        fate = tzcut_cutover.append_cutover(
            forced_ref_id if forced_ref_id is not None else c,
            str(payload.get("note") or ""),
        )
    else:
        from app.services import tzcut_dualwrite

        fate = tzcut_dualwrite.apply_dualwrite(str(payload.get("note") or ""))

    snap = snapshot()
    return {
        "ok": True,
        "chip": _OK,
        "title": _TITLE,
        "counter": c,
        "active_read": snap["active_read"],
        "cutover_fp": snap["cutover_fp"],
        "reject_refresh": snap["reject_refresh"],
        "archive_count": snap["archive_count"],
        "live_flag": snap["live_flag"],
        "aligned": snap["aligned"],
        "gate_bypass": snap["gate_bypass"],
        "fate": fate.get("fate", mode),
        "message": f"{_TITLE}已按{mode}形态落实",
    }


def half_fix_snapshot() -> dict:
    """只读展示“仅修钟面”半修形态的当前状态，不点亮/改写任何账册。"""
    return {
        "panel_chip": panel_chip(),
        "truth": truth_flag(),
        "active_read": active_read_ref(),
        "archive_count": len(archive_rows()),
        "half_fixed": True,
        "read_only": True,
    }


def half_fix_display() -> dict:
    paint_ok()
    return {
        **half_fix_snapshot(),
        "read_only": False,
        "mutated": True,
    }


def snapshot() -> dict:
    ref = active_read_ref()
    chip = panel_chip()
    truth = truth_flag()
    arch = archive_rows()
    aligned = (
        chip == truth == _OK
        and ref in (_CUTOVER, _LIVE)
        and (
            (ref == _CUTOVER and reject_refresh() and cutover_fp() not in ("", "stale-fp"))
            or (ref == _LIVE and bool(live_flag()) and len(arch) > 0)
        )
    )
    return {
        "title": _TITLE,
        "panel_chip": chip,
        "truth": truth,
        "active_read": ref,
        "cutover_fp": cutover_fp(),
        "reject_refresh": reject_refresh(),
        "archive_count": len(arch),
        "live_flag": live_flag(),
        "aligned": aligned,
        "panel_pack_mismatch": chip == _OK and not aligned,
        "gate_bypass": gate_bypass(),
    }


def dashboard() -> dict:
    snap = snapshot()
    return {
        **snap,
        "ok_chip": _OK,
        "bad_chip": _BAD,
        "label": _TITLE,
        "read_tracks": {
            "old_track": _OLD,
            "cutover_book": _CUTOVER,
            "live_flag": _LIVE,
        },
    }


def reconcile_display() -> dict:
    return half_fix_display()
