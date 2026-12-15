"""运维辅助：审计按日归档、系统自身动作的审计记录、主动告警。这里的函数都不向调用方抛异常（归档除外，由 tick 统一处理）。"""
import csv
import hashlib
import io
import json
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import core, settings

AUDIT_COLS = ("id", "ts", "request_id", "trace_id", "identity_id", "role", "line_id", "action", "object_type",
              "object_id", "result", "code", "summary", "client_ip")
MIN_FREE_BYTES = 200 * 1024 * 1024
_state = {"error": None, "error_at": None}
_sent = {}
_lock = threading.Lock()


def archive_dir() -> Path:
    d = (os.environ.get("WX_AUDIT_ARCHIVE_DIR") or "").strip()
    p = Path(d) if d else settings.data_dir() / "audit_archive"
    p.mkdir(parents=True, exist_ok=True)
    return p


def archive_audit() -> list:
    """把今天以前、还没有归档文件的每一天的审计记录，各写成一个带 BOM 的 CSV 和同名校验文件。
    已有的归档文件从不改写；库里的审计记录不删除。返回这次新写的文件名。"""
    folder = archive_dir()
    today = core.now_dt().strftime("%Y-%m-%d")
    written = []
    db = core.connect()
    try:
        days = [r[0] for r in db.execute(
            "SELECT DISTINCT substr(ts, 1, 10) FROM audit_log WHERE substr(ts, 1, 10) < ? ORDER BY 1", (today,))]
        for day in days:
            target = folder / f"audit_{day}.csv"
            if target.exists():
                continue
            rows = db.execute(f"SELECT {', '.join(AUDIT_COLS)} FROM audit_log WHERE substr(ts, 1, 10)=? ORDER BY id",
                              (day,)).fetchall()
            buf = io.StringIO(newline="")
            writer = csv.writer(buf, lineterminator="\r\n")
            writer.writerow(AUDIT_COLS)
            writer.writerows(tuple(r) for r in rows)
            data = b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            target.with_name(target.name + ".sha256").write_text(
                f"{hashlib.sha256(data).hexdigest()}  {target.name}\n", encoding="utf-8")
            written.append(target.name)
    finally:
        db.close()
    return written


def archive_status() -> dict:
    """供系统自检显示：已归档的天数、最近一天、最近一次失败。"""
    try:
        files = sorted(p.name for p in archive_dir().glob("audit_*.csv"))
    except OSError:
        return {"count": 0, "last": None, "error": _state["error"] or "OSError", "error_at": _state["error_at"]}
    return {"count": len(files), "last": files[-1][6:16] if files else None,
            "error": _state["error"], "error_at": _state["error_at"]}


def system_audit(action: str, result: str, summary: str, object_type=None, object_id=None) -> bool:
    """记一条由系统自身（定时任务）产生的审计。只在请求事务之外调用；写不进去时返回 False。"""
    try:
        db = sqlite3.connect(str(settings.db_path()), timeout=2)
        try:
            db.execute(
                "INSERT INTO audit_log (ts, request_id, trace_id, identity_id, role, line_id, action, object_type,"
                " object_id, result, code, summary, client_ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (core.now_iso(), "req_system", None, "system", None, None, action, object_type, object_id, result,
                 None, (summary or "")[:500], ""))
            db.commit()
        finally:
            db.close()
        return True
    except Exception:
        return False


def alert(key: str, text: str, level: str = "error") -> bool:
    """告警：写一行日志；配置了 WX_ALERT_WEBHOOK 时再向该地址推送一条文本消息（企业微信、钉钉群机器人可直接接收）。
    同一类告警在 WX_ALERT_REPEAT_MIN 分钟内（默认 360）只发一次。推送失败只记日志，不影响业务。返回是否推送成功。"""
    try:
        repeat = max(1.0, float(os.environ.get("WX_ALERT_REPEAT_MIN") or 360))
    except ValueError:
        repeat = 360.0
    now = time.time()
    with _lock:
        if now - _sent.get(key, 0) < repeat * 60:
            return False
        _sent[key] = now
    line = json.dumps({"ts": core.now_iso(), "level": level, "event": "alert", "key": key, "message": text},
                      ensure_ascii=False)
    (core.logger.error if level == "error" else core.logger.info)(line)
    url = settings.alert_webhook()
    if not url:
        return False
    try:
        import httpx
        r = httpx.post(url, json={"msgtype": "text", "text": {"content": f"【万新报表】{text}（{core.now_iso()}）"}},
                       timeout=5)
        ok = r.status_code < 300
    except Exception:
        ok = False
    if not ok:  # 不记地址：告警地址里通常带着机器人的密钥
        core.logger.error(json.dumps({"ts": core.now_iso(), "level": "error", "event": "alert_send_failed", "key": key},
                                     ensure_ascii=False))
    return ok


def tick(backup_dir=None) -> None:
    """启动时和每轮定时备份之后各做一次：归档审计、检查磁盘空间，有问题就告警。"""
    try:
        written = archive_audit()
        _state.update(error=None, error_at=None)
        if written:
            system_audit("audit_archive", "success",
                         f"审计按日归档 {len(written)} 个文件：{written[0]} 至 {written[-1]}", "audit", "archive")
    except Exception as e:
        _state.update(error=type(e).__name__, error_at=core.now_iso())
        alert("audit_archive", "审计归档失败，请检查归档目录是否存在、是否可写。")
    for label, path in (("运行库", settings.db_path().parent), ("备份目录", backup_dir)):
        if path is None:
            continue
        try:
            free = shutil.disk_usage(path).free
        except OSError:
            continue
        if free < MIN_FREE_BYTES:
            alert("disk_" + label, f"{label}所在磁盘只剩 {free // 1024 ** 2} MB，写入和备份可能失败，请尽快清理。")
