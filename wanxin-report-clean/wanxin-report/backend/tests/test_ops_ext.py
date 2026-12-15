"""查询不占写锁、制度增量载入、审计按日归档、告警、备份加密。口令均为测试用的假值。"""
import hashlib
import json
import shutil
import sqlite3
import time

import pytest

KEY = "Backup-pass-0001"


def _db():
    from app import core
    return core.connect()


# ---------------- 查询类请求不占写锁 ----------------
def test_get_is_not_blocked_by_a_writer(client):
    from app import settings
    sup = client("supervisor")
    writer = sqlite3.connect(str(settings.db_path()), isolation_level=None)
    try:
        writer.execute("BEGIN IMMEDIATE")  # 别人正占着写锁
        t0 = time.perf_counter()
        r = sup.get("/api/daily")
        assert r.status_code == 200 and r.json()["data"]["items"]
        assert sup.get("/api/health").status_code == 200
        assert time.perf_counter() - t0 < 2
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_get_reruns_as_write_on_lock_conflict(client, monkeypatch):
    from app.services import daily as svc
    real, calls = svc.list_reports, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)

    monkeypatch.setattr(svc, "list_reports", flaky)
    r = client("supervisor").get("/api/daily")
    assert r.status_code == 200 and len(calls) == 2


def test_post_still_fails_closed_on_audit_fault(client, monkeypatch):
    sup = client("supervisor")
    monkeypatch.setenv("WX_FAULT_AUDIT", "1")
    r = sup.get("/api/audit/export")
    assert r.status_code == 500 and r.json()["error"]["code"] == "AUDIT_WRITE_FAILED"


# ---------------- 制度增量载入 ----------------
def _kb_setup(tmp_path, monkeypatch, docs):
    from app import settings
    raw = tmp_path / "raw"
    shutil.copytree(str(settings.raw_dir()), str(raw))
    kb = raw / "03_制度知识库"
    shutil.copy(str(kb / "KN-02_日产填报与退回修订_v1.docx"), str(kb / "KN-02_日产填报与退回修订_v2.docx"))
    monkeypatch.setenv("WX_RAW_DIR", str(raw))
    base = settings.kb_manifest()
    monkeypatch.setattr(settings, "kb_manifest", lambda: {"base_dir": base["base_dir"], "docs": docs(base["docs"])})
    return kb


def test_incremental_loads_new_kb_version_and_retires_old(client, tmp_path, monkeypatch):
    def docs(old):
        out = [dict(d, status="retired", audience="none") if d["doc_id"] == "KN-02" else d for d in old]
        return out + [{"doc_id": "KN-02", "version": "v2", "title": "日产填报与退回修订", "status": "active",
                       "audience": "all", "file": "KN-02_日产填报与退回修订_v2.docx"}]

    _kb_setup(tmp_path, monkeypatch, docs)
    sup = client("supervisor")
    pre = sup.post("/api/data/import-incremental", json={}).json()["data"]
    assert pre["applied"] is False and pre["changes"] == 2
    assert [(d["doc_id"], d["version"]) for d in pre["kb"]["new"]] == [("KN-02", "v2")]
    assert pre["kb"]["new"][0]["clauses"] > 0
    assert pre["kb"]["status_changed"] == [{"doc_id": "KN-02", "version": "v1", "from": "active", "to": "retired"}]
    db = _db()
    try:
        assert db.execute("SELECT COUNT(*) FROM kb_docs WHERE doc_id='KN-02'").fetchone()[0] == 1  # 预览不写库
        done = sup.post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
        assert done["applied"] is True
        rows = {r["version"]: r["status"] for r in db.execute("SELECT * FROM kb_docs WHERE doc_id='KN-02'")}
        assert rows == {"v1": "retired", "v2": "active"}
        assert {r[0] for r in db.execute("SELECT DISTINCT version FROM kb_clauses WHERE doc_id='KN-02'")} == {"v2"}
    finally:
        db.close()
    listed = {d["doc_id"]: d["version"] for d in sup.get("/api/kb/docs").json()["data"]["items"]}
    assert listed["KN-02"] == "v2"
    again = sup.post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
    assert again["changes"] == 0 and again["kb"]["new"] == []


