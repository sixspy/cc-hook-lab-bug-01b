"""时刻解析、偏移保轨与到期计算。

骨签：偏移被削掉导致重试误点。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from app.db import 连接

_UTC = timezone.utc
_OFFSET_TAIL_RE = re.compile(r"(?:[Zz]|[+-]\d{2}:?\d{2})$")

骨签 = "偏移被削掉导致重试误点"

时刻扩展建表 = """
CREATE TABLE IF NOT EXISTS 时区时刻读集 (
  事件号 TEXT PRIMARY KEY,
  原始时刻 TEXT NOT NULL,
  规范时刻 TEXT NOT NULL,
  UTC时刻 TEXT NOT NULL,
  短影时刻 TEXT NOT NULL,
  到期时 TEXT NOT NULL,
  偏移秒 INTEGER NOT NULL,
  指纹 TEXT NOT NULL,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 时区截断归档 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  事件号 TEXT NOT NULL,
  旧时刻 TEXT NOT NULL,
  归档时 TEXT NOT NULL,
  原因 TEXT NOT NULL DEFAULT '',
  指纹 TEXT NOT NULL DEFAULT '',
  UNIQUE(事件号, 旧时刻)
);
CREATE TRIGGER IF NOT EXISTS 时区截断归档拒改
BEFORE UPDATE ON 时区截断归档
BEGIN
  SELECT RAISE(FAIL, '时区截断归档为只读归档，不得改写');
END;
CREATE TRIGGER IF NOT EXISTS 时区截断归档拒删
BEFORE DELETE ON 时区截断归档
BEGIN
  SELECT RAISE(FAIL, '时区截断归档为只读归档，不得删除');
