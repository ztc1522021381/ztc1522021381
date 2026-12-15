"""账号与统一登录、对内网开放的条件、增量导入、统计截止日可延。口令均为测试用的假值。"""
import shutil
import sqlite3
from datetime import datetime

import openpyxl
import pytest
from starlette.testclient import TestClient

from conftest import BASE_URL

PW = "Test-pass-01"
PW2 = "Next-pass-02"


def _db(monkeypatch=None):
    from app import core
    return core.connect()


def _add(username, role, line=None, password=PW, must_change=False, name=None):
    from app import users
    db = _db()
    try:
        users.create(db, username, name or username, role, line, password)
        if password and not must_change:
            users.set_password(db, username, password, must_change=False)
    finally:
        db.close()


def _client():
    from app.main import app
    return TestClient(app, base_url=BASE_URL)


@pytest.fixture
def account(client, monkeypatch):
    monkeypatch.setenv("WX_AUTH_MODE", "account")
    return client


def _login(c, username, password=PW):
    return c.post("/api/auth/login", json={"username": username, "password": password})


# ---------------- 账号口令 ----------------
def test_account_login_roles_and_line_scope(account):
    _add("zhang.san", "filler", "A", name="张三")
    _add("li.si", "supervisor", name="李四")
    c = _client()
    assert c.get("/api/auth/identities").json()["data"] == {"items": [], "auth_mode": "account"}
    assert c.post("/api/auth/login", json={"identity_id": "supervisor"}).status_code == 422  # 模拟身份不再可用
    r = _login(c, "Zhang.San")
    assert r.status_code == 200 and r.json()["data"]["identity"] == {
        "identity_id": "zhang.san", "role": "filler", "line_id": "A", "name": "张三", "must_change": False}
    assert c.get("/api/auth/me").json()["data"]["auth_mode"] == "account"
    assert c.get("/api/daily", params={"line": "B"}).json()["error"]["code"] == "FORBIDDEN_LINE"
    assert c.get("/api/audit").json()["error"]["code"] == "FORBIDDEN_ROLE"
    s = _client()
    assert _login(s, "li.si").status_code == 200
    rows = s.get("/api/audit", params={"action": "login"}).json()["data"]["items"]
    assert {r["identity_id"] for r in rows} >= {"zhang.san", "li.si"}  # 审计记到具体的人


def test_wrong_password_is_audited_and_locks_after_five(account):
    _add("wang.wu", "manager")
    c = _client()
    for _ in range(5):
        r = _login(c, "wang.wu", "Wrong-pass-9")
        assert r.status_code == 401 and r.json()["error"]["message"] == "账号或口令不正确。"
    assert _login(c, "nobody", "Wrong-pass-9").json()["error"]["message"] == "账号或口令不正确。"  # 不泄露账号是否存在
    r = _login(c, "wang.wu")  # 口令对了也进不去：已锁定
    assert r.status_code == 401 and "锁定" in r.json()["error"]["message"]
    db = _db()
    try:
        assert db.execute("SELECT COUNT(*) FROM audit_log WHERE action='login_failed' AND object_id='wang.wu'").fetchone()[0] == 6
        assert "Wrong-pass-9" not in " ".join(str(x) for row in db.execute("SELECT * FROM audit_log") for x in row)
        assert PW not in db.execute("SELECT pw_hash FROM users WHERE username='wang.wu'").fetchone()[0]
    finally:
        db.close()
    from app import users
    assert users.main(["unlock", "wang.wu"]) == 0
    assert _login(c, "wang.wu").status_code == 200


def test_first_login_must_change_password(account):
    _add("zhao.liu", "supervisor", must_change=True)
    c = _client()
    assert _login(c, "zhao.liu").json()["data"]["identity"]["must_change"] is True
    assert c.get("/api/daily").json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    bad = c.post("/api/auth/password", json={"old_password": "Wrong-pass-9", "new_password": PW2})
    assert bad.status_code == 422 and bad.json()["error"]["details"]["fields"][0]["field"] == "old_password"
    for weak in ("short1a", "onlyletters", "12345678", "zhao.liu", PW):
        r = c.post("/api/auth/password", json={"old_password": PW, "new_password": weak})
        assert r.status_code == 422, weak
    other = _client()
    assert _login(other, "zhao.liu").status_code == 200
    assert c.post("/api/auth/password", json={"old_password": PW, "new_password": PW2}).json()["data"] == {"changed": True}
    assert c.get("/api/daily").status_code == 200
    assert other.get("/api/auth/me").status_code == 401  # 其他设备上的登录失效
    assert _login(_client(), "zhao.liu").status_code == 401 and _login(_client(), "zhao.liu", PW2).status_code == 200


