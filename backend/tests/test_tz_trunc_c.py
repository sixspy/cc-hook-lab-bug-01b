"""争用失败测：两路并发写同一事件的时刻列时，不得静默互相覆盖。"""
from __future__ import annotations

import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

_TMP = tempfile.mkdtemp(prefix="tz-trunc-c-")
os.environ["数据目录"] = _TMP
os.environ.setdefault("夹具目录", str(Path(__file__).resolve().parents[2] / "fixtures"))

from app import seed  # noqa: E402
from app.db import 连接  # noqa: E402
from app.services import 入队  # noqa: E402

# 同一绝对时刻的两种工程写法：东八区钟面与 UTC 钟面。
EAST_EIGHT = "2026-05-18T08:00:00+08:00"
UTC_EQUIVALENT = "2026-05-18T00:00:00+00:00"
EXPECTED_UTC = datetime(2026, 5, 18, 0, 0, 0, tzinfo=timezone.utc)
_模块前数据目录: str | None = None


def setup_module() -> None:
    global _模块前数据目录
    _模块前数据目录 = os.environ.get("数据目录")
    os.environ["数据目录"] = _TMP
    seed.初始化库()


def teardown_module() -> None:
    if _模块前数据目录 is None:
        os.environ.pop("数据目录", None)
    else:
        os.environ["数据目录"] = _模块前数据目录


def _parse(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    assert dt.tzinfo is not None
    return dt


def test_并发同事件号只有一路成功且时刻到期一致():
    for round_no in range(5):
        eid = f"EVT-TZ-RACE-{uuid.uuid4().hex[:8]}-{round_no}"
        barrier = threading.Barrier(2)
        successes: list[dict] = []
        errors: list[BaseException] = []

        def worker(raw_time: str) -> None:
            barrier.wait()
            try:
                successes.append(
                    入队.建事件(
                        {
                            "事件号": eid,
                            "事件类型": "race.clock",
                            "端点键": "ep-partner",
                            "业务时": raw_time,
                        }
                    )
                )
            except BaseException as exc:  # 争用测试需要保留真实异常类型
                errors.append(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(worker, EAST_EIGHT),
                pool.submit(worker, UTC_EQUIVALENT),
            ]
            for future in futures:
                future.result(timeout=10)

        assert len(successes) == 1, [type(e).__name__ for e in errors]
        assert len(errors) == 1
        assert isinstance(errors[0], ValueError), (
            "并发重复入队必须转成明确业务冲突，不能漏出 IntegrityError"
        )

        conn = 连接()
        try:
            row = conn.execute(
                "SELECT 入队时, 到期时 FROM 事件 WHERE 事件号=?", (eid,)
            ).fetchone()
        finally:
            conn.close()

        assert row is not None
        assert _parse(row["入队时"]) == EXPECTED_UTC
        assert _parse(row["到期时"]) == EXPECTED_UTC.replace(
            minute=1
        )  # 00:01 UTC；60 秒到期
