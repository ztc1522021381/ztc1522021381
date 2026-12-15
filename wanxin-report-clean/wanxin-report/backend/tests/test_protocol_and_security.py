"""会话、二次确认、日报表单、审计失败阻断、白名单、限流、备份恢复。"""
from helpers import ENVELOPE_KEYS, daily_obj, data, err, items, two_step

FULL = {"date": "2026-12-02", "planned_qty": 100, "completed_qty": 90, "inspected_qty": 86, "qualified_qty": 80,
        "note": ""}


def _rules(d):
    return {v["rule"] for v in d["violations"]}


def test_auth_required_and_envelope(client):
    c = client()
    for path in ("/api/auth/me", "/api/daily", "/api/selfcheck", "/api/kb/docs", "/api/tools", "/api/traces"):
        e = err(c.get(path), 401, "AUTH_REQUIRED")
        assert e["next_step"]
    err(c.post("/api/chat", json={"message": "你好", "conversation_id": None}), 401, "AUTH_REQUIRED")
    r = c.get("/api/health")
    body = r.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["request_id"].startswith("req_") and body["trace_id"].startswith("tr_")
    ids = items(data(c.get("/api/auth/identities")))
    assert [i["identity_id"] for i in ids] == ["line_a", "line_b", "supervisor", "manager"]


def test_login_cookie_and_unknown_identity(client):
    c = client()
    err(c.post("/api/auth/login", json={"identity_id": "admin"}), 422, "VALIDATION_ERROR")
    r = c.post("/api/auth/login", json={"identity_id": "line_a"})
    sc = r.headers["set-cookie"]
    assert sc.startswith("wx_session=")
    low = sc.lower()
    assert "httponly" in low and "samesite=lax" in low and "path=/" in low and "max-age=28800" in low
    token = sc.split(";")[0].split("=", 1)[1]
    assert len(token) >= 43
    assert token not in r.text
    sup = client("supervisor")
    assert data(sup.get("/api/audit", params={"action": "login_failed"}))["total"] >= 1
    assert data(sup.get("/api/audit", params={"action": "login", "identity_id": "line_a"}))["total"] >= 1


def test_identity_only_from_session(client):
    a = client("line_a")
    d = data(a.get("/api/auth/me", params={"identity_id": "supervisor", "role": "supervisor"},
                   headers={"X-Identity-Id": "supervisor", "X-Role": "supervisor"}))
    me = d.get("identity", d)
    assert me["identity_id"] == "line_a" and me["role"] == "filler" and me["line_id"] == "A"
    err(a.get("/api/daily", params={"line": "B", "identity_id": "supervisor", "role": "supervisor"}),
        403, "FORBIDDEN_LINE")
    err(a.get("/api/audit", params={"identity_id": "supervisor"}, headers={"X-Identity-Id": "supervisor"}),
        403, "FORBIDDEN_ROLE")
    d2 = data(a.post("/api/daily/draft", json={**FULL, "line_id": "B", "identity_id": "line_b"}))
    assert d2["report"]["line_id"] == "A" and d2["report"]["report_id"] == "WX-A-20261202"
    assert d2["report"]["created_by"] == "line_a"


def test_logout(client):
    a = client("line_a")
    data(a.post("/api/auth/logout"))
    err(a.get("/api/auth/me"), 401, "AUTH_REQUIRED")