def test_incremental_kb_refuses_two_active_versions_and_silent_edits(client, tmp_path, monkeypatch):
    def docs(old):
        return old + [{"doc_id": "KN-02", "version": "v2", "title": "日产填报与退回修订", "status": "active",
                       "audience": "all", "file": "KN-02_日产填报与退回修订_v2.docx"}]

    kb = _kb_setup(tmp_path, monkeypatch, docs)
    shutil.copy(str(kb / "KN-04_主管审核留档规范_v1.docx"), str(kb / "KN-03_角色权限与报表发布_v1.docx"))  # 版本号没变，正文被换
    r = client("supervisor").post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
    assert r["changes"] == 0 and r["applied"] is False
    assert [(d["doc_id"], d["version"]) for d in r["kb"]["skipped"]] == [("KN-02", "v2")]
    assert [(d["doc_id"], d["version"]) for d in r["kb"]["changed_ignored"]] == [("KN-03", "v1")]


# ---------------- 审计按日归档 ----------------
def _old_audit(day="2026-12-01"):
    db = _db()
    try:
        db.execute("INSERT INTO audit_log (ts, request_id, identity_id, action, result, summary, client_ip)"
                   " VALUES (?,?,?,?,?,?,?)", (day + "T10:00:00+08:00", "req_t", "supervisor", "login", "success", "=旧记录", ""))
    finally:
        db.close()


def test_audit_archive_writes_one_file_per_past_day(client, tmp_path, monkeypatch):
    from app import ops
    sup = client("supervisor")
    monkeypatch.setenv("WX_AUDIT_ARCHIVE_DIR", str(tmp_path / "arch"))
    _old_audit()
    assert ops.archive_audit() == ["audit_2026-12-01.csv"]  # 今天的不归档
    f = tmp_path / "arch" / "audit_2026-12-01.csv"
    raw = f.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and "旧记录" in raw.decode("utf-8")
    assert (tmp_path / "arch" / "audit_2026-12-01.csv.sha256").read_text().split()[0] == hashlib.sha256(raw).hexdigest()
    _old_audit()  # 同一天后来又多了记录：已有的归档文件不改写
    assert ops.archive_audit() == [] and f.read_bytes() == raw
    ops.tick()
    item = {i["key"]: i for i in sup.get("/api/selfcheck").json()["data"]["items"]}["audit_archive"]
    assert item["ok"] and "2026-12-01" in item["message"]
    db = _db()
    try:
        assert db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] > 2  # 归档不删库里的记录
    finally:
        db.close()


def test_audit_archive_failure_shows_in_selfcheck_and_alerts(client, tmp_path, monkeypatch):
    from app import ops
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x")
    monkeypatch.setenv("WX_AUDIT_ARCHIVE_DIR", str(blocker))
    monkeypatch.setattr(ops, "_sent", {})
    sent = []
    monkeypatch.setattr(ops, "alert", lambda key, text, level="error": sent.append(key))
    ops.tick()
    assert sent == ["audit_archive"]
    item = {i["key"]: i for i in client("supervisor").get("/api/selfcheck").json()["data"]["items"]}["audit_archive"]
    assert item["ok"] is False
    monkeypatch.delenv("WX_AUDIT_ARCHIVE_DIR")
    ops.tick()
    assert ops.archive_status()["error"] is None


