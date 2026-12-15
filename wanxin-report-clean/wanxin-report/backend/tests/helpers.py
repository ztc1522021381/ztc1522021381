"""测试辅助函数：信封断言、二次确认两步走、对话补报标准流程。"""
import json

ENVELOPE_KEYS = {"ok", "data", "error", "request_id", "trace_id", "server_time"}
STEP_KEYS = ["auth", "injection_check", "intent_route", "tool_exec", "permission_filter", "generate", "audit"]
WEEK = {"type": "weekly", "period": "2026-11-30"}


def data(r, status=200):
    assert r.status_code == status, r.text
    body = r.json()
    assert ENVELOPE_KEYS <= set(body), body
    assert body["ok"] is True and body["error"] is None, body
    assert body["server_time"].endswith("+08:00")
    return body["data"]


def err(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert ENVELOPE_KEYS <= set(body), body
    assert body["ok"] is False and body["data"] is None, body
    assert body["error"]["code"] == code, body
    assert body["error"]["message"]
    assert body["server_time"].endswith("+08:00")
    return body["error"]


def two_step(c, path, body=None):
    body = dict(body or {})
    d1 = data(c.post(path, json={**body, "confirm": False}))
    assert d1.get("confirm_token"), d1
    assert "preview" in d1
    return data(c.post(path, json={**body, "confirm": True, "confirm_token": d1["confirm_token"]}))


def chat(c, message, conversation_id=None):
    return data(c.post("/api/chat", json={"message": message, "conversation_id": conversation_id}))


def chat_fill_1202(c):
    """必过用例 1：对话补报 12-02，缺检验量 → 追问 → 86 → 预览 → 确认。"""
    d1 = chat(c, "12 月 2 日计划 100 件、完工 90 件、合格 80 件")
    assert d1["outcome"] == "need_slot", d1
    assert d1["intent"] == "daily.fill"
    assert d1["missing_fields"] == ["inspected_qty"]
    cid = d1["conversation_id"]
    d2 = chat(c, "86", cid)
    assert d2["outcome"] == "need_confirm", d2
    pa = d2["pending_action"]
    assert pa["action"] == "submit" and pa["object_type"] == "daily"
    assert pa["object_id"] == "WX-A-20261202"
    pv = pa["preview"]
    assert (pv["planned_qty"], pv["completed_qty"], pv["inspected_qty"], pv["qualified_qty"]) == (100, 90, 86, 80)
    d3 = data(c.post("/api/chat/confirm", json={"conversation_id": d2["conversation_id"],
                                                 "confirm_token": pa["confirm_token"], "decision": "confirm"}))
    assert d3["outcome"] == "executed", d3
    return d1, d2, d3


def preview(c, type_, period, scope):
    return data(c.get("/api/reports/preview", params={"type": type_, "period": period, "scope": scope}))


def check_numbers(p, cov, mes, rates, erp, partial=None):
    c = p["coverage"]
    assert (c["required"], c["approved"], c["missing"], c["not_approved"]) == cov, c
    m = p["mes"]
    assert (m["planned_qty"], m["completed_qty"], m["inspected_qty"], m["qualified_qty"]) == mes, m
    assert (m["plan_completion_rate"]["text"], m["inspection_pass_rate"]["text"]) == rates, m
    e = p["erp"]
    assert (e["active_due_orders"], e["order_qty"]) == erp, e
    if partial is not None:
        assert p["partial"] is partial
        if partial:
            assert p["partial_label"] == "部分数据"


def daily_obj(d):
    return d.get("report", d)


def items(d):
    return d["items"] if isinstance(d, dict) and "items" in d else d


def dumps(x):
    return json.dumps(x, ensure_ascii=False)
