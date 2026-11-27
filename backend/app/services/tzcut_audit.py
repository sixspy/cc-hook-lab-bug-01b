"""入队时区截断读轨审计。"""
from __future__ import annotations

from app.services import tzcut as core
from app.services import tzcut_cutover as cutover
from app.services import tzcut_dualwrite as dual
from app.services import 时间


def audit_summary() -> dict:
    time_report = 时间.对账全部时刻()
    return {
        "title": "入队时区截断审计",
        "骨签": 时间.骨签,
        "bone_signature": 时间.骨签,
        "core": core.dashboard(),
        "cutover": cutover.board(),
        "dualwrite": dual.read_board(),
        "half": core.half_fix_snapshot(),
        "时刻对账": time_report,
        "time_reconcile_aligned": bool(time_report.get("全部对齐")),
    }