def test_draft_validation(client):
    a = client("line_a")
    d = data(a.post("/api/daily/draft", json={**FULL, "inspected_qty": None}))
    assert d["can_submit"] is False and d["missing_fields"] == ["inspected_qty"]
    assert d["report"]["status"] == "draft" and d["report"]["report_id"] == "WX-A-20261202"
    err(a.post("/api/daily/WX-A-20261202/submit", json={"confirm": False}), 422, "VALIDATION_ERROR")
    d = data(a.post("/api/daily/draft", json={**FULL, "inspected_qty": 70}))
    assert d["can_submit"] is False and "qualified_le_inspected" in _rules(d)
    d = data(a.post("/api/daily/draft", json={**FULL, "inspected_qty": 95}))
    assert "inspected_le_completed" in _rules(d)
    r = a.post("/api/daily/draft", json={**FULL, "planned_qty": -1})
    if r.status_code == 200:
        assert "non_negative_int" in _rules(r.json()["data"])
    else:
        err(r, 422, "VALIDATION_ERROR")
    # 允许完工量 > 计划量；同线同日重复保存为更新
    d = data(a.put("/api/daily/WX-A-20261202", json={"planned_qty": 80, "completed_qty": 90, "inspected_qty": 86,
                                                    "qualified_qty": 80, "note": "超产"}))
    assert d["can_submit"] is True and d["violations"] == [] and d["missing_fields"] == []
    assert d["report"]["plan_completion_rate"]["text"] == "112.50%"
    d = data(a.post("/api/daily/draft", json=FULL))
    assert d["can_submit"] is True and d["report"]["planned_qty"] == 100
    # 主管看不到他人草稿，周报仍计为未报
    sup = client("supervisor")
    assert data(sup.get("/api/daily", params={"line": "A", "date_from": "2026-12-02", "date_to": "2026-12-02"}))["total"] == 0
    assert data(a.get("/api/daily", params={"date_from": "2026-12-02", "date_to": "2026-12-02"}))["total"] == 1
    cal = data(a.get("/api/daily/calendar", params={"date_from": "2026-11-30", "date_to": "2026-12-06"}))
    s = cal["summary"]
    assert (s["required"], s["approved"], s["missing"], s["not_approved"]) == (5, 3, 1, 1)
    # 已有非草稿记录时新建
    err(a.post("/api/daily/draft", json={**FULL, "date": "2026-12-03"}), 409, "DUPLICATE_ACTION")
    err(sup.post("/api/daily/draft", json=FULL), 403, "FORBIDDEN_ROLE")


def _rejected_date(a, date, rule):
    r = a.post("/api/daily/draft", json={**FULL, "date": date})
    if r.status_code == 200:
        d = r.json()["data"]
        assert d["can_submit"] is False and rule in _rules(d)
        rid = (d.get("report") or {}).get("report_id") or ("WX-A-" + date.replace("-", ""))
        r2 = a.post(f"/api/daily/{rid}/submit", json={"confirm": False})
        assert r2.status_code in (404, 422), r2.text
        assert r2.json()["ok"] is False
    else:
        e = err(r, 422, "VALIDATION_ERROR")
        assert rule in {f["rule"] for f in e["details"]["fields"]}


def test_date_rules(client):
    a = client("line_a")
    cal = data(a.get("/api/daily/calendar", params={"date_from": "2026-11-01", "date_to": "2026-12-06"}))
    off = [i["date"] for i in cal["items"] if not i["required"]]
    assert off, "日历中应有非应报日"
    _rejected_date(a, off[-1], "not_required_day")
    _rejected_date(a, "2026-12-07", "after_cutoff")
    _rejected_date(a, "2026-05-29", "before_data_start")


def test_confirm_protocol(client):
    a, sup = client("line_a"), client("supervisor")
    data(a.post("/api/daily/draft", json=FULL))
    path = "/api/daily/WX-A-20261202/submit"
    err(a.post(path, json={"confirm": True}), 400, "CONFIRM_REQUIRED")
    err(a.post(path, json={"confirm": True, "confirm_token": "not-a-token"}), 400, "CONFIRM_TOKEN_INVALID")
    d1 = data(a.post(path, json={"confirm": False}))
    assert d1["preview"] and d1["confirm_token"]
    assert daily_obj(data(a.get("/api/daily/WX-A-20261202")))["status"] == "draft"
    # 切换身份（再次登录）后旧令牌作废
    data(a.post("/api/auth/login", json={"identity_id": "line_a"}))
    err(a.post(path, json={"confirm": True, "confirm_token": d1["confirm_token"]}), 400, "CONFIRM_TOKEN_INVALID")
    assert daily_obj(data(a.get("/api/daily/WX-A-20261202")))["status"] == "draft"
    assert data(sup.get("/api/audit", params={"action": "switch_identity"}))["total"] >= 1
    res = two_step(a, path)
    assert res["report"]["status"] == "submitted" and res["oa_record"]["action"] == "submit"
    assert res["trace"]["trace_id"].startswith("tr_")
    # 令牌绑定对象且一次性
    t = data(sup.post("/api/daily/WX-A-20261203/approve", json={"confirm": False}))["confirm_token"]
    err(sup.post("/api/daily/WX-B-20261124/approve", json={"confirm": True, "confirm_token": t}),
        400, "CONFIRM_TOKEN_INVALID")
    data(sup.post("/api/daily/WX-A-20261203/approve", json={"confirm": True, "confirm_token": t}))
    r = sup.post("/api/daily/WX-A-20261203/approve", json={"confirm": True, "confirm_token": t})
    assert r.status_code in (400, 409)
    assert r.json()["error"]["code"] in ("CONFIRM_TOKEN_INVALID", "DUPLICATE_ACTION")
    assert daily_obj(data(sup.get("/api/daily/WX-B-20261124")))["status"] == "submitted"


