#!/usr/bin/env python3
"""并发两路入队同一事件号，验证时刻列/到期列不会被互相覆盖。

用法：
  python scripts/concurrent_tz_enqueue.py

脚本使用 Flask test_client 打真实 /api/事件/入队 口；两路分别携带同一绝对
时刻的 +08:00 写法和 UTC 写法。期望一路 200，另一路 400 业务冲突，库内
时刻列与到期列仍可解析为同一个绝对瞬间。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("数据目录", tempfile.mkdtemp(prefix="tz-concurrent-"))
os.environ.setdefault("夹具目录", str(BACKEND.parent / "fixtures"))

try:
    import flask  # noqa: F401
except ImportError:
    # 兼容直接 ./scripts/concurrent_tz_enqueue.py：shebang 命中的系统 Python
    # 可能没装后端依赖，而验收虚拟环境固定在 /tmp/tzvenv。
    fallback_python = Path("/tmp/tzvenv/bin/python")
    if fallback_python.is_file() and os.access(fallback_python, os.X_OK):
        os.execv(
            str(fallback_python),
            [str(fallback_python), str(Path(__file__).resolve()), *sys.argv[1:]],
        )
    raise

from app.db import 连接  # noqa: E402
from app.factory import create_app  # noqa: E402

EID = f"EVT-CONCURRENT-TZ-{uuid.uuid4().hex[:10]}"
EAST_EIGHT = "2026-05-18T08:00:00+08:00"
UTC_EQUIVALENT = "2026-05-18T00:00:00+00:00"


def parse(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise AssertionError(f"时刻偏移丢失: {value!r}")
    return dt


def main() -> int:
    app = create_app()
    barrier = threading.Barrier(2)
    outcomes: list[dict] = []
    lock = threading.Lock()

    def worker(raw_time: str) -> None:
        client = app.test_client()
        login = client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
        if login.status_code != 200:
            raise RuntimeError(f"登录失败: {login.status_code}")
        barrier.wait()
        resp = client.post(
            "/api/事件/入队",
            json={
                "事件号": EID,
                "事件类型": "concurrent.tz",
                "端点键": "ep-partner",
                "业务时": raw_time,
            },
        )
        with lock:
            outcomes.append(
                {"raw": raw_time, "status": resp.status_code, "body": resp.get_json()}
            )

    threads = [
        threading.Thread(target=worker, args=(EAST_EIGHT,)),
        threading.Thread(target=worker, args=(UTC_EQUIVALENT,)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    conn = 连接()
    try:
        row = conn.execute(
            "SELECT 入队时, 到期时, 原始时刻 FROM 事件 WHERE 事件号=?", (EID,)
        ).fetchone()
    finally:
        conn.close()

    statuses = sorted(item["status"] for item in outcomes)
    result = {
        "事件号": EID,
        "outcomes": outcomes,
        "db_row": dict(row) if row else None,
        "expected_statuses": [200, 400],
    }

    ok = statuses == [200, 400] and row is not None
    if row is not None:
        enqueue_dt = parse(row["入队时"])
        due_dt = parse(row["到期时"])
        result["enqueue_utc"] = enqueue_dt.astimezone(timezone.utc).isoformat()
        result["due_utc"] = due_dt.astimezone(timezone.utc).isoformat()
        ok = ok and due_dt == enqueue_dt + timedelta(seconds=60)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("CONCURRENT_TZ_OK" if ok else "CONCURRENT_TZ_RED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