def test_disabled_account_loses_session_at_once(account, capsys):
    from app import users
    assert users.main(["add", "sun.qi", "--name", "孙七", "--role", "filler", "--line", "B"]) == 0
    initial = capsys.readouterr().out.split("一次性初始口令：")[1].split()[0]
    assert users.main(["add", "sun.qi", "--name", "重复", "--role", "manager"]) == 2
    assert users.main(["add", "bad", "--name", "无产线", "--role", "filler"]) == 2
    assert users.main(["add", "supervisor", "--name", "同名", "--role", "supervisor"]) == 2
    c = _client()
    assert _login(c, "sun.qi", initial).json()["data"]["identity"]["must_change"] is True
    assert users.main(["disable", "sun.qi"]) == 0
    assert c.get("/api/auth/me").status_code == 401
    assert _login(_client(), "sun.qi", initial).status_code == 401
    assert users.main(["list"]) == 0 and "停用" in capsys.readouterr().out
    assert users.main(["passwd", "nobody"]) == 2


def test_demo_session_is_not_valid_in_account_mode(client, monkeypatch):
    c = client("supervisor")
    assert c.get("/api/auth/me").status_code == 200
    monkeypatch.setenv("WX_AUTH_MODE", "account")
    assert c.get("/api/auth/me").status_code == 401
    monkeypatch.setenv("WX_AUTH_MODE", "typo")  # 写错不会退回免口令
    from app import settings
    assert settings.auth_mode() == "account"


# ---------------- 统一登录 ----------------
def test_sso_header_from_trusted_gateway_only(client, monkeypatch):
    monkeypatch.setenv("WX_AUTH_MODE", "sso")
    monkeypatch.setenv("WX_SSO_TRUSTED_PROXIES", "testclient")
    from app import users
    assert users.main(["add", "qian.ba@wanxin.example", "--name", "钱八", "--role", "manager", "--no-password"]) == 0
    c = _client()
    r = c.post("/api/auth/login", json={}, headers={"X-Remote-User": "Qian.Ba@wanxin.example"})
    assert r.status_code == 200 and r.json()["data"]["identity"]["name"] == "钱八"
    assert r.json()["data"]["identity"]["must_change"] is False
    assert c.get("/api/reports/published").status_code == 200
    _add("zhou.jiu", "supervisor", must_change=True)  # 有本地口令且待改口令的账号，经统一登录进来不受“先改口令”限制
    s = _client()
    assert s.post("/api/auth/login", json={}, headers={"X-Remote-User": "zhou.jiu"}).status_code == 200
    assert s.get("/api/audit").status_code == 200
    assert c.post("/api/auth/password", json={"old_password": "x", "new_password": PW}).status_code == 409
    assert _client().post("/api/auth/login", json={}, headers={"X-Remote-User": "stranger"}).status_code == 401
    assert _client().post("/api/auth/login", json={}).status_code == 401
    monkeypatch.setenv("WX_SSO_TRUSTED_PROXIES", "10.0.0.5")  # 不是从网关来的请求，头部不可信
    assert _client().post("/api/auth/login", json={}, headers={"X-Remote-User": "qian.ba@wanxin.example"}).status_code == 401
    monkeypatch.setenv("WX_AUTH_MODE", "account")  # 没有本地口令的账号不能用口令登录
    assert _login(_client(), "qian.ba@wanxin.example", "").status_code == 422
    assert _login(_client(), "qian.ba@wanxin.example", PW).status_code == 401