def test_old_session_revoked_on_switch(client):
    c = client("line_a")
    old = c.cookies.get("wx_session")
    data(c.post("/api/auth/login", json={"identity_id": "supervisor"}))
    me = data(c.get("/api/auth/me"))
    assert me.get("identity", me)["identity_id"] == "supervisor"
    other = client()
    other.cookies.set("wx_session", old)
    err(other.get("/api/auth/me"), 401, "AUTH_REQUIRED")


def test_return_revise_resubmit(client):
    a, sup = client("line_a"), client("supervisor")
    rid = "WX-A-20261203"
    path = f"/api/daily/{rid}"
    err(sup.post(path + "/return", json={"confirm": False}), 422, "VALIDATION_ERROR")
    err(sup.post(path + "/return", json={"confirm": False, "reason": "错"}), 422, "VALIDATION_ERROR")
    err(a.put(path, json={"planned_qty": 1, "completed_qty": 1, "inspected_qty": 1, "qualified_qty": 1}),
        409, "INVALID_STATE")
    res = two_step(sup, path + "/return", {"reason": "合格量与检验记录不一致"})
    assert res["report"]["status"] == "returned" and res["report"]["return_reason"] == "合格量与检验记录不一致"
    assert res["oa_record"]["reason"] == "合格量与检验记录不一致"
    cur = daily_obj(data(a.get(path)))
    assert cur["status"] == "returned" and cur["return_reason"] == "合格量与检验记录不一致" and cur["revision"] == 1
    upd = data(a.put(path, json={"planned_qty": cur["planned_qty"], "completed_qty": cur["completed_qty"],
                                 "inspected_qty": cur["inspected_qty"], "qualified_qty": cur["qualified_qty"] - 1,
                                 "note": "已核对检验记录"}))
    assert upd["report"]["status"] == "returned" and upd["can_submit"] is True
    err(a.post(path + "/submit", json={"confirm": False}), 409, "INVALID_STATE")
    res2 = two_step(a, path + "/resubmit")
    assert res2["report"]["report_id"] == rid and res2["report"]["status"] == "submitted"
    assert res2["report"]["revision"] == 2
    assert res2["report"]["qualified_qty"] == cur["qualified_qty"] - 1
    acts = [r["action"] for r in items(data(a.get("/api/oa/records", params={"object_id": rid})))]
    assert sorted(acts) == ["resubmit", "return"]
    # 填报员看不到他线记录
    recs_b = items(data(client("line_b").get("/api/oa/records")))
    assert all(r["object_id"].startswith("WX-B-") for r in recs_b)
    final = two_step(sup, path + "/approve")
    assert final["report"]["status"] == "approved"
    err(a.put(path, json={"planned_qty": 1, "completed_qty": 1, "inspected_qty": 1, "qualified_qty": 1}),
        409, "INVALID_STATE")