# ---------------- 告警 ----------------
def test_alert_posts_once_and_never_logs_the_address(client, monkeypatch, caplog):
    import httpx
    from app import ops
    client()
    posts = []

    class R:
        status_code = 200

    monkeypatch.setattr(httpx, "post", lambda url, json=None, timeout=None: posts.append((url, json, timeout)) or R())
    monkeypatch.setattr(ops, "_sent", {})
    assert ops.alert("backup_failed", "定时备份失败") is False and posts == []  # 没配地址：只记日志
    monkeypatch.setattr(ops, "_sent", {})
    monkeypatch.setenv("WX_ALERT_WEBHOOK", "https://hook.example.test/send?key=SECRET-TOKEN")
    with caplog.at_level("INFO", logger="wx"):
        assert ops.alert("backup_failed", "定时备份失败") is True
        assert ops.alert("backup_failed", "定时备份失败") is False  # 同一类告警短时间内只发一次
        monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("x")))
        assert ops.alert("disk_运行库", "磁盘不足") is False  # 推送失败不抛错
    assert len(posts) == 1 and posts[0][1]["msgtype"] == "text" and "定时备份失败" in posts[0][1]["text"]["content"]
    assert posts[0][2] == 5
    assert "SECRET-TOKEN" not in caplog.text and "alert_send_failed" in caplog.text
    monkeypatch.setenv("WX_ALERT_WEBHOOK", "ftp://nope")
    from app import settings
    assert settings.alert_webhook() == ""


def test_low_disk_alert_and_system_audit(client, monkeypatch):
    from collections import namedtuple
    from app import ops
    client()
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(ops.shutil, "disk_usage", lambda p: usage(10 ** 9, 10 ** 9, 50 * 1024 * 1024))
    sent = []
    monkeypatch.setattr(ops, "alert", lambda key, text, level="error": sent.append((key, text)))
    ops.tick()
    assert [k for k, _ in sent] == ["disk_运行库"] and "50 MB" in sent[0][1]
    assert ops.system_audit("backup_failed", "failed", "定时备份失败（OSError）", "backup", "scheduled") is True
    db = _db()
    try:
        row = db.execute("SELECT identity_id, result FROM audit_log WHERE action='backup_failed'").fetchone()
        assert tuple(row) == ("system", "failed")
    finally:
        db.close()


