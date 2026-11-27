"""失败测甲：东八区晨间事件入库后不得被削掉偏移。

队列 API 返回值必须与库内时刻列原值一致；到期列必须按真实绝对时刻计算。

甲册记下：test_tz_trunc_b.py
"""
from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="tz-trunc-a-")
os.environ.setdefault("数据目录", _TMP)
os.environ["数据目录"] = _TMP
os.environ.setdefault("夹具目录", str(Path(__file__).resolve().parents[2] / "fixtures"))

from app import seed  # noqa: E402
from app.db import 连接  # noqa: E402
from app.factory import create_app  # noqa: E402
from app.services import 入队, 时间, 夹具  # noqa: E402

MORNING_WITH_OFFSET = "2026-05-18T08:00:00+08:00"
EXPECTED_UTC = datetime(2026, 5, 18, 0, 0, 0, tzinfo=timezone.utc)
EID = f"EVT-TZ-TRUNC-A-{uuid.uuid4().hex[:10]}"
FIXTURE_BODY = 夹具.读取("时区晨间事件")["事件"][0]
FIXTURE_BODY["事件号"] = EID

_模块前数据目录: str | None = None


def setup_module() -> None:
    global _模块前数据目录
    _模块前数据目录 = os.environ.get("数据目录")
    # pytest 会先收集全部模块；运行本模块时重新指向本文件自己的临时库。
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
    assert dt.tzinfo is not None, f"时刻缺少偏移: {value!r}"
    return dt


def test_时间函数不把东八区削成无明时区短串():
    short = 时间.削成短串(MORNING_WITH_OFFSET)
    # 短串可以精确到分，但必须仍能读出 +08:00，或先换算成 UTC Z。
    assert ("+08:00" in short) or short.endswith("Z") or ("+00:00" in short), short

    due = 时间.重试到期(MORNING_WITH_OFFSET, 60)
    assert _parse(due) == EXPECTED_UTC + timedelta(seconds=60)


def test_入队时刻列保留偏移且到期列同事务算对():
    assert FIXTURE_BODY["业务时"] == MORNING_WITH_OFFSET
    created = 入队.建事件(dict(FIXTURE_BODY))

    assert created["事件号"] == EID
    assert MORNING_WITH_OFFSET in created["入队时"]
    assert _parse(created["入队时"]) == EXPECTED_UTC

    conn = 连接()
    try:
        row = conn.execute(
            "SELECT 入队时, 更新时, 到期时, 时刻版本 FROM 事件 WHERE 事件号=?", (EID,)
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert "+08:00" in row["入队时"]
    assert row["入队时"] == created["入队时"]

    # 到期列是新的独立列；不能再把到期值错塞进更新时后无账可查。
    assert row["到期时"], "到期时列必须与时刻列在同一事务写入"
    assert _parse(row["到期时"]) == EXPECTED_UTC + timedelta(seconds=60)
    assert row["时刻版本"] == 1


def test_队列api钟点与库内原值逐字对照():
    app = create_app()
    client = app.test_client()
    login = client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    assert login.status_code == 200

    resp = client.get("/api/事件")
    assert resp.status_code == 200
    items = resp.get_json()
    item = next(x for x in items if x["事件号"] == EID)

    conn = 连接()
    try:
        raw = conn.execute(
            "SELECT 入队时, 到期时 FROM 事件 WHERE 事件号=?", (EID,)
        ).fetchone()
    finally:
        conn.close()

    assert item["入队时"] == raw["入队时"]
    assert "+08:00" in item["入队时"]
    assert item["到期时"] == raw["到期时"]

    queue_page = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "事件队列.html"
    ).read_text(encoding="utf-8")
    assert "r.入队时" in queue_page
    assert ".slice(0, 16)" not in queue_page
    assert ".slice(0,16)" not in queue_page


def test_五页时刻列均不二次削短():
    backend_static = Path(__file__).resolve().parents[1] / "app" / "static"
    root_static = Path(__file__).resolve().parents[2] / "static"
    pages = {
        "事件队列.html": "r.入队时",
        "投递流水.html": "r.投递时",
        "事件详情.html": "data.入队时",
        "死信匣.html": "r.入匣时",
        "投递互证.html": "r.时刻",
    }
    for base in (backend_static, root_static):
        if not base.is_dir():
            continue
        for name, field in pages.items():
            text = (base / name).read_text(encoding="utf-8")
            assert field in text, f"{base / name} 缺少完整时刻字段 {field}"
            assert ".slice(0, 16)" not in text, f"{name} 仍在削短时刻"
            assert ".slice(0,16)" not in text, f"{name} 仍在削短时刻"