END;
"""

_事件扩展列 = {
    "原始时刻": "TEXT NOT NULL DEFAULT ''",
    "短时刻": "TEXT NOT NULL DEFAULT ''",
    "UTC时刻": "TEXT NOT NULL DEFAULT ''",
    "到期时": "TEXT NOT NULL DEFAULT ''",
    "到期": "TEXT NOT NULL DEFAULT ''",
    "时刻指纹": "TEXT NOT NULL DEFAULT ''",
    "读轨": "TEXT NOT NULL DEFAULT 'old_track'",
    "时刻版本": "INTEGER NOT NULL DEFAULT 1",
}


def 此刻() -> str:
    return 格式时刻(datetime.now(_UTC))


def 解析时刻(value, *, 空则此刻: bool = False) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value if value is not None else "").strip()
        if not text:
            if 空则此刻:
                return datetime.now(_UTC)
            raise ValueError("时刻为空")
        if text[-1] in "Zz":
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                raise ValueError(f"无法解析的时刻: {value!r}")
    if dt.tzinfo is None:
        # 缺陷时代的短串按 UTC 兜底；对账会明确标出它偏移不保真。
        dt = dt.replace(tzinfo=_UTC)
    return dt


def 串带偏移(value) -> bool:
    if isinstance(value, datetime):
        return value.tzinfo is not None and value.utcoffset() is not None
    text = str(value if value is not None else "").strip()
    if not text:
        return False
    if text.endswith(("Z", "z")):
        return True
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.tzinfo is not None and dt.utcoffset() is not None
    except ValueError:
        return bool(_OFFSET_TAIL_RE.search(text))


def 格式时刻(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_UTC)
    if dt.utcoffset() == timedelta(0):
        return dt.astimezone(_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt.isoformat(timespec="seconds")


def 规范时刻(value) -> str:
    return 格式时刻(解析时刻(value))


def UTC时刻串(value) -> str:
    return 格式时刻(解析时刻(value).astimezone(_UTC))


def 偏移秒(value) -> int:
    dt = 解析时刻(value)
    off = dt.utcoffset() or timedelta(0)
    return int(off.total_seconds())


def 削成短串(raw: str) -> str:
    """精确到分但不削掉偏移。

    东八区晨间事件仍返回 ``...T08:00+08:00``；UTC 值以 Z 结尾。需要绝对
    换算的调用方可以继续使用 :func:`UTC时刻串`。
    """
    text = str(raw if raw is not None else "").strip()
    if not text:
        return ""
    dt = 解析时刻(text)
    text = dt.isoformat(timespec="minutes")
    return text.replace("+00:00", "Z")


def 削成无偏移旧短串(raw: str) -> str:
    """复现缺陷时代的截断影子，仅供只读归档/对账使用。"""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return ""
    dt = 解析时刻(text)
    return dt.strftime("%Y-%m-%dT%H:%M")


def 重试到期(短串: str, 秒: int = 60) -> str:
    秒数 = int(秒)
    dt = 解析时刻(短串, 空则此刻=True) + timedelta(seconds=秒数)
    return 格式时刻(dt)


def 时刻指纹(原时刻: str, 到期时: str | None = None, 秒: int = 60) -> str:
    canonical = 规范时刻(原时刻)
    due = 到期时 or 重试到期(canonical, 秒)
    raw = f"{canonical}|{due}|{秒}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def 确保时刻结构(conn) -> None:
    """幂等迁移：补时刻/到期列、保留偏移读集和只读归档。"""
    from app import seed

    conn.executescript(seed.建表)
    conn.executescript(时刻扩展建表)

    existing = {r["name"] for r in conn.execute("PRAGMA table_info(事件)").fetchall()}
    for name, ddl in _事件扩展列.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE 事件 ADD COLUMN {name} {ddl}")

    rows = conn.execute(
        """
        SELECT 事件.事件号, 事件.入队时, 事件.更新时, 事件.原始时刻, 事件.到期时
        FROM 事件
        LEFT JOIN 时区时刻读集 ON 事件.事件号 = 时区时刻读集.事件号
        WHERE COALESCE(事件.原始时刻, '') = ''
           OR COALESCE(事件.到期时, '') = ''
           OR COALESCE(事件.UTC时刻, '') = ''
           OR COALESCE(事件.时刻指纹, '') = ''
           OR 时区时刻读集.事件号 IS NULL
        """
    ).fetchall()
    for row in rows:
        eid = row["事件号"]
        stored = row["入队时"] or ""
        original = row["原始时刻"] or stored
        has_offset = 串带偏移(stored)
        try:
            canonical = 规范时刻(original)
            utc_text = UTC时刻串(original)
            due = row["到期时"] or 重试到期(original, 60)
            due = 规范时刻(due)
            short = 削成短串(original)
            shadow = 削成无偏移旧短串(original)
            fp = 时刻指纹(canonical, due)
            track = "live_flag" if has_offset else "old_track"
            offset = 偏移秒(original)
        except ValueError:
            continue

        conn.execute(
            "UPDATE 事件 SET 原始时刻=?, 短时刻=?, UTC时刻=?, 到期时=?, 到期=?, "
            "时刻指纹=?, 读轨=? WHERE 事件号=?",
            (original, short, utc_text, due, due, fp, track, eid),
        )
        _写入读集_conn(
            conn,
            事件号=eid,
            原始时刻=original,
            规范时刻=canonical,
            UTC时刻=utc_text,
            短影时刻=shadow,
            到期时=due,
            偏移秒=offset,
            指纹=fp,
            更新时=此刻(),
        )
    conn.commit()


def _写入读集_conn(conn, **kw) -> None:
    conn.execute(
        """
        INSERT INTO 时区时刻读集(
          事件号, 原始时刻, 规范时刻, UTC时刻, 短影时刻, 到期时,
          偏移秒, 指纹, 更新时
        ) VALUES (
          :事件号, :原始时刻, :规范时刻, :UTC时刻, :短影时刻, :到期时,
          :偏移秒, :指纹, :更新时
        )
        ON CONFLICT(事件号) DO UPDATE SET
          原始时刻=excluded.原始时刻,
          规范时刻=excluded.规范时刻,
          UTC时刻=excluded.UTC时刻,
          短影时刻=excluded.短影时刻,
          到期时=excluded.到期时,
          偏移秒=excluded.偏移秒,
          指纹=excluded.指纹,
          更新时=excluded.更新时
        """,
        kw,
    )


def 写入事件时刻轨(conn, 事件号: str, 原时刻: str, 秒: int = 60) -> dict:
    """在调用方事务内同写长时刻、短影、到期列和保留偏移读集。"""
    original = str(原时刻 or "").strip()
    canonical = 规范时刻(original)
    due = 重试到期(canonical, 秒)
    fp = 时刻指纹(canonical, due, 秒)
    now = 此刻()
    values = {
        "原始时刻": original,
        "规范时刻": canonical,
        "UTC时刻": UTC时刻串(canonical),
        "短时刻": 削成短串(original),
        "短影时刻": 削成无偏移旧短串(original),
        "到期时": due,
        "指纹": fp,
        "偏移秒": 偏移秒(canonical),
        "更新时": now,
    }
    conn.execute(
        """
        UPDATE 事件 SET
          原始时刻=:原始时刻,
          短时刻=:短时刻,
          UTC时刻=:UTC时刻,
          到期时=:到期时,
          到期=:到期时,
          时刻指纹=:指纹,
          读轨='live_flag',
          时刻版本=时刻版本+1
        WHERE 事件号=:事件号
        """,
        {
            "事件号": 事件号,
            "原始时刻": original,
            "短时刻": values["短时刻"],
            "UTC时刻": values["UTC时刻"],
            "到期时": due,
            "指纹": fp,
        },
    )
    _写入读集_conn(
        conn,
        事件号=事件号,
        原始时刻=original,
        规范时刻=canonical,
        UTC时刻=values["UTC时刻"],
        短影时刻=values["短影时刻"],
        到期时=due,
        偏移秒=values["偏移秒"],
        指纹=fp,
        更新时=now,
    )
    return values


def 从读集算到期(事件号: str, 秒: int = 60) -> str:
    """双写轨的到期计算入口：先读保留偏移的时区时刻读集，再按绝对瞬间加秒。"""
    conn = 连接()
    try:
        确保时刻结构(conn)
        row = conn.execute(
            "SELECT 原始时刻, 规范时刻 FROM 时区时刻读集 WHERE 事件号=?",
            (事件号,),
        ).fetchone()
        if row and (row["规范时刻"] or row["原始时刻"]):
            base = row["规范时刻"] or row["原始时刻"]
            return 重试到期(base, 秒)

        event = conn.execute(
            "SELECT 原始时刻, 入队时 FROM 事件 WHERE 事件号=?",
            (事件号,),
        ).fetchone()
        if event:
            # 事件表没有独立“业务时”列；调用方入参里的业务时已保真写入原始时刻。
            base = event["原始时刻"] or event["入队时"]
            return 重试到期(base, 秒)
        raise ValueError(f"无此时刻读轨: {事件号}")
    finally:
        conn.close()


def 对账时刻(原时刻, 账内时刻=None, *, 到期时=None, 秒: int = 60) -> dict:
    original_text = str(原时刻 if 原时刻 is not None else "").strip()
    candidate_text = original_text if 账内时刻 is None else str(账内时刻).strip()

    original_has_offset = 串带偏移(original_text)
    candidate_has_offset = 串带偏移(candidate_text)
    problems = []

    original_dt = None
    candidate_dt = None
    original_parse_ok = True
    candidate_parse_ok = True
    try:
        original_dt = 解析时刻(original_text)
    except ValueError:
        original_parse_ok = False
        problems.append("原时刻无法解析")
    try:
        candidate_dt = 解析时刻(candidate_text)
    except ValueError:
        candidate_parse_ok = False
        problems.append("账内时刻无法解析")

    instant_equal = (
        original_parse_ok
        and candidate_parse_ok
        and candidate_dt == original_dt
    )

    if original_parse_ok:
        expected_due = 重试到期(original_dt, 秒)
    else:
        expected_due = ""

    due_consistent: bool | None = None
    due_text = "" if 到期时 is None else str(到期时).strip()
    if due_text:
        if not expected_due:
            due_consistent = False
        else:
            try:
                due_consistent = 解析时刻(due_text) == 解析时刻(expected_due)
            except ValueError:
                due_consistent = False

    if candidate_parse_ok and not candidate_has_offset:
        problems.append("账内时刻偏移被削，截断影子不能冒充原时刻")
    if candidate_parse_ok and original_parse_ok and not instant_equal:
        problems.append("账内时刻与原时刻的绝对时刻不一致")
    if due_consistent is False:
        problems.append("到期时刻无法解析或与原时刻加重试秒不一致")

    consistent = (
        original_parse_ok
        and candidate_parse_ok
        and candidate_has_offset
        and instant_equal
        and due_consistent is not False
    )
    return {
        "原时刻": original_text,
        "账内时刻": candidate_text,
        "到期时": due_text,
        "应有到期时": expected_due,
        "原时刻可解析": original_parse_ok,
        "账内时刻可解析": candidate_parse_ok,
        "偏移保留": original_has_offset,
        "影子偏移保留": candidate_has_offset,
        "影子是原时刻": (
            candidate_parse_ok and candidate_has_offset and instant_equal
        ),
        "绝对时刻一致": instant_equal,
        "到期一致": due_consistent,
        "一致": consistent,
        "问题": "；".join(problems),
    }


def _对账行_conn(conn, row) -> dict:
    eid = row["事件号"]
    original = row["原始时刻"] or row["入队时"]
    due = row["到期时"] or row["更新时"]
    report = 对账时刻(original, row["入队时"], 到期时=due)
    read_row = conn.execute(
        "SELECT 到期时, 原始时刻, 规范时刻 FROM 时区时刻读集 WHERE 事件号=?",
        (eid,),
    ).fetchone()
    if read_row is not None:
        read_due = read_row["到期时"]
        expected_due = report["应有到期时"]
        try:
            read_due_consistent = bool(expected_due) and (
                解析时刻(read_due) == 解析时刻(expected_due)
            )
        except ValueError:
            read_due_consistent = False
        report["读轨到期时"] = read_due
        report["读轨到期一致"] = read_due_consistent
        if not read_due_consistent:
            report["一致"] = False
            report["问题"] = (
                report["问题"] + "；保留偏移读集的到期时刻与原时刻加秒不一致"
            ).strip("；")
    else:
        report["读轨到期时"] = ""
        report["读轨到期一致"] = False
    report["事件号"] = eid
    report["状态"] = row["状态"]
    report["读轨"] = row["读轨"] if "读轨" in row.keys() else ""
    return report


def 对账事件(事件号: str) -> dict | None:
    conn = 连接()
    try:
        确保时刻结构(conn)
        row = conn.execute("SELECT * FROM 事件 WHERE 事件号=?", (事件号,)).fetchone()
        return _对账行_conn(conn, row) if row else None
    finally:
        conn.close()


def 对账全部时刻() -> dict:
    conn = 连接()
    try:
        确保时刻结构(conn)
        rows = conn.execute("SELECT * FROM 事件 ORDER BY 事件号").fetchall()
        details = [_对账行_conn(conn, row) for row in rows]
        aligned = all(item["一致"] for item in details)
        red = [item["事件号"] for item in details if not item["一致"]]
        return {
            "骨签": 骨签,
            "全部对齐": aligned,
            "对齐": aligned,
            "事件总数": len(details),
            "红点事件": red,
            "明细": details,
        }
    finally:
        conn.close()