def test_audit_fault_blocks_business(client, monkeypatch):
    a = client("line_a")
    monkeypatch.setenv("WX_FAULT_AUDIT", "1")
    c = client()
    r = c.post("/api/auth/login", json={"identity_id": "supervisor"})
    err(r, 500, "AUDIT_WRITE_FAILED")
    assert "set-cookie" not in {k.lower() for k in r.headers.keys()}
    err(a.post("/api/daily/draft", json=FULL), 500, "AUDIT_WRITE_FAILED")
    r2 = a.post("/api/chat", json={"message": "12 月 2 日计划 100 件、完工 90 件、检验 86 件、合格 80 件",
                                   "conversation_id": None})
    err(r2, 500, "AUDIT_WRITE_FAILED")
    monkeypatch.delenv("WX_FAULT_AUDIT")
    err(c.get("/api/auth/me"), 401, "AUTH_REQUIRED")
    assert data(a.get("/api/daily", params={"date_from": "2026-12-02", "date_to": "2026-12-02"}))["total"] == 0
    sup = client("supervisor")
    t = data(sup.post("/api/daily/WX-A-20261203/approve", json={"confirm": False}))["confirm_token"]
    monkeypatch.setenv("WX_FAULT_AUDIT", "1")
    err(sup.post("/api/daily/WX-A-20261203/approve", json={"confirm": True, "confirm_token": t}),
        500, "AUDIT_WRITE_FAILED")
    monkeypatch.delenv("WX_FAULT_AUDIT")
    assert daily_obj(data(sup.get("/api/daily/WX-A-20261203")))["status"] == "submitted"
    assert items(data(sup.get("/api/oa/records", params={"object_id": "WX-A-20261203", "effective": "all"}))) == []


def test_host_and_origin_whitelist(client):
    c = client()
    err(c.get("/api/health", headers={"Host": "evil.com"}), 403, "HOST_NOT_ALLOWED")
    data(c.get("/api/health", headers={"Host": "localhost:8000"}))
    err(c.post("/api/auth/login", json={"identity_id": "line_a"}, headers={"Origin": "http://evil.com"}),
        403, "ORIGIN_NOT_ALLOWED")
    err(c.post("/api/auth/login", json={"identity_id": "line_a"}, headers={"Origin": "http://127.0.0.1:5173"}),
        403, "ORIGIN_NOT_ALLOWED")
    r = c.post("/api/auth/login", json={"identity_id": "line_a"}, headers={"Origin": "http://127.0.0.1:8000"})
    data(r)
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers.keys()}


def test_input_limits(client):
    a = client("line_a")
    err(a.post("/api/chat", json={"message": "补" * 501, "conversation_id": None}), 413, "INPUT_TOO_LONG")
    err(a.post("/api/chat", json={"message": "x" * 20000, "conversation_id": None}), 413, "INPUT_TOO_LONG")
    r = a.post("/api/daily/draft", json={**FULL, "note": "备" * 201})
    assert r.status_code in (413, 422) and r.json()["ok"] is False


def test_chat_rate_limit(client):
    a = client("line_a")
    for _ in range(20):
        assert a.post("/api/chat", json={"message": "帮助", "conversation_id": None}).status_code == 200
    e = err(a.post("/api/chat", json={"message": "帮助", "conversation_id": None}), 429, "RATE_LIMITED")
    assert e["details"]["retry_after_s"] >= 1
    # 按会话限流：其他会话不受影响
    assert client("line_b").post("/api/chat", json={"message": "帮助", "conversation_id": None}).status_code == 200


def test_audit_query_and_export(client):
    sup = client("supervisor")
    client("line_a").get("/api/daily", params={"line": "B"})
    lst = data(sup.get("/api/audit", params={"page_size": 5}))
    assert lst["page"] == 1 and lst["page_size"] == 5 and len(lst["items"]) <= 5
    row = lst["items"][0]
    for k in ("id", "ts", "request_id", "trace_id", "identity_id", "role", "line_id", "action", "object_type",
              "object_id", "result", "code", "summary", "client_ip"):
        assert k in row
    assert row["ts"].endswith("+08:00")
    assert data(sup.get("/api/audit", params={"action": "data_import"}))["total"] >= 1
    r = sup.get("/api/audit/export", params={"action": "access_denied"})
    assert r.status_code == 200
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert "attachment" in r.headers["content-disposition"]
    assert "text/csv" in r.headers["content-type"]
    text = r.content.decode("utf-8-sig")
    assert "access_denied" in text and "FORBIDDEN_LINE" in text
    assert data(sup.get("/api/audit", params={"action": "audit_export"}))["total"] == 1


