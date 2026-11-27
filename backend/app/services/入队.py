from __future__ import annotations

import sqlite3
import uuid

from app.db import 连接
from app.services import 校验
from app.services import 时间
from app.services.时间 import 此刻


def 建事件(body: dict) -> dict:
    类型 = 校验.非空("事件类型", body.get("事件类型"))
    端点键 = 校验.非空("端点键", body.get("端点键"))
    摘要 = str(body.get("载荷摘要") or "")
    优先级 = str(body.get("优先级") or "普通")
    事件号 = str(body.get("事件号") or f"EVT-{uuid.uuid4().hex[:10]}")

    原输入 = body.get("业务时") or body.get("入队时") or 此刻()
    原文本 = str(原输入).strip()
    try:
        # 先验证它是合法且可计算绝对瞬间的 ISO 时刻；入库仍保留调用方原值。
        时间.解析时刻(原文本)
        规范长时刻 = 时间.规范时刻(原文本)
        到期 = 时间.重试到期(规范长时刻)
    except ValueError as exc:
        raise ValueError("业务时/入队时必须是合法 ISO 时刻") from exc
    长时刻 = 原文本

    conn = 连接()
    try:
        # 允许验收脚本直接调用服务而未先 create_app/seed；迁移本身幂等。
        时间.确保时刻结构(conn)
        # 同事件号并发入队时，写锁把“查重→插入→写时刻轨”串行化，
        # 杜绝两路各自写入不同削法后互相覆盖。
        conn.execute("BEGIN IMMEDIATE")

        ep = conn.execute("SELECT * FROM 投递端点 WHERE 端点键=?", (端点键,)).fetchone()
        if not ep:
            raise ValueError("端点不存在")
        if int(ep["启用"]) != 1:
            raise ValueError("端点已停用，拒绝入队")
        if conn.execute("SELECT 1 FROM 事件 WHERE 事件号=?", (事件号,)).fetchone():
            raise ValueError("事件号已存在")

        try:
            conn.execute(
                "INSERT INTO 事件("
                "事件号,事件类型,端点键,载荷摘要,优先级,状态,"
                "入队时,更新时,原始时刻,短时刻,UTC时刻,到期时,到期,读轨,时刻版本"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                (
                    事件号, 类型, 端点键, 摘要, 优先级, "待投",
                    长时刻, 到期,  # 保留旧契约：更新时位置曾承载到期值
                    str(原输入).strip(),
                    时间.削成短串(长时刻),
                    时间.UTC时刻串(长时刻),
                    到期, 到期, "live_flag",
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: 事件.事件号" not in str(exc):
                raise
            raise ValueError("事件号已存在") from exc

        # 时刻列、到期列和保留偏移读集在同一事务内落盘。
        时间.写入事件时刻轨(conn, 事件号, 长时刻)

        conn.execute(
            "INSERT INTO 操作留痕(时刻,操作,事件号,详情) VALUES (?,?,?,?)",
            (长时刻, "入队", 事件号, 类型),
        )
        conn.commit()

        row = conn.execute("SELECT * FROM 事件 WHERE 事件号=?", (事件号,)).fetchone()
        data = dict(row)
        data["到期"] = data.get("到期时") or 到期
        data["业务时"] = data.get("原始时刻") or str(原输入)
        return data
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
