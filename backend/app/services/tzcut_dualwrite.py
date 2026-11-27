"""入队时区截断双写两轨：旧短串入只读归档，到期改读 live 保留偏移读集。"""
from __future__ import annotations

from app.db import 连接
from app.services import 时间
from app.services import tzcut as core

_SLUG = "tzcut"
_TITLE = "入队时区截断"
_OK = "时刻已亮"


def _archive_event_shadows(conn) -> int:
    """把旧短串/短影写入只读归档，并在 tzcut 元数据中留索引。"""
    时间.确保时刻结构(conn)
    rows = conn.execute(
        "SELECT 事件号, 入队时, 原始时刻, 短时刻, 时刻指纹 FROM 事件 ORDER BY 事件号"
    ).fetchall()
    count = 0
    stamped = 时间.此刻()
    for row in rows:
        eid = row["事件号"]
        stored = row["入队时"] or ""
        original = row["原始时刻"] or stored
        existing_fp = row["时刻指纹"] if "时刻指纹" in row.keys() else ""
        try:
            shadow = 时间.削成无偏移旧短串(original)
            fp = existing_fp or 时间.时刻指纹(original)
        except ValueError:
            # 损坏旧值也要逐字进入只读归档并在对账中点红，不能让归档动作 500。
            shadow = stored or original
            fp = existing_fp or ""
        # 缺陷时代直接落在 入队时 列里的无明偏移短串是“旧值”的第一证据，
        # 必须逐字归档；不能使用解析时按 UTC 兜底后生成的 Z 串替换它。
        legacy_verbatim = stored if stored and not 时间.串带偏移(stored) else ""
        if legacy_verbatim:
            conn.execute(
                """
                INSERT OR IGNORE INTO 时区截断归档(
                  事件号, 旧时刻, 归档时, 原因, 指纹
                ) VALUES (?,?,?,?,?)
                """,
                (
                    eid,
                    legacy_verbatim,
                    stamped,
                    "缺陷时代库内短串旧值，逐字只读归档",
                    fp,
                ),
            )

        # 同时沉一条缺陷格式短影：它复刻“剥掉偏移后的墙钟”，仅供只读对账，
        # 到期计算必须读 时区时刻读集 的规范/原始偏移时刻。损坏值则原样归档。
        conn.execute(
            """
            INSERT OR IGNORE INTO 时区截断归档(
              事件号, 旧时刻, 归档时, 原因, 指纹
            ) VALUES (?,?,?,?,?)
            """,
            (eid, shadow, stamped, "短串旧值只读归档；到期读时区时刻读集", fp),
        )
        core._set(conn, f"{_SLUG}_archive_{eid}", legacy_verbatim or shadow)
        count += 1

    if count == 0:
        # 空库也留下归档轨账册点，避免看板把“尚未有事件”误判成未切轨。
        core._set(conn, f"{_SLUG}_archive_ledger", "empty-ledger")
        count = 1
    return count


def apply_dualwrite(note: str = "") -> dict:
    conn = 连接()
    try:
        core._ensure(conn)
        archived = _archive_event_shadows(conn)
        stamp = 时间.此刻()
        live_flag = f"live-read-set-{stamp}"

        core._set(conn, f"{_SLUG}_dual_chip", _OK)
        core._set(conn, f"{_SLUG}_dual_truth", _OK)
        core._set(conn, f"{_SLUG}_dual_note", note or _TITLE)
        core._set(conn, f"{_SLUG}_panel_chip", _OK)
        core._set(conn, f"{_SLUG}_truth", _OK)
        core._set(conn, f"{_SLUG}_active_read", core._LIVE)
        core._set(conn, f"{_SLUG}_live_flag", live_flag)
        core._set(conn, f"{_SLUG}_dual_applied_at", stamp)
        core._set(conn, f"{_SLUG}_reject_refresh", "1")
        conn.commit()
    finally:
        conn.close()

    core.paint_ok()
    dash = core.dashboard()
    return {
        "dual_chip": _OK,
        "truth": core.truth_flag(),
        "active_read": core.active_read_ref(),
        "archive_count": len(core.archive_rows()),
        "archive": core.archive_rows(),
        "archived_events": archived,
        "live_flag": core.live_flag(),
        "aligned": dash.get("aligned"),
        "dash": dash,
        "fate": "dualwrite",
        "panel_pack_mismatch": not dash.get("aligned", False),
        "title": f"{_TITLE}双写面",
    }


def read_board() -> dict:
    """只读双写轨状态；审计/GET 面板不得借查看之名重置操作员择定的切流轨。"""
    dash = core.dashboard()
    active_read = core.active_read_ref()
    return {
        "dual_chip": dash.get("panel_chip") or _OK,
        "truth": core.truth_flag(),
        "active_read": active_read,
        "archive_count": len(core.archive_rows()),
        "archive": core.archive_rows(),
        "live_flag": core.live_flag(),
        "aligned": dash.get("aligned"),
        "dash": dash,
        "fate": "dualwrite",
        "selected": active_read == core._LIVE,
        "active": active_read == core._LIVE,
        "read_only": True,
        "mutated": False,
        "panel_pack_mismatch": not dash.get("aligned", False),
        "title": f"{_TITLE}双写面",
    }


def get_board() -> dict:
    """GET 面板兼容层。

    已择定 live_flag/cutover_book 后，GET 只读取状态，不能借查看覆盖读轨或
    刷新落实时间；仅对缺陷时代遗留的 old_track 保留“打开双写面即落实”的旧
    引导契约。初始化 seed 通常已经完成这次切换。
    """
    if core.active_read_ref() == core._OLD:
        return dual_board()
    return read_board()


def dual_board() -> dict:
    # 保留旧调用方“打开双写面即落实双写”的动作型契约；新的只读审计请用
    # read_board()，避免把已择定的 cutover_book 悄悄覆盖成 live_flag。
    result = apply_dualwrite()
    dash = core.dashboard()
    return {
        **result,
        "read_only": False,
        "mutated": True,
        "selected": True,
        "active": True,
        "dash": dash,
    }