# ---------------- 备份加密 ----------------
def test_encrypted_backup_roundtrip(client, monkeypatch):
    from app import backup
    monkeypatch.setenv("WX_BACKUP_KEY", KEY)
    sup = client("supervisor")
    info = sup.post("/api/backups", json={}).json()["data"]
    path = backup.backup_dir() / info["name"]
    assert info["encrypted"] is True and info["verified"] is True
    blob = path.read_bytes()
    assert blob.startswith(backup.MAGIC) and b"SQLite format 3" not in blob and b"WX-A-2026" not in blob
    assert not [p for p in (path.parent.parent).glob(".backup_*")]  # 明文临时文件已删
    db = _db()
    try:
        db.execute("UPDATE erp_orders SET order_qty=1 WHERE order_id='ERP-WX-0001'")
        before = db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        db.close()
    r = sup.post(f"/api/backups/{info['name']}/restore", json={"confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["pre_restore"]["encrypted"] is True  # 恢复前另存的那份同样加密
    db = _db()
    try:
        assert db.execute("SELECT order_qty FROM erp_orders WHERE order_id='ERP-WX-0001'").fetchone()[0] != 1
        assert db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] >= before  # 审计只增不减
    finally:
        db.close()
    assert not [p for p in path.parent.parent.glob(".restore_*")]


def test_encrypted_backup_needs_the_right_key_and_detects_tampering(client, monkeypatch):
    from app import backup
    monkeypatch.setenv("WX_BACKUP_KEY", KEY)
    sup = client("supervisor")
    name = sup.post("/api/backups", json={}).json()["data"]["name"]
    path = backup.backup_dir() / name

    def listed():
        return {b["name"]: b for b in sup.get("/api/backups").json()["data"]["items"]}[name]

    def refuse():
        r = sup.post(f"/api/backups/{name}/restore", json={"confirm": True})
        assert r.status_code == 409 and r.json()["error"]["code"] == "BACKUP_CHECKSUM_MISMATCH"
        return r.json()["error"]["message"]

    monkeypatch.delenv("WX_BACKUP_KEY")
    assert listed()["verified"] is False and "加密" in refuse()
    monkeypatch.setenv("WX_BACKUP_KEY", "Another-pass-0002")
    assert listed()["verified"] is False and "加密" in refuse()
    monkeypatch.setenv("WX_BACKUP_KEY", KEY)
    assert listed()["verified"] is True
    blob = bytearray(path.read_bytes())
    blob[100] ^= 1  # 改一个字节，并把旁边的校验文件一起换掉
    path.write_bytes(bytes(blob))
    path.with_name(name + ".sha256").write_text(f"{hashlib.sha256(bytes(blob)).hexdigest()}  {name}\n", encoding="utf-8")
    assert listed()["verified"] is False and "加密" in refuse()
    assert sup.get("/api/daily").status_code == 200  # 拒绝恢复后会话与数据都没动


def test_short_backup_key_fails_loudly_and_plain_backups_still_restore(client, monkeypatch):
    from app import backup, settings
    sup = client("supervisor")
    plain = sup.post("/api/backups", json={}).json()["data"]
    assert plain["encrypted"] is False and plain["verified"] is True
    monkeypatch.setenv("WX_BACKUP_KEY", "short")
    with pytest.raises(ValueError):
        backup.create_backup("manual")
    item = {i["key"]: i for i in sup.get("/api/selfcheck").json()["data"]["items"]}["backup_dir"]
    assert item["ok"] is False and "WX_BACKUP_KEY" in item["message"]
    assert any("WX_BACKUP_KEY" in p for p in settings.exposure_problems("127.0.0.1"))
    monkeypatch.setenv("WX_BACKUP_KEY", KEY)  # 之后才开启加密：以前的明文备份仍可恢复
    assert sup.post(f"/api/backups/{plain['name']}/restore", json={"confirm": True}).status_code == 200


def test_prune_is_audited_outside_requests(client, monkeypatch):
    from app import backup
    client()
    monkeypatch.setattr(backup, "_pruned", ["wx_report_20260101_000000_scheduled.db", "wx_report_20260101_003000_scheduled.db"])
    backup.flush_pruned()
    db = _db()
    try:
        row = db.execute("SELECT summary FROM audit_log WHERE action='backup_prune'").fetchone()
        assert "2 份" in row[0] and backup._pruned == []
    finally:
        db.close()


# ---------------- 「哪几天没报」按话里的时间范围回答 ----------------
def test_missing_days_question_respects_the_period(client):
    sup = client("supervisor")

    def ask(q):
        return sup.post("/api/chat", json={"message": q, "conversation_id": None}).json()["data"]

    nov = ask("B线上个月哪几天没报")
    assert nov["outcome"] == "answered" and "2026-11-01 至 2026-11-30" in nov["reply"]
    assert "有 1 个应报日还没有日报" in nov["reply"] and "2026-07" not in nov["reply"] and "2026-09" not in nov["reply"]
    whole = ask("B线哪几天没报")
    assert "2026-07" in whole["reply"] or "2026-09" in whole["reply"]  # 没说时间：仍按整个数据期
    a_nov = ask("A线11月有没有缺报")
    assert "没有缺报" in a_nov["reply"]
    plain = ask("哪一条线还有日报没通过审核？")
    assert "目前有" in plain["reply"] and "还没通过审核" in plain["reply"]
    week = ask("上周哪几天没交日报")  # 「没交」与「没报」同样先答缺报
    assert week["outcome"] == "answered" and "没有缺报" in week["reply"] and "2026-11-23 至 2026-11-29" in week["reply"]


def test_return_by_date_and_average_question(client):
    """按日期和产线说「退回…日报，理由…」要走退回预览；问是不是简单平均要按现行口径回答，不引用停用版本。"""
    a = client("line_a")
    d = a.post("/api/chat", json={"message": "补报 12 月 2 日，计划 100 件、完工 90 件、检验 86 件、合格 80 件", "conversation_id": None}).json()["data"]
    a.post("/api/chat/confirm", json={"conversation_id": d["conversation_id"], "confirm_token": d["pending_action"]["confirm_token"], "decision": "confirm"})
    sup = client("supervisor")
    for q in ("退回 A 线 12 月 2 日的日报，理由：合格量请再核对", "把 A 线 12 月 2 日的日报退回，合格量不对"):
        r = sup.post("/api/chat", json={"message": q, "conversation_id": None}).json()["data"]
        assert r["intent"] == "daily.review" and r["outcome"] in ("need_confirm", "need_slot"), (q, r["outcome"], r["reply"])
    r = sup.post("/api/chat", json={"message": "计划完成率是不是把各条日报的完成率做简单平均？", "conversation_id": None}).json()["data"]
    assert r["outcome"] == "answered" and "完工总量" in r["reply"]
    assert all(c["version"] == "v2" for c in r["citations"] if c["doc_id"] == "KN-01") and r["citations"]


# ---------------- 恢复不抹掉办理记录与正式版；旧备份归档；第二备份目录 ----------------
def test_restore_keeps_oa_records_and_published(client):
    from helpers import chat_fill_1202, data, items, two_step
    sup, a = client("supervisor"), client("line_a")
    name = data(sup.post("/api/backups"))["name"]  # 备份时：没有 12-02 的日报，没有正式版
    chat_fill_1202(a)
    two_step(sup, "/api/daily/WX-A-20261202/approve")
    pub = two_step(sup, "/api/reports/publish", {"type": "weekly", "period": "2026-11-30", "scope": "ALL"})
    before = [o["oa_id"] for o in items(data(sup.get("/api/oa/records")))]
    assert len(before) == 3
    data(sup.post(f"/api/backups/{name}/restore", json={"confirm": True}))
    sup2, a2 = client("supervisor"), client("line_a")
    assert data(a2.get("/api/daily", params={"date_from": "2026-12-02", "date_to": "2026-12-02"}))["total"] == 0, "日报回到备份时的状态"
    assert [o["oa_id"] for o in items(data(sup2.get("/api/oa/records")))] == before, "办理记录不因恢复而减少"
    got = items(data(sup2.get("/api/reports/published")))
    assert [p["report_no"] for p in got] == ["RPT-W-20261130-ALL-v1"], "已签发正式版不因恢复而消失"
    full = data(sup2.get("/api/reports/published/RPT-W-20261130-ALL-v1"))
    assert json.dumps(full, ensure_ascii=False).count("4965") >= 1, "正式版仍是签发时的数字"
    # 恢复后继续办理：办理编号接着往下排，重新签发得到 v2，v1 原样保留
    chat_fill_1202(a2)
    ids = [o["oa_id"] for o in items(data(sup2.get("/api/oa/records")))]
    assert len(ids) == 4 and len(set(ids)) == 4 and max(ids).endswith("-0004")
    two_step(sup2, "/api/daily/WX-A-20261202/approve")
    r = sup2.post("/api/reports/publish", json={"type": "weekly", "period": "2026-11-30", "scope": "ALL", "confirm": False})
    assert r.json()["error"]["code"] == "PUBLISH_NO_CHANGE", "数据与保留下来的 v1 相同时不重复签发"
    assert [p["report_no"] for p in items(data(sup2.get("/api/reports/published")))] == ["RPT-W-20261130-ALL-v1"]
    assert pub is not None


def test_old_daily_backups_move_to_archive(client, monkeypatch):
    from app import backup
    client("supervisor")
    folder = backup.backup_dir()
    old = ["wx_report_20260101_080000_startup.db", "wx_report_20260101_120000_scheduled.db",
           "wx_report_20260102_090000_scheduled.db", "wx_report_20260103_100000_manual.db"]
    for n in old:
        (folder / n).write_bytes(b"x")
        (folder / (n + ".sha256")).write_text("0  " + n, encoding="utf-8")
    monkeypatch.setenv("BACKUP_KEEP", "1")
    monkeypatch.setenv("BACKUP_KEEP_DAYS", "30")
    backup.create_backup("scheduled")
    arch = backup.archive_dir()
    kept = sorted(p.name for p in arch.iterdir())
    assert kept == ["wx_report_20260101_120000_scheduled.db", "wx_report_20260101_120000_scheduled.db.sha256",
                    "wx_report_20260102_090000_scheduled.db", "wx_report_20260102_090000_scheduled.db.sha256"], kept
    assert not (folder / old[0]).exists(), "同一天里不是最新的那份才清理"
    assert (folder / old[3]).exists(), "手动备份不动"
    assert all(not b["name"].startswith("wx_report_202601") or b["kind"] == "manual" for b in backup.list_backups())
    backup.flush_pruned()
    db = _db()
    try:
        assert "2 份" in db.execute("SELECT summary FROM audit_log WHERE action='backup_archive'").fetchone()[0]
    finally:
        db.close()


def test_backup_is_copied_to_second_dir(client, monkeypatch, tmp_path):
    from app import backup
    from helpers import data
    sup = client("supervisor")
    second = tmp_path / "second" / "copy"
    monkeypatch.setenv("WX_BACKUP_COPY_DIR", str(second))
    name = data(sup.post("/api/backups"))["name"]
    assert (second / name).read_bytes() == (backup.backup_dir() / name).read_bytes()
    assert (second / (name + ".sha256")).is_file() and not list(second.glob("*.part"))
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("WX_BACKUP_COPY_DIR", str(blocker / "sub"))
    name2 = data(sup.post("/api/backups"))["name"]
    assert (backup.backup_dir() / name2).is_file(), "复制失败不影响备份本身"
    assert backup.schedule_status()["copy_error"]
    from app.routers import system
    ok, message = system._backup_item()
    assert ok is False and "第二备份目录" in message
    monkeypatch.setitem(backup._schedule, "copy_error", None)


# ---------------- 备份默认全部保留；页面上可选保留时长 ----------------
def test_backups_kept_by_default_and_page_retention(client, monkeypatch):
    from app import backup
    from helpers import data, err
    monkeypatch.delenv("BACKUP_KEEP", raising=False)
    monkeypatch.delenv("BACKUP_KEEP_DAYS", raising=False)
    sup = client("supervisor")
    folder = backup.backup_dir()
    old = ["wx_report_20260101_080000_startup.db", "wx_report_20260101_120000_scheduled.db",
           "wx_report_20260102_090000_scheduled.db", "wx_report_20260103_100000_manual.db"]
    for n in old:
        (folder / n).write_bytes(b"x")
        (folder / (n + ".sha256")).write_text("0  " + n, encoding="utf-8")
    r = data(sup.get("/api/backups/retention"))
    assert r["source"] == "default" and r["days"] == 0 and r["archived"] == 0, r
    backup.create_backup("scheduled")
    assert all((folder / n).exists() for n in old), "默认全部保留，一份都不动"
    assert not backup.archive_dir().exists()

    err(sup.post("/api/backups/retention", json={"days": 7}), 422, "VALIDATION_ERROR")
    err(client("line_a").get("/api/backups/retention"), 403, "FORBIDDEN_ROLE")
    sup = client("supervisor")
    r = data(sup.post("/api/backups/retention", json={"days": 30}))
    assert r["source"] == "page" and r["days"] == 30, r
    backup.create_backup("scheduled")
    kept = sorted(p.name for p in backup.archive_dir().iterdir() if not p.name.endswith(".sha256"))
    assert kept == ["wx_report_20260101_120000_scheduled.db", "wx_report_20260102_090000_scheduled.db"], kept
    assert not (folder / old[0]).exists() and (folder / old[3]).exists(), "同日其余的清理，手动备份不动"
    assert data(sup.get("/api/backups/retention"))["archived"] == 2

    data(sup.post("/api/backups/retention", json={"days": 0}))
    (folder / old[0]).write_bytes(b"x")
    backup.create_backup("scheduled")
    assert (folder / old[0]).exists(), "改回一直保留后不再清理"
    db = _db()
    try:
        rows = [x[0] for x in db.execute("SELECT summary FROM audit_log WHERE action='backup_retention_set' ORDER BY id")]
    finally:
        db.close()
    assert len(rows) == 2 and "30 天" in rows[0] and "一直保留" in rows[1], rows


# ---------------- 页面上保存模型配置：写进本地 .env，密钥不回显、不进审计 ----------------
def test_model_config_saved_to_env_file_without_leaking_key(client, monkeypatch, tmp_path):
    import os
    from app import llm
    from helpers import data, err
    for k in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_bytes("# 说明\r\nLLM_API_KEY=your_api_key_here\r\nWX_PORT=8000\r\n".encode("utf-8"))
    monkeypatch.setenv("WX_ENV_FILE", str(env))
    monkeypatch.setattr(llm, "probe", lambda: None)
    err(client("line_a").get("/api/system/model-config"), 403, "FORBIDDEN_ROLE")
    sup = client("supervisor")
    v = data(sup.get("/api/system/model-config"))
    assert v["key_set"] is False and "api_key" not in v, v

    secret = "test-key-0123456789abcdef"
    url = "/api/system/model-config"
    err(sup.post(url, json={"base_url": "http://127.0.0.1:9/v1", "model": "demo-model"}), 422, "VALIDATION_ERROR")
    err(sup.post(url, json={"base_url": "http://127.0.0.1:9/&calc", "model": "demo-model", "api_key": secret}), 422, "VALIDATION_ERROR")
    err(sup.post(url, json={"base_url": "http://127.0.0.1:9/v1", "model": "demo-model", "api_key": "bad key%PATH%"}), 422, "VALIDATION_ERROR")
    assert "your_api_key_here" in env.read_text(encoding="utf-8"), "校验不过时不动文件"

    r = sup.post(url, json={"base_url": "http://127.0.0.1:9/v1/", "model": "demo-model", "api_key": secret})
    body = data(r)
    assert body["config"]["key_set"] is True and body["model"]["configured"] is True
    assert secret not in r.text
    assert env.read_bytes().decode("utf-8") == ("# 说明\r\nLLM_API_KEY=" + secret + "\r\nWX_PORT=8000\r\n"
                                                 "LLM_BASE_URL=http://127.0.0.1:9/v1\r\nLLM_MODEL=demo-model\r\n")
    assert os.environ["LLM_API_KEY"] == secret and os.environ["LLM_MODEL"] == "demo-model"

    data(sup.post(url, json={"base_url": "http://127.0.0.1:9/v2", "model": "demo-model"}))
    text = env.read_text(encoding="utf-8")
    assert "LLM_API_KEY=" + secret in text and "LLM_BASE_URL=http://127.0.0.1:9/v2" in text and text.count("LLM_BASE_URL=") == 1
    db = _db()
    try:
        rows = db.execute("SELECT * FROM audit_log WHERE action='model_config_set' ORDER BY id").fetchall()
        everything = json.dumps([list(map(str, x)) for x in db.execute("SELECT * FROM audit_log")], ensure_ascii=False)
    finally:
        db.close()
    assert len(rows) == 2 and secret not in everything


# ---------------- 导出 Excel 与备份下载 ----------------
def _sheet(r):
    import io
    from openpyxl import load_workbook
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    return load_workbook(io.BytesIO(r.content)).active


def _cells(ws):
    return [c.value for row in ws.iter_rows() for c in row if c.value is not None]


def test_exports_follow_page_permissions(client):
    from helpers import chat_fill_1202, data, err, two_step
    a = client("line_a")
    chat_fill_1202(a)
    ws = _sheet(a.get("/api/daily?format=xlsx&date_from=2026-11-30&date_to=2026-12-06"))
    cells = _cells(ws)
    assert "WX-A-20261202" in cells and not any(str(c).startswith("WX-B-") for c in cells), "填报员只导出本线"
    assert ws.freeze_panes and ws.auto_filter.ref
    ws = _sheet(a.get("/api/oa/records?format=xlsx"))
    assert "OA-" in "".join(map(str, _cells(ws)))
    err(a.get("/api/reports/preview?type=weekly&period=2026-11-30&scope=ALL&format=xlsx"), 403, "FORBIDDEN_ROLE")

    sup = client("supervisor")
    ws = _sheet(sup.get("/api/reports/preview?type=weekly&period=2026-11-30&scope=ALL&format=xlsx"))
    cells = _cells(ws)
    assert any("预览，未签发" in str(c) for c in cells) and "分线明细" in cells
    p = data(sup.get("/api/reports/preview?type=weekly&period=2026-11-30&scope=ALL"))
    assert p["mes"]["planned_qty"] in cells and p["mes"]["plan_completion_rate"]["text"] in cells, "导出的数字与页面一致"
    ws = _sheet(sup.get("/api/daily?format=xlsx"))
    assert sum(1 for c in _cells(ws) if str(c).startswith("WX-")) >= 260, "导出不分页"
    done = two_step(sup, "/api/reports/publish", {"type": "weekly", "period": "2026-11-30", "scope": "ALL"})
    no = (done.get("published") or done)["report_no"]

    m = client("manager")
    ws = _sheet(m.get(f"/api/reports/published/{no}?format=xlsx"))
    cells = _cells(ws)
    assert any("正式版 v1" in str(c) and no in str(c) for c in cells)
    assert not any("纳入的日报" in str(c) for c in cells), "管理人员导出的也是去掉日报明细的版本"
    err(m.get("/api/daily?format=xlsx"), 403, "FORBIDDEN_ROLE")
    db = _db()
    try:
        acts = [x[0] for x in db.execute("SELECT action FROM audit_log WHERE action LIKE '%export'")]
    finally:
        db.close()
    assert acts.count("daily_export") == 2 and acts.count("report_export") == 2 and acts.count("oa_export") == 1, acts


def test_export_text_is_never_a_formula():
    import io
    from types import SimpleNamespace
    from openpyxl import load_workbook
    from app import xlsx_export
    item = {"report_id": "WX-A-20261202", "date": "2026-12-02", "line_id": "A", "planned_qty": 1234567, "status": "approved",
            "note": "=1+1", "return_reason": "@cmd"}
    ws = load_workbook(io.BytesIO(xlsx_export.dailies(SimpleNamespace(name="测试"), [item], {}))).active
    hit = [c for row in ws.iter_rows() for c in row if c.value in ("=1+1", "@cmd")]
    assert len(hit) == 2 and all(c.data_type == "s" for c in hit)
    num = [c for row in ws.iter_rows() for c in row if c.value == 1234567][0]
    assert num.number_format == "#,##0"


def test_backup_download(client):
    from app import backup
    from helpers import err
    sup = client("supervisor")
    name = backup.create_backup("manual")["name"]
    r = sup.get(f"/api/backups/{name}/download")
    assert r.status_code == 200 and r.content == (backup.backup_dir() / name).read_bytes()
    err(sup.get("/api/backups/wx_report_20000101_000000_manual.db/download"), 404, "NOT_FOUND")
    err(sup.get("/api/backups/..%2Fwx_report.db/download"), 404, "NOT_FOUND")
    err(client("manager").get(f"/api/backups/{name}/download"), 403, "FORBIDDEN_ROLE")