# ---------------- 对内网开放 ----------------
def test_exposure_rules(monkeypatch, tmp_path):
    from app import settings
    for k in ("WX_AUTH_MODE", "WX_TLS_CERT", "WX_TLS_KEY", "WX_ALLOW_HTTP", "WX_ALLOWED_HOSTS"):
        monkeypatch.delenv(k, raising=False)
    assert settings.exposure_problems("127.0.0.1") == []
    assert len(settings.exposure_problems("0.0.0.0")) == 2  # 模拟身份、没登记访问地址
    monkeypatch.setenv("WX_AUTH_MODE", "account")
    monkeypatch.setenv("WX_ALLOWED_HOSTS", "192.168.1.20, Report.Wanxin.Local")
    assert any("HTTPS" in p for p in settings.exposure_problems("0.0.0.0"))
    monkeypatch.setenv("WX_ALLOW_HTTP", "1")
    assert settings.exposure_problems("0.0.0.0") == []
    monkeypatch.delenv("WX_ALLOW_HTTP")
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    monkeypatch.setenv("WX_TLS_CERT", str(cert))
    monkeypatch.setenv("WX_TLS_KEY", str(key))
    assert len(settings.exposure_problems("0.0.0.0")) == 2  # 两个文件都不存在
    cert.write_text("x")
    key.write_text("x")
    assert settings.exposure_problems("0.0.0.0") == [] and settings.cookie_secure() is True
    monkeypatch.setenv("WX_AUTH_MODE", "sso")
    monkeypatch.delenv("WX_TLS_CERT")
    assert settings.exposure_problems("192.168.1.20") == []
    from app import serve
    monkeypatch.setenv("WX_AUTH_MODE", "demo")
    monkeypatch.setenv("WX_HOST", "0.0.0.0")
    assert serve.main([]) == 2 and serve.main(["--check"]) == 2  # 拒绝启动


def test_allowed_hosts_and_secure_cookie(client, monkeypatch):
    c = client()
    lan = {"host": "192.168.1.20:8000"}
    assert c.get("/api/health", headers=lan).json()["error"]["code"] == "HOST_NOT_ALLOWED"
    monkeypatch.setenv("WX_ALLOWED_HOSTS", "192.168.1.20,report.wanxin.local")
    assert c.get("/api/health", headers=lan).json()["data"]["auth_mode"] == "demo"
    assert c.get("/api/health", headers={"host": "report.wanxin.local"}).status_code == 200
    assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 403
    ok = c.post("/api/auth/login", json={"identity_id": "manager"},
                headers={"host": "report.wanxin.local", "origin": "https://report.wanxin.local"})
    assert ok.status_code == 200 and "secure" not in ok.headers["set-cookie"].lower()
    bad = c.post("/api/auth/logout", json={}, headers={"host": "report.wanxin.local", "origin": "https://evil.example"})
    assert bad.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"
    monkeypatch.setenv("WX_COOKIE_SECURE", "1")
    again = c.post("/api/auth/login", json={"identity_id": "manager"})
    assert "secure" in again.headers["set-cookie"].lower()


def test_listen_item_with_account_and_tls(monkeypatch):
    from app.routers.system import _listen_item
    for k in ("WX_AUTH_MODE", "WX_TLS_CERT", "WX_TLS_KEY", "WX_ALLOW_HTTP"):
        monkeypatch.delenv(k, raising=False)
    assert _listen_item([], "127.0.0.1")[0] is True
    assert _listen_item([], "0.0.0.0")[0] is False
    monkeypatch.setenv("WX_AUTH_MODE", "account")
    ok, msg = _listen_item([], "0.0.0.0")
    assert ok is False and "HTTPS" in msg
    monkeypatch.setenv("WX_TLS_CERT", "c.pem")
    monkeypatch.setenv("WX_TLS_KEY", "k.pem")
    ok, msg = _listen_item(["--host", "127.0.0.1"], "0.0.0.0")
    assert ok is True and "已启用 HTTPS" in msg


# ---------------- 增量导入 ----------------
def _raw_with_new_rows(tmp_path, monkeypatch):
    from app import settings
    raw = tmp_path / "raw"
    shutil.copytree(str(settings.raw_dir()), str(raw))
    mes = raw / "01_产线日报与日历" / "产线日报与应报日历.xlsx"
    wb = openpyxl.load_workbook(str(mes))
    day7, day8 = datetime(2026, 12, 7), datetime(2026, 12, 8)
    for d in (day7, day8):
        for line in ("A", "B"):
            wb["应报日历"].append([d, line, True])
    ws = wb["产线日报"]
    ws.append(["WX-A-20261207", day7, "A线", 700, 690, 688, 680, "增量", "已审核"])
    ws.append(["WX-B-20261207", "2026/12/07", "B", 800, 810, 805, 801, "", "待审核"])
    ws.append(["WX-A-20261208", day8, "A", 710, None, 700, 690, "缺完工数", "approved"])
    ws.append(["WX-B-20261201", datetime(2026, 12, 1), "B", 1, 2, 3, 4, "原件里改了数", "approved"])  # 系统里已有
    wb.save(str(mes))
    erp = raw / "05_ERP工单与交期" / "ERP工单计划.xlsx"
    wb = openpyxl.load_workbook(str(erp))
    ws = wb["工单计划"]
    for row in ws.iter_rows(min_row=2):
        if row[0].value == "ERP-WX-0060":
            row[4].value = "cancelled"
    ws.append(["ERP-WX-0100", "A", day8, 500, "active"])
    wb.save(str(erp))
    monkeypatch.setenv("WX_RAW_DIR", str(raw))


