"""失败测乙：时刻对账不能把截断影子认成原时刻。

同时锁住选定的双写归档形态：旧短串进只读归档，到期读保留偏移的 live 读集。

乙册记下：test_tz_trunc_c.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import uuid
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="tz-trunc-b-")
os.environ["数据目录"] = _TMP
os.environ.setdefault("夹具目录", str(Path(__file__).resolve().parents[2] / "fixtures"))

from app import seed  # noqa: E402
from app.db import 连接  # noqa: E402
from app.factory import create_app  # noqa: E402
from app.services import (  # noqa: E402
    入队,
    时间,
    tzcut,
    tzcut_audit,
    tzcut_cutover,
    tzcut_dualwrite,
)

MORNING = "2026-05-18T08:00:00+08:00"
TRUNCATED_SHADOW = "2026-05-18T08:00"
_RUN = uuid.uuid4().hex[:10]
GOOD_EID = f"EVT-TZ-RECON-GOOD-{_RUN}"
SHADOW_EID = f"EVT-TZ-RECON-SHADOW-{_RUN}"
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


def test_截断影子不是原时刻():
    report = 时间.对账时刻(MORNING, TRUNCATED_SHADOW)

    assert report["偏移保留"] is True
    assert report["影子偏移保留"] is False
    assert report["影子是原时刻"] is False
    assert report["一致"] is False
    assert "偏移" in report["问题"]


def test_库内对账点红截断行且放行保留偏移行():
    入队.建事件(
        {
            "事件号": GOOD_EID,
            "事件类型": "recon.good",
            "端点键": "ep-audit",
            "业务时": MORNING,
        }
    )

    conn = 连接()
    try:
        # 人为保留一条缺陷时代的短串影子。
        conn.execute(
            "INSERT INTO 事件(事件号,事件类型,端点键,载荷摘要,优先级,状态,入队时,更新时) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (SHADOW_EID, "recon.shadow", "ep-audit", "shadow", "普通", "待投",
             TRUNCATED_SHADOW, TRUNCATED_SHADOW),
        )
        conn.commit()
    finally:
        conn.close()

    report = 时间.对账全部时刻()
    rows = {r["事件号"]: r for r in report["明细"]}

    assert GOOD_EID in rows and SHADOW_EID in rows
    assert rows[GOOD_EID]["一致"] is True
    assert rows[GOOD_EID]["偏移保留"] is True
    assert rows[SHADOW_EID]["一致"] is False
    assert rows[SHADOW_EID]["偏移保留"] is False
    assert report["全部对齐"] is False

    conn = 连接()
    try:
        read_row = conn.execute(
            "SELECT * FROM 时区时刻读集 WHERE 事件号=?", (GOOD_EID,)
        ).fetchone()
        event_row = conn.execute(
            "SELECT 短时刻 FROM 事件 WHERE 事件号=?", (GOOD_EID,)
        ).fetchone()
    finally:
        conn.close()

    assert read_row is not None
    assert event_row is not None
    assert read_row["原始时刻"] == MORNING
    assert read_row["偏移秒"] == 8 * 3600
    # 缺陷削法会把 +08:00 晨间事件削成东八区墙钟 08:00；短影必须复刻这个
    # 错误样本，但到期计算绝不读这条无明偏移影子。
    assert read_row["短影时刻"] == "2026-05-18T08:00"
    assert event_row["短时刻"] == "2026-05-18T08:00+08:00"
    assert 时间.从读集算到期(GOOD_EID, 60) == 时间.重试到期(MORNING, 60)
    assert 时间.从读集算到期(GOOD_EID, 120) == 时间.重试到期(MORNING, 120)


def test_双写归档形态真正切换读轨():
    result = tzcut_dualwrite.apply_dualwrite("乙册：短串归档，长轨读到期")

    assert result["active_read"] == "live_flag"
    assert result["live_flag"]
    assert result["archive_count"] >= 1

    conn = 连接()
    try:
        archived = [
            r["旧时刻"]
            for r in conn.execute(
                "SELECT 旧时刻 FROM 时区截断归档 WHERE 事件号=? ORDER BY 编号",
                (SHADOW_EID,),
            ).fetchall()
        ]
        meta = {
            r["键"]: r["值"]
            for r in conn.execute(
                "SELECT 键,值 FROM 投递元 WHERE 键=?",
                (f"tzcut_archive_{SHADOW_EID}",),
            ).fetchall()
        }
    finally:
        conn.close()

    # 缺陷时代已经落库的无明短串必须逐字进只读归档，不能把 UTC 兜底后的
    # 2026-05-18T08:00Z 当成“旧值”归档，否则归档证据被二次修饰。
    assert TRUNCATED_SHADOW in archived
    assert f"tzcut_archive_{SHADOW_EID}" in meta
    assert meta[f"tzcut_archive_{SHADOW_EID}"] == TRUNCATED_SHADOW

    board = tzcut.dashboard()
    assert board["active_read"] == "live_flag"
    assert board["truth"] == tzcut._OK
    assert board["aligned"] is True
    assert board["panel_pack_mismatch"] is False


def test_只读归档触发器拒绝改写和删除():
    conn = 连接()
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(
                "UPDATE 时区截断归档 SET 旧时刻=? WHERE 事件号=? AND 旧时刻=?",
                ("2099-01-01T00:00", SHADOW_EID, TRUNCATED_SHADOW),
            )
        conn.rollback()

        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(
                "DELETE FROM 时区截断归档 WHERE 事件号=? AND 旧时刻=?",
                (SHADOW_EID, TRUNCATED_SHADOW),
            )
        conn.rollback()
    finally:
        conn.close()

    conn = 连接()
    try:
        values = [
            r["旧时刻"]
            for r in conn.execute(
                "SELECT 旧时刻 FROM 时区截断归档 WHERE 事件号=?", (SHADOW_EID,)
            ).fetchall()
        ]
    finally:
        conn.close()
    assert TRUNCATED_SHADOW in values
    assert "2099-01-01T00:00" not in values


def test_审计只读不得把已择定切流形态打回双写():
    cut = tzcut_cutover.append_cutover(777001, "乙册：物化原时刻")
    assert tzcut.active_read_ref() == tzcut._CUTOVER
    materialized = Path(cut["materialized_file"])
    payload = materialized.read_bytes()
    assert hashlib.sha256(payload).hexdigest()[:24] == cut["cutover_fp"]
    manifest = json.loads(payload.decode("utf-8"))
    good = next(e for e in manifest["events"] if e["事件号"] == GOOD_EID)
    assert good["原始时刻"] == MORNING
    assert "+08:00" in good["原始时刻"]

    summary = tzcut_audit.audit_summary()

    assert tzcut.active_read_ref() == tzcut._CUTOVER
    assert summary["core"]["active_read"] == tzcut._CUTOVER
    assert summary["cutover"]["active_read"] == tzcut._CUTOVER
    assert summary["dualwrite"]["active_read"] == tzcut._CUTOVER
    assert summary["dualwrite"]["selected"] is False
    assert summary["dualwrite"]["read_only"] is True
    assert summary["时刻对账"]["全部对齐"] is False


def test_http_get_双写不回退已择定切流轨且坏时刻接口只点红():
    tzcut_cutover.append_cutover(888002, "乙册 HTTP：GET 不得回退切流")
    bad_eid = f"EVT-TZ-BAD-{_RUN}"
    conn = 连接()
    try:
        conn.execute(
            "INSERT INTO 事件(事件号,事件类型,端点键,载荷摘要,优先级,状态,入队时,更新时) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (bad_eid, "recon.bad", "ep-audit", "bad-clock", "普通", "待投",
             "not-a-time", "not-a-due"),
        )
        conn.commit()
    finally:
        conn.close()

    app = create_app()
    client = app.test_client()
    login = client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    assert login.status_code == 200

    # 查看双写面板是 GET 语义，不能把此前选定的 cutover_book 静默打回 live_flag。
    resp = client.get("/api/tzcut/双写")
    assert resp.status_code == 200
    board = resp.get_json()
    assert board["active_read"] == tzcut._CUTOVER
    assert board.get("read_only") is True
    assert tzcut.active_read_ref() == tzcut._CUTOVER

    audit_resp = client.get("/api/tzcut/审计")
    assert audit_resp.status_code == 200
    assert audit_resp.get_json()["core"]["active_read"] == tzcut._CUTOVER

    # 损坏旧时刻是对账红点，不应让对账/审计 HTTP 口抛 500。
    with pytest.raises(ValueError):
        时间.从读集算到期(bad_eid, 60)

    recon_resp = client.get("/api/tzcut/时刻对账")
    assert recon_resp.status_code == 200
    recon = recon_resp.get_json()
    bad_row = next(x for x in recon["明细"] if x["事件号"] == bad_eid)
    assert bad_row["一致"] is False
    assert "无法解析" in bad_row["问题"]

    audit_with_bad = client.get("/api/tzcut/审计")
    assert audit_with_bad.status_code == 200
    assert audit_with_bad.get_json()["时刻对账"]["全部对齐"] is False


def test_切流接口的非法ref_id返回400而不是500():
    app = create_app()
    client = app.test_client()
    login = client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    assert login.status_code == 200

    resp = client.post("/api/tzcut/切流", json={"ref_id": "not-an-int"})
    assert resp.status_code == 400
    assert "ref_id" in resp.get_json()["错误"]

    action = client.post(
        "/api/tzcut/动作",
        json={"形态": "cutover", "ref_id": "not-an-int"},
    )
    assert action.status_code == 400
    assert "ref_id" in action.get_json()["错误"]
