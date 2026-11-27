"""入队时区截断读轨审计。"""
from __future__ import annotations

from app.services import tzcut as core
from app.services import tzcut_cutover as cutover
from app.services import tzcut_dualwrite as dual


def audit_summary() -> dict:
    return {
        "title": "入队时区截断审计",
        "core": core.dashboard(),
        "cutover": cutover.board(),
        "dualwrite": dual.dual_board(),
        "half": core.half_fix_display(),
    }