def test_backup_and_restore(client):
    sup, a = client("supervisor"), client("line_a")
    d = data(sup.post("/api/backups"))
    b = d.get("backup", d)
    assert b["kind"] == "manual" and b["verified"] is True and len(b["sha256"]) == 64
    name = b["name"]
    assert name in [x["name"] for x in items(data(sup.get("/api/backups")))]
    data(a.post("/api/daily/draft", json=FULL))
    err(sup.post(f"/api/backups/{name}/restore", json={}), 400, "CONFIRM_REQUIRED")
    err(sup.post(f"/api/backups/{name}/restore", json={"confirm": False}), 400, "CONFIRM_REQUIRED")
    err(sup.post("/api/backups/wx_report_20260101_000000_manual.db/restore", json={"confirm": True}),
        404, "NOT_FOUND")
    r = sup.post("/api/backups/..%2F..%2Fwx_report.db/restore", json={"confirm": True})
    assert r.status_code in (400, 404, 422) and r.json()["ok"] is False
    err(a.post(f"/api/backups/{name}/restore", json={"confirm": True}), 403, "FORBIDDEN_ROLE")
    data(sup.post(f"/api/backups/{name}/restore", json={"confirm": True}))
    err(sup.get("/api/auth/me"), 401, "AUTH_REQUIRED")
    err(a.get("/api/auth/me"), 401, "AUTH_REQUIRED")
    sup2, a2 = client("supervisor"), client("line_a")
    assert data(a2.get("/api/daily", params={"date_from": "2026-12-02", "date_to": "2026-12-02"}))["total"] == 0
    kinds = [x["kind"] for x in items(data(sup2.get("/api/backups")))]
    assert "pre_restore" in kinds and "initial" in kinds
    assert data(sup2.get("/api/audit", params={"action": "backup_restore"}))["total"] >= 1


def test_model_mode_switch(client):
    sup = client("supervisor")
    err(client("line_a").post("/api/system/model-mode", json={"mode": "mock"}), 403, "FORBIDDEN_ROLE")
    data(sup.post("/api/system/model-mode", json={"mode": "mock"}))
    m = data(sup.get("/api/health"))["model"]
    assert m["mode"] == "mock" and m["reason"] == "FORCED_MOCK"
    data(sup.post("/api/system/model-mode", json={"mode": "auto"}))
    assert data(sup.get("/api/health"))["model"]["mode"] == "fallback"
    err(sup.post("/api/system/model-mode", json={"mode": "turbo"}), 422, "VALIDATION_ERROR")
    assert data(sup.get("/api/audit", params={"action": "model_mode_switch"}))["total"] >= 2


def test_misc_readonly_endpoints(client):
    a = client("line_a")
    m = data(a.get("/api/config/metrics"))
    assert m["cutoff_date"] == "2026-12-06" and m["data_start"] == "2026-06-01"
    sc = items(data(a.get("/api/selfcheck")))
    assert {"db_wal", "raw_files", "import", "backup_dir", "frontend_dist", "model", "listen_addr"} <= {
        i["key"] for i in sc}
    tools_a = {t["name"] for t in items(data(a.get("/api/tools")))}
    tools_m = {t["name"] for t in items(data(client("manager").get("/api/tools")))}
    tools_s = {t["name"] for t in items(data(client("supervisor").get("/api/tools")))}
    assert "daily_submit" in tools_a and "daily_approve" not in tools_a and "report_preview" not in tools_a
    assert "daily_approve" in tools_s and "report_publish" in tools_s and "daily_submit" not in tools_s
    assert "published_report_query" in tools_m and "daily_query" not in tools_m


def test_unknown_api_and_root_page(client):
    c = client()
    err(c.get("/api/xxx"), 404, "NOT_FOUND")
    err(c.get("/api/docs"), 404, "NOT_FOUND")
    assert c.get("/docs").status_code != 200 or "swagger" not in c.get("/docs").text.lower()
    assert c.get("/openapi.json").status_code != 200 or "openapi" not in c.get("/openapi.json").text[:50]
    r = c.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert any("一" <= ch <= "鿿" for ch in r.text) or "<div id=" in r.text
