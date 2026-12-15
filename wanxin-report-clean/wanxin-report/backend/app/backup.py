"""备份与恢复：SQLite 在线备份接口 + sha256 校验 + integrity_check + pre_restore。"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import core, ops, settings
from .core import ApiError

# 加密备份的文件格式：8 字节标记 + 16 字节随机数 + 密文 + 32 字节校验（HMAC-SHA256，覆盖前面全部内容）。
# 只用标准库：密钥由口令经 PBKDF2-SHA256 派生，密钥流由 SHAKE-256 逐块生成。
MAGIC = b"WXBKENC1"
_CHUNK = 1 << 20
_pruned = []
_archived = []


class _Locked(Exception):
    """加密备份打不开：没有配置口令、口令不对，或文件被改动。"""


@lru_cache(maxsize=4)
def _derive(key: bytes):
    dk = hashlib.pbkdf2_hmac("sha256", key, b"wx-report-backup-v1", 100_000, 64)
    return dk[:32], dk[32:]


def _keys():
    key = settings.backup_key()
    return _derive(key) if key else None


def is_encrypted(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(len(MAGIC)) == MAGIC


def _xor(data: bytes, enc_key: bytes, nonce: bytes, index: int) -> bytes:
    stream = hashlib.shake_256(enc_key + nonce + index.to_bytes(8, "big")).digest(len(data))
    return (int.from_bytes(data, "big") ^ int.from_bytes(stream, "big")).to_bytes(len(data), "big")


def _encrypt_file(src: Path, dst: Path, keys) -> None:
    enc_key, mac_key = keys
    nonce = secrets.token_bytes(16)
    mac = hmac.new(mac_key, MAGIC + nonce, hashlib.sha256)
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(MAGIC + nonce)
        for i, chunk in enumerate(iter(lambda: fin.read(_CHUNK), b"")):
            ct = _xor(chunk, enc_key, nonce, i)
            mac.update(ct)
            fout.write(ct)
        fout.write(mac.digest())


def _decrypt_file(src: Path, dst, keys) -> bool:
    """校验并解密；dst 为 None 时只校验。口令不对或文件被改动时返回 False，且不留下 dst。"""
    enc_key, mac_key = keys
    body = src.stat().st_size - len(MAGIC) - 16 - 32
    if body < 0:
        return False
    fout = open(dst, "wb") if dst is not None else None
    try:
        with open(src, "rb") as fin:
            head = fin.read(len(MAGIC) + 16)
            nonce = head[len(MAGIC):]
            mac = hmac.new(mac_key, head, hashlib.sha256)
            i = 0
            while body > 0:
                chunk = fin.read(min(_CHUNK, body))
                if not chunk:
                    break
                body -= len(chunk)
                mac.update(chunk)
                if fout is not None:
                    fout.write(_xor(chunk, enc_key, nonce, i))
                i += 1
            ok = hmac.compare_digest(fin.read(32), mac.digest())
    finally:
        if fout is not None:
            fout.close()
    if not ok and dst is not None:
        Path(dst).unlink(missing_ok=True)
    return ok


def _remove_temp(tmp: Path) -> None:
    """删掉明文临时文件，连同 SQLite 可能留在旁边的 -wal、-shm。"""
    for p in (tmp, tmp.with_name(tmp.name + "-wal"), tmp.with_name(tmp.name + "-shm")):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def _plain(path: Path):
    """给出可以直接用 SQLite 打开的文件：未加密的备份就是它自己；加密的先校验并解密到运行库目录下的临时文件，用完即删。"""
    if not is_encrypted(path):
        yield path
        return
    try:
        keys = _keys()
    except ValueError:
        keys = None
    if keys is None:
        raise _Locked()
    tmp = db_path().parent / f".restore_{secrets.token_hex(4)}.tmp"
    try:
        if not _decrypt_file(path, tmp, keys):
            raise _Locked()
        yield tmp
    finally:
        _remove_temp(tmp)

NAME_RE = re.compile(r"^wx_report_(\d{8})_(\d{6})_(initial|startup|scheduled|manual|pre_restore)\.db$")
KINDS = ("initial", "startup", "scheduled", "manual", "pre_restore")
AUTO_KINDS = ("startup", "scheduled", "pre_restore")
_lock = threading.Lock()
_scheduler_started = False


def _setting(*names, default=None):
    """兼容 settings 里的函数或常量两种写法。"""
    for name in names:
        v = getattr(settings, name, None)
        if v is None:
            continue
        return v() if callable(v) else v
    return default


def db_path() -> Path:
    return Path(_setting("db_path", "DB_PATH"))


def backup_dir() -> Path:
    d = _setting("backup_dir", "BACKUP_DIR")
    p = Path(d) if d else db_path().parent / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _env_count(name: str, default: int) -> int:
    """非负整数环境变量；未设置、写错或为负时取默认值。"""
    raw = (os.environ.get(name) or "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value >= 0 else default


def interval_min() -> float:
    """定时备份间隔（分钟），默认 30，最小 1。"""
    try:
        return max(1.0, float(os.environ.get("BACKUP_INTERVAL_MIN") or 30))
    except ValueError:
        return 30.0


_schedule = {"last_ok": None, "last_error": None, "last_error_at": None, "fail_count": 0,
             "copy_ok": None, "copy_error": None, "copy_error_at": None}


def schedule_status() -> dict:
    """定时备份的最近结果，供系统自检显示。"""
    return dict(_schedule)


def _describe(path: Path) -> dict:
    m = NAME_RE.match(path.name)
    d, t, kind = m.group(1), m.group(2), m.group(3)
    created = f"{d[:4]}-{d[4:6]}-{d[6:]}T{t[:2]}:{t[2:4]}:{t[4:]}+08:00"
    side = path.with_name(path.name + ".sha256")
    recorded = ""
    if side.exists():
        parts = side.read_text(encoding="utf-8").split()
        recorded = parts[0] if parts else ""
    actual = _sha256(path)
    verified, encrypted = bool(recorded) and recorded == actual, is_encrypted(path)
    if encrypted and verified:  # 加密备份还要过带密钥的校验：没有口令、口令不对或文件被整体替换都算不通过
        try:
            keys = _keys()
        except ValueError:
            keys = None
        verified = keys is not None and _decrypt_file(path, None, keys)
    return {"name": path.name, "kind": kind, "size_bytes": path.stat().st_size, "sha256": recorded or actual,
            "created_at": created, "verified": verified, "encrypted": encrypted}


def _files() -> list:
    return sorted((p for p in backup_dir().iterdir() if NAME_RE.match(p.name)), key=lambda p: p.name[10:25], reverse=True)


def list_backups() -> list:
    return [_describe(p) for p in _files()]


def prune_plan(names, now: datetime, keep: int = 20, keep_days: int = 30) -> list:
    """分层保留规则（纯函数）：给出备份文件名和当前时间（+08:00），返回应删除的文件名。
    手动与首次导入备份从不自动删除；自动备份（启动、定时、恢复前）留最新 keep 份（0 表示全部保留），
    另外每个自然日最新的一份留 keep_days 天（0 表示不做按日保留）；最新一份恢复前备份始终保留。"""
    if keep == 0:
        return []
    auto = sorted((n for n in names if (m := NAME_RE.match(n)) and m.group(3) in AUTO_KINDS),
                  key=lambda n: n[10:25], reverse=True)
    kept = set(auto[:keep])
    kept.update([n for n in auto if n.endswith("_pre_restore.db")][:1])
    seen_days = set()
    for n in auto:  # 从新到旧，每个自然日遇到的第一份就是当天最新的一份
        day = n[10:18]
        if day in seen_days:
            continue
        seen_days.add(day)
        if (now.date() - datetime.strptime(day, "%Y%m%d").date()).days < keep_days:
            kept.add(n)
    return [n for n in auto if n not in kept]


RETENTION_CHOICES = (0, 30, 90, 180, 365)


def _policy_path() -> Path:
    return settings.data_dir() / "backup_policy.json"


def retention_days():
    """「备份」页上选的自动备份保留时长（天，0 表示一直保留）；没在页面上选过时返回 None。
    存成运行库目录下的一个小文件，不放进数据库，这样恢复备份不会把它带回旧值。"""
    try:
        value = json.loads(_policy_path().read_text(encoding="utf-8")).get("keep_days")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def set_retention_days(days: int) -> None:
    path = _policy_path()
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps({"keep_days": days, "updated_at": core.now_iso()}), encoding="utf-8")
    os.replace(tmp, path)


def retention() -> dict:
    """当前生效的保留规则，供「备份」页显示。页面上选过的优先，其次是环境变量，都没有就是全部保留。"""
    days = retention_days()
    keep = _env_count("BACKUP_KEEP", 0)
    try:
        archived = sum(1 for p in archive_dir().iterdir() if NAME_RE.match(p.name))
    except OSError:
        archived = 0
    return {"days": days if days is not None else 0,
            "source": "page" if days is not None else ("env" if keep else "default"),
            "env_keep": keep, "env_keep_days": _env_count("BACKUP_KEEP_DAYS", 30),
            "choices": list(RETENTION_CHOICES), "archived": archived, "archive_dir": str(archive_dir())}


def age_plan(names, now: datetime, days: int) -> list:
    """按时长保留（纯函数）：自动备份里日期早于 days 天的列入清理；手动与首次导入备份不动；最新一份恢复前备份始终保留。"""
    auto = sorted((n for n in names if (m := NAME_RE.match(n)) and m.group(3) in AUTO_KINDS),
                  key=lambda n: n[10:25], reverse=True)
    newest_pre = [n for n in auto if n.endswith("_pre_restore.db")][:1]
    return [n for n in auto if n not in newest_pre
            and (now.date() - datetime.strptime(n[10:18], "%Y%m%d").date()).days >= days]


def archive_dir() -> Path:
    """归档目录：备份目录下的 archive。移进来的备份不再自动清理，也不出现在备份列表里。"""
    return backup_dir() / "archive"


def _prune() -> None:
    """超出保留规则的自动备份：是所在自然日最新一份的，移入归档目录长期保留；同一天内其余的才删除。
    默认全部保留，不清理；只有在「备份」页选了保留时长，或设置了 BACKUP_KEEP 时才会走到清理这一步。
    BACKUP_KEEP_DAYS=0（不做按日保留）时不归档。归档目录不可用时留在原地，不删除。"""
    folder = backup_dir()
    names = [p.name for p in _files()]
    chosen = retention_days()
    if chosen is not None:  # 页面上选过保留时长：到期的每日最新一份归档，其余清理；选「一直保留」则什么都不动
        if chosen == 0:
            return
        plan, to_archive = age_plan(names, core.now_dt(), chosen), True
    else:  # 没选过：按环境变量；BACKUP_KEEP 默认 0，即全部保留
        keep_days = _env_count("BACKUP_KEEP_DAYS", 30)
        plan, to_archive = prune_plan(names, core.now_dt(), _env_count("BACKUP_KEEP", 0), keep_days), keep_days > 0
    day_latest = {}
    for n in sorted((n for n in names if NAME_RE.match(n).group(3) in AUTO_KINDS), key=lambda n: n[10:25], reverse=True):
        day_latest.setdefault(n[10:18], n)
    for name in plan:
        if to_archive and day_latest.get(name[10:18]) == name:
            try:
                dest = archive_dir()
                dest.mkdir(parents=True, exist_ok=True)
                for src in (folder / name, folder / (name + ".sha256")):
                    if src.exists():
                        os.replace(src, dest / src.name)
                _archived.append(name)
            except OSError:
                pass
            continue
        for target in (folder / name, folder / (name + ".sha256")):
            try:
                target.unlink()
            except OSError:
                pass
        _pruned.append(name)


def flush_pruned() -> None:
    """把按保留规则删掉或移入归档目录的旧自动备份记进审计。只在请求事务之外调用（启动时、定时任务里）。"""
    if _pruned:
        names = list(_pruned)
        if ops.system_audit("backup_prune", "success", f"按保留规则删除 {len(names)} 份旧的自动备份：{names[-1]} 至 {names[0]}",
                            "backup", names[0]):
            del _pruned[:len(names)]
    if _archived:
        names = list(_archived)
        if ops.system_audit("backup_archive", "success", f"按保留规则把 {len(names)} 份每日最新的旧备份移入归档目录：{names[-1]} 至 {names[0]}",
                            "backup", names[0]):
            del _archived[:len(names)]


def create_backup(kind: str) -> dict:
    if kind not in KINDS:
        raise ValueError("kind")
    keys = _keys()  # 口令配置有误时直接失败，不悄悄写成不加密的备份
    with _lock:
        folder = backup_dir()
        stamp = datetime.now(core.TZ)
        while True:
            path = folder / f"wx_report_{stamp.strftime('%Y%m%d_%H%M%S')}_{kind}.db"
            if not any(folder.glob(f"wx_report_{stamp.strftime('%Y%m%d_%H%M%S')}_*.db")):
                break
            stamp += timedelta(seconds=1)
        plain = db_path().parent / f".backup_{secrets.token_hex(4)}.tmp" if keys else path  # 明文不落到备份盘
        try:
            src = sqlite3.connect(str(db_path()), timeout=5)
            try:
                dst = sqlite3.connect(str(plain))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            if keys:
                _encrypt_file(plain, path, keys)
        finally:
            if keys:
                _remove_temp(plain)
        digest = _sha256(path)
        path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="utf-8")
        info = _describe(path)
        _copy_out(path)
        _prune()
        return info


def _copy_out(path: Path) -> None:
    """配置了 WX_BACKUP_COPY_DIR 时，把刚生成的备份和校验文件再复制一份过去（另一块盘或映射的网络盘）。
    复制失败不影响本次备份：记日志、记到自检、发告警。"""
    target = _setting("backup_copy_dir")
    if not target:
        return
    try:
        target.mkdir(parents=True, exist_ok=True)
        for src in (path, path.with_name(path.name + ".sha256")):
            part = target / (src.name + ".part")
            shutil.copyfile(src, part)
            os.replace(part, target / src.name)
        _schedule["copy_error"], _schedule["copy_ok"] = None, core.now_iso()
    except OSError as e:
        _schedule["copy_error"], _schedule["copy_error_at"] = type(e).__name__, core.now_iso()
        core.logger.error(json.dumps({"ts": _schedule["copy_error_at"], "level": "error", "event": "backup_copy_failed",
                                      "error": type(e).__name__, "message": "备份已生成，但复制到第二备份目录失败。"},
                                     ensure_ascii=False))
        ops.alert("backup_copy_failed", "备份已生成，但复制到第二备份目录失败，请检查 WX_BACKUP_COPY_DIR 指向的目录。")


def restore(name: str) -> dict:
    """按固定顺序恢复；任一步失败则运行库不变。返回 pre_restore 备份对象。"""
    not_found = ApiError("NOT_FOUND", "没有找到这份备份文件。", "请刷新备份列表后重新选择。")
    if not NAME_RE.match(name or ""):
        raise not_found
    path = backup_dir() / name
    side = path.with_name(name + ".sha256")
    if not path.is_file():
        raise not_found
    mismatch = ApiError("BACKUP_CHECKSUM_MISMATCH", "这份备份的校验值或完整性检查没有通过，已停止恢复，当前数据没有变化。",
                        "请换一份校验通过的备份再试。")
    parts = side.read_text(encoding="utf-8").split() if side.is_file() else []
    if not parts or parts[0] != _sha256(path):
        raise mismatch
    try:
        with ExitStack() as stack:
            plain = stack.enter_context(_plain(path))
            try:
                chk = sqlite3.connect(f"file:{plain.as_posix()}?mode=ro", uri=True)
                try:
                    ok = chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                finally:
                    chk.close()
            except sqlite3.Error:
                ok = False
            if not ok:
                raise mismatch
            pre = create_backup("pre_restore")
            pre_plain = stack.enter_context(_plain(backup_dir() / pre["name"]))
            try:
                src = sqlite3.connect(f"file:{plain.as_posix()}?mode=ro", uri=True)
                dst = sqlite3.connect(str(db_path()), timeout=5)
                try:
                    dst.execute("PRAGMA busy_timeout=5000")
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=WAL")
                    dst.executescript((settings.BACKEND_DIR / "app" / "schema.sql").read_text(encoding="utf-8"))  # 旧备份补齐新表
                    _keep_audit(dst, pre_plain)
                    dst.execute("UPDATE sessions SET revoked_at=? WHERE revoked_at IS NULL", (core.now_iso(),))
                    dst.execute("UPDATE pending_actions SET status='cancelled' WHERE status='pending'")
                    dst.commit()
                finally:
                    dst.close()
                    src.close()
            except sqlite3.Error:
                raise ApiError("INTERNAL_ERROR", "恢复备份时出错，已停止。", "请稍后重试；如仍失败，可用恢复前自动另存的备份还原。")
    except _Locked:
        raise ApiError("BACKUP_CHECKSUM_MISMATCH",
                       "这份备份是加密保存的，但当前没有配置备份口令，或口令与备份时不一致，已停止恢复，当前数据没有变化。",
                       "请在 backend\\.env 里配置备份时使用的 WX_BACKUP_KEY，重启服务后再试。")
    return pre


_AUDIT_COLS = ("ts, request_id, trace_id, identity_id, role, line_id, action, object_type, object_id, result, code,"
               " summary, client_ip")


def _keep_audit(dst, pre_path: Path) -> None:
    """恢复只回退业务数据：把恢复前已有、备份里没有的审计记录、办理记录和已签发正式版补回，这三样只增不减。"""
    dst.execute("ATTACH DATABASE ? AS pre", (str(pre_path),))
    try:
        dst.execute(
            f"INSERT INTO main.audit_log ({_AUDIT_COLS}) SELECT {_AUDIT_COLS} FROM pre.audit_log p WHERE NOT EXISTS ("
            "SELECT 1 FROM main.audit_log m WHERE m.ts=p.ts AND m.request_id IS p.request_id AND m.action=p.action"
            " AND m.object_id IS p.object_id AND m.result=p.result) ORDER BY p.id")
        # 办理记录和已签发正式版同样只增不减：恢复点之后产生的补回，已有的不动
        for table in ("oa_records", "published_reports"):
            have = [r[1] for r in dst.execute(f"PRAGMA pre.table_info({table})")]
            cols = ", ".join(r[1] for r in dst.execute(f"PRAGMA main.table_info({table})") if r[1] in have)
            if cols:
                dst.execute(f"INSERT OR IGNORE INTO main.{table} ({cols}) SELECT {cols} FROM pre.{table}")
        dst.commit()
    finally:
        dst.execute("DETACH DATABASE pre")


def start_scheduler() -> None:
    """守护线程：每 BACKUP_INTERVAL_MIN 分钟做一次 scheduled 备份。"""
    global _scheduler_started
    if _scheduler_started:
        return
    _scheduler_started = True
    minutes = interval_min()
    stop = threading.Event()

    def loop():
        while not stop.wait(minutes * 60):
            try:
                create_backup("scheduled")
                _schedule["last_ok"] = core.now_iso()
                _schedule["last_error"] = None
            except Exception as e:  # 失败不能悄悄吞掉：记下来，自检页、启动窗口和日志文件都能看到
                _schedule["fail_count"] += 1
                _schedule["last_error"], _schedule["last_error_at"] = type(e).__name__, core.now_iso()
                core.logger.error(json.dumps({"ts": _schedule["last_error_at"], "level": "error",
                                              "event": "scheduled_backup_failed", "error": type(e).__name__,
                                              "message": "定时备份失败，请检查备份目录与磁盘空间。"}, ensure_ascii=False))
                ops.system_audit("backup_failed", "failed", f"定时备份失败（{type(e).__name__}）", "backup", "scheduled")
                ops.alert("backup_failed", "定时备份失败，请检查备份目录与磁盘空间。")
            try:
                flush_pruned()
                ops.tick(backup_dir())
            except Exception:  # 归档与告警出错不能让定时线程退出
                pass

    threading.Thread(target=loop, name="wx-backup-scheduler", daemon=True).start()
