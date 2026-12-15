"""运维与备份：日志落盘与轮转、自检实测（运行库、备份目录、监听地址）、备份目录可配置、备份分层保留。"""
import logging
import re
import sys
from collections import namedtuple
from datetime import datetime, timedelta

import pytest

from helpers import chat, data, err, items

FAKE_KEY = "sk-test-not-a-real-key-0003"
LOGGERS = ("wx", "uvicorn.error")


def _checks(c):
    return {i["key"]: i for i in items(data(c.get("/api/selfcheck")))}


# ---------------------------------------------------------------- 日志落盘

@pytest.fixture
def file_log(tmp_path, monkeypatch):
    from app import core
    monkeypatch.setenv("WX_LOG_DIR", str(tmp_path / "logs"))
    handlers = []

    def start():
        handlers.append(core.setup_file_log())
        return handlers[-1]
    yield start
    for h in handlers:
        if h is not None:
            for name in LOGGERS:
                logging.getLogger(name).removeHandler(h)
            h.close()


def test_log_file_gets_stack_but_no_secrets(client, file_log, tmp_path, monkeypatch):
    from app import backup
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    monkeypatch.setenv("WX_FORCE_MOCK", "1")
    handler = file_log()
    assert handler is not None and handler.maxBytes == 5 * 1024 * 1024 and handler.backupCount == 10
    sup = client("supervisor")
    chat(sup, "这句话只应留在审计里：暗号甲乙丙丁")

    def boom():
        raise RuntimeError("出错信息里夹带了 " + FAKE_KEY)
    monkeypatch.setattr(backup, "list_backups", boom)
    r = sup.get("/api/backups")
    err(r, 500, "INTERNAL_ERROR")
    assert "RuntimeError" not in r.text and "stack" not in r.text and ".py" not in r.text, "堆栈不能返回给客户端"
    logging.getLogger("uvicorn.error").warning("服务端提示一行")
    handler.flush()
    text = (tmp_path / "logs" / "wx_report.log").read_text(encoding="utf-8")
    line = [x for x in text.splitlines() if '"error": "RuntimeError"' in x][0]
    assert '"stack"' in line and "system.py" in line and "boom" in line and '"request_id": "req_' in line
    assert re.search(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00 WARNING 服务端提示一行$", text, re.M)
    assert '"path": "/api/chat"' in text and "+08:00" in text
    for secret in (FAKE_KEY, sup.cookies.get("wx_session"), "暗号甲乙丙丁"):
        assert secret and secret not in text, "日志里不能出现密钥、Cookie、请求体"


def test_log_rotation_and_limits(file_log, tmp_path, monkeypatch):
    from app import core
    monkeypatch.setenv("WX_LOG_MAX_MB", "1")
    monkeypatch.setenv("WX_LOG_KEEP", "2")
    handler = file_log()
    assert handler.maxBytes == 1024 * 1024 and handler.backupCount == 2
    for _ in range(3400):
        core.logger.info("x" * 1023)
    names = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert names == ["wx_report.log", "wx_report.log.1", "wx_report.log.2"], names


def test_log_file_can_be_disabled_or_unwritable(file_log, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WX_LOG_FILE", "0")
    assert file_log() is None and not (tmp_path / "logs").exists()
    monkeypatch.delenv("WX_LOG_FILE")
    (tmp_path / "blocker").write_text("占位文件", encoding="utf-8")
    monkeypatch.setenv("WX_LOG_DIR", str(tmp_path / "blocker" / "logs"))
    assert file_log() is None, "目录不可写时不能抛错"
    assert "日志目录不可写" in capsys.readouterr().out


def test_log_dir_defaults_to_data_dir(monkeypatch, tmp_path):
    from app import settings
    monkeypatch.setenv("WX_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("WX_LOG_DIR", raising=False)
    assert settings.log_dir() == tmp_path / "logs"
    monkeypatch.setenv("WX_LOG_DIR", str(tmp_path / "elsewhere"))
    assert settings.log_dir() == tmp_path / "elsewhere"


# ---------------------------------------------------------------- 自检实测

def test_selfcheck_db_integrity_and_disk_space(client, monkeypatch):
    from app.routers import system
    a = client("line_a")
    item = _checks(a)["db_wal"]
    assert item["ok"] is True and "完整性检查通过" in item["message"] and "剩余" in item["message"]
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(system.shutil, "disk_usage", lambda p: usage(10 ** 12, 10 ** 12, 100 * 1024 * 1024))
    item = _checks(a)["db_wal"]
    assert item["ok"] is False and "只剩 100 MB" in item["message"] and "200 MB" in item["message"]
    ok, message = system._db_item("wal", "*** in database main ***", 50 * 1024 ** 3)
    assert ok is False and "完整性检查没有通过" in message
    assert system._db_item("delete", "ok", 50 * 1024 ** 3)[0] is False
    assert system._db_item("wal", "ok", int(35.2 * 1024 ** 3)) == (True, "运行库已启用 WAL 模式，完整性检查通过，所在磁盘剩余 35.2 GB。")


def test_selfcheck_backup_staleness(client, monkeypatch):
    from app import backup
    sup = client("supervisor")
    item = _checks(sup)["backup_dir"]
    assert item["ok"] is True and "最近一份在" in item["message"] and "备份目录：" not in item["message"]
    for p in backup.backup_dir().iterdir():
        p.unlink()
    item = _checks(sup)["backup_dir"]
    assert item["ok"] is False and "还没有任何备份" in item["message"]
    (backup.backup_dir() / "wx_report_20260101_080000_scheduled.db").write_bytes(b"")
    item = _checks(sup)["backup_dir"]
    assert item["ok"] is False and "2026-01-01T08:00:00+08:00" in item["message"] and "3 倍" in item["message"]
    monkeypatch.setenv("BACKUP_INTERVAL_MIN", "10000000")
    assert _checks(sup)["backup_dir"]["ok"] is True, "间隔调大后同一份备份不算过期"


@pytest.mark.parametrize("argv,ok,frag", [
    (["uvicorn", "app.main:app"], True, "未能从启动参数确认监听地址"),
    (["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], True, "127.0.0.1"),
    (["uvicorn", "app.main:app", "--host=localhost"], True, "localhost"),
    (["uvicorn", "app.main:app", "--host", "::1"], True, "::1"),
    (["uvicorn", "app.main:app", "--host", "0.0.0.0"], False, "服务正监听在 0.0.0.0，本机以外的电脑可以访问"),
    (["uvicorn", "app.main:app", "--host=192.168.1.20"], False, "请改回 127.0.0.1"),
])
def test_selfcheck_listen_addr(client, monkeypatch, argv, ok, frag):
    monkeypatch.setattr(sys, "argv", argv)
    item = _checks(client("manager"))["listen_addr"]
    assert item["ok"] is ok and frag in item["message"], item


# ---------------------------------------------------------------- 备份目录与保留

def test_backup_dir_can_be_moved(client, tmp_path, monkeypatch):
    from app import settings
    custom = tmp_path / "another_disk" / "wx_backups"
    monkeypatch.setenv("WX_BACKUP_DIR", str(custom))
    sup = client("supervisor")
    name = data(sup.post("/api/backups"))["name"]
    assert (custom / name).is_file() and (custom / (name + ".sha256")).is_file(), "目录不存在时应自动创建"
    assert not (settings.data_dir() / "backups" / name).exists()
    listed = items(data(sup.get("/api/backups")))
    assert [b["name"] for b in listed] == [name] and listed[0]["verified"] is True
    item = _checks(sup)["backup_dir"]
    assert item["ok"] is True and str(custom) in item["message"]
    d = data(sup.post(f"/api/backups/{name}/restore", json={"confirm": True}))
    assert (custom / d["pre_restore"]["name"]).is_file()


def _name(dt, kind):
    return f"wx_report_{dt.strftime('%Y%m%d_%H%M%S')}_{kind}.db"


def test_prune_plan_tiers():
    from app import backup, core
    now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=core.TZ)
    day0 = now.replace(hour=0)
    auto = {(ago, hour): _name(day0 - timedelta(days=ago) + timedelta(hours=hour), "startup" if hour == 8 else "scheduled")
            for ago in range(40) for hour in (8, 12, 16)}
    fixed = [_name(day0 - timedelta(days=300), "initial")] + [_name(day0 - timedelta(days=n), "manual") for n in (1, 90, 200)]
    pre_new, pre_old = _name(day0 - timedelta(days=100), "pre_restore"), _name(day0 - timedelta(days=150), "pre_restore")
    names = list(auto.values()) + fixed + [pre_new, pre_old, "notes.txt"]

    gone = set(backup.prune_plan(names, now, keep=20, keep_days=30))
    kept = set(names) - gone
    assert not gone & set(fixed) and "notes.txt" not in gone, "手动与首次导入备份永不自动删除"
    newest20 = sorted(auto.values(), reverse=True)[:20]
    assert set(newest20) <= kept, "最新 20 份自动备份保留"
    for ago in range(30):
        assert auto[(ago, 16)] in kept, f"{ago} 天前当天最新的一份应保留"
    assert auto[(29, 12)] in gone and auto[(29, 8)] in gone, "按日保留只留当天最新的一份"
    assert all(auto[(ago, hour)] in gone for ago in range(30, 40) for hour in (8, 12, 16)), "超过 30 天的自动备份删除"
    assert pre_new in kept and pre_old in gone, "最新一份恢复前备份始终保留"
    assert len(gone) == 120 - (20 + 23) + 1

    gone = set(backup.prune_plan(names, now, keep=20, keep_days=0))
    assert set(names) - gone == set(newest20) | set(fixed) | {pre_new, "notes.txt"}, "不做按日保留时只留最新 20 份"
    assert backup.prune_plan(names, now, keep=0, keep_days=30) == [], "保留份数为 0 表示全部保留"
    assert set(backup.prune_plan(names, now, keep=1, keep_days=1)) == set(auto.values()) - {auto[(0, 16)]} | {pre_old}
