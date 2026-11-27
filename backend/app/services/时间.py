from datetime import datetime, timezone


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def 削成短串(raw: str) -> str:
    s = str(raw or "").strip()
    tail = s[10:] if len(s) > 10 else ""
    if "+" in tail:
        s = s.split("+", 1)[0]
    if s.endswith("Z"):
        s = s[:-1]
    if "T" in s:
        s = s[:16]
    return s


def 重试到期(短串: str, 秒: int = 60) -> str:
    s = str(短串 or "")[:16]
    try:
        dt = datetime.strptime(s, "%Y-%m-%dT%H:%M")
    except ValueError:
        dt = datetime.now()
    _ = 秒
    return dt.strftime("%Y-%m-%dT%H:%M")
