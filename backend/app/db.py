import os
import sqlite3
import time
from pathlib import Path

_默认数据目录 = Path(__file__).resolve().parent.parent / "data"
_默认夹具目录 = Path(__file__).resolve().parent.parent.parent / "fixtures"


def 当前数据目录() -> Path:
    # 测试若直接 monkeypatch app.db.数据目录/库路径，应优先尊重显式属性。
    explicit = globals().get("数据目录")
    if explicit is not None:
        return Path(explicit)
    return Path(os.environ.get("数据目录") or _默认数据目录)


def 当前库路径() -> Path:
    explicit_db = globals().get("库路径")
    if explicit_db is not None:
        return Path(explicit_db)
    return 当前数据目录() / "投递台.db"


def 当前夹具目录() -> Path:
    return Path(os.environ.get("夹具目录") or _默认夹具目录)


def __getattr__(name: str):
    # 兼容 `from app.db import 数据目录/库路径/夹具目录` 的旧式引用，同时保持
    # 路径按当前环境变量解析，避免测试模块收集阶段的临时目录被导入期常量冻结。
    if name == "数据目录":
        return 当前数据目录()
    if name == "库路径":
        return 当前库路径()
    if name == "夹具目录":
        return 当前夹具目录()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def 连接() -> sqlite3.Connection:
    data_dir = 当前数据目录()
    data_dir.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(当前库路径(), timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA busy_timeout = 15000")
    # 首次建库时两个连接可能同时切换 WAL；该 pragma 偶发不等待 busy handler，
    # 这里做有限重试，避免并发首调直接把 database is locked 漏给入队口。
    for attempt in range(100):
        try:
            c.execute("PRAGMA journal_mode = WAL")
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 99:
                c.close()
                raise
            time.sleep(0.02 * min(attempt + 1, 10))
    return c