def test_incremental_import_preview_then_apply(client, tmp_path, monkeypatch):
    sup = client("supervisor")
    assert client("manager").post("/api/data/import-incremental", json={}).status_code == 403
    same = sup.post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
    assert same["changes"] == 0 and same["applied"] is False  # 原件没变：什么都不做
    _raw_with_new_rows(tmp_path, monkeypatch)
    db = _db()
    before = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("daily_reports", "calendar", "erp_orders", "mes_raw", "import_batches")}
    old_b = dict(db.execute("SELECT * FROM daily_reports WHERE report_id='WX-B-20261201'").fetchone())
    pre = sup.post("/api/data/import-incremental", json={}).json()["data"]
    assert pre["applied"] is False and pre["changes"] == 4 + 3 + 1 + 1
    assert [i["report_id"] for i in pre["mes"]["inserted"]] == ["WX-A-20261207", "WX-B-20261207", "WX-A-20261208"]
    assert pre["mes"]["existing_kept"] == [{"file_row": pre["mes"]["existing_kept"][0]["file_row"],
                                           "report_id": "WX-B-20261201", "date": "2026-12-01", "line_id": "B", "differs": True}]
    assert pre["mes"]["pending_review"][0]["reasons"] == ["必填项空缺"]
    assert pre["erp"] == {"new": ["ERP-WX-0100"], "updated": ["ERP-WX-0060"]}
    assert pre["beyond_cutoff"] == 3 and pre["max_date"] == "2026-12-08" and "WX_CUTOFF" in pre["hint"]
    assert {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before} == before  # 预览不写库
    done = sup.post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
    assert done["applied"] is True
    after = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}
    assert after == {"daily_reports": before["daily_reports"] + 3, "calendar": before["calendar"] + 4,
                     "erp_orders": before["erp_orders"] + 1, "mes_raw": before["mes_raw"] + 3,
                     "import_batches": before["import_batches"] + 1}
    rows = {r["report_id"]: dict(r) for r in db.execute("SELECT * FROM daily_reports WHERE date>='2026-12-07'")}
    assert (rows["WX-A-20261207"]["status"], rows["WX-A-20261207"]["completed_qty"]) == ("approved", 690)
    assert (rows["WX-B-20261207"]["status"], rows["WX-B-20261207"]["line_id"]) == ("submitted", "B")
    assert rows["WX-A-20261208"]["review_flag"] == "pending_review"
    assert dict(db.execute("SELECT * FROM daily_reports WHERE report_id='WX-B-20261201'").fetchone()) == old_b  # 不覆盖
    assert db.execute("SELECT status FROM erp_orders WHERE order_id='ERP-WX-0060'").fetchone()[0] == "cancelled"
    assert db.execute("SELECT summary FROM audit_log WHERE action='data_import' ORDER BY id DESC").fetchone()[0].startswith("增量导入：日报 3 条")
    db.close()
    again = sup.post("/api/data/import-incremental", json={"confirm": True}).json()["data"]
    assert again["changes"] == 0 and again["mes"]["existing_kept"][0]["differs"] is True  # 重复执行不会重复导入
    rep = sup.get("/api/data/cleaning-report").json()["data"]
    assert rep["mes"]["raw_rows"] == 272 and len(rep["incremental"]) == 1 and rep["incremental"][0]["type"] == "incremental"
    week = sup.get("/api/reports/preview", params={"type": "weekly", "period": "2026-12-06"}).json()["data"]
    assert week["cutoff_date"] == "2026-12-06"  # 截止日没延之前，新数据不进报表


def test_incremental_import_unreadable_file_changes_nothing(client, tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    (raw / "01_产线日报与日历").mkdir(parents=True)
    monkeypatch.setenv("WX_RAW_DIR", str(raw))
    r = client("supervisor").post("/api/data/import-incremental", json={"confirm": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"


def test_cutoff_can_only_move_later(monkeypatch):
    from app import settings
    for value, expect in (("2026-12-13", "2026-12-13"), ("2026-11-30", "2026-12-06"), ("12/13", "2026-12-06"), ("", "2026-12-06")):
        monkeypatch.setenv("WX_CUTOFF", value)
        assert settings._cutoff() == expect
