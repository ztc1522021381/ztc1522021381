"""清洗导入结果与第 17 章补报前基准数。"""
import pytest

from helpers import check_numbers, data, err, items, preview


def test_cleaning_report(client):
    sup = client("supervisor")
    rep = data(sup.get("/api/data/cleaning-report"))
    mes = rep["mes"]
    assert mes["raw_rows"] == 272
    assert mes["exact_duplicates_removed"] == 12
    assert mes["clean_rows"] == 260
    assert mes["normalized"] == {"line_id": 8, "status": 7, "date_text": 8}
    assert len(mes["duplicate_rows"]) == 12
    assert mes["conflicts"] == [] and mes["pending_review"] == []
    assert "WX-A-20260612" in mes["zero_value_kept"]
    cal = rep["calendar"]
    assert (cal["rows"], cal["required"], cal["approved"], cal["submitted"], cal["missing"]) == (378, 270, 251, 9, 10)
    assert len(cal["submitted_list"]) == 9 and len(cal["missing_list"]) == 10
    assert {"date": "2026-12-02", "line_id": "A"} in cal["missing_list"]
    assert any(x["report_id"] == "WX-A-20261203" for x in cal["submitted_list"])
    assert rep["erp"] == {"rows": 61, "active": 53, "cancelled": 8}
    assert rep["oa_routes"] == 6
    assert rep["imported_at"].endswith("+08:00")
    assert len(rep["sources"]) >= 3 and all(len(s["sha256"]) == 64 for s in rep["sources"])
    kb = {(k["doc_id"], k["version"]): k["status"] for k in rep["kb"]}
    assert kb[("KN-01", "v2")] == "active" and kb[("KN-01", "v1")] == "retired"


def test_cleaning_report_role_gate(client):
    err(client("line_a").get("/api/data/cleaning-report"), 403, "FORBIDDEN_ROLE")
    err(client("manager").get("/api/data/cleaning-report"), 403, "FORBIDDEN_ROLE")


def test_oa_routes_and_initial_backup(client):
    sup = client("supervisor")
    routes = items(data(sup.get("/api/oa/routes")))
    assert len(routes) == 6
    keys = {(r["action"], r["actor_role"], r["object_type"]) for r in routes}
    assert ("publish", "supervisor", "monthly") in keys and ("submit", "filler", "daily") in keys
    backups = items(data(sup.get("/api/backups")))
    initial = [b for b in backups if b["kind"] == "initial"]
    assert len(initial) >= 1
    assert initial[0]["verified"] is True and len(initial[0]["sha256"]) == 64
    assert initial[0]["name"].startswith("wx_report_") and initial[0]["name"].endswith("_initial.db")


def test_zero_value_report_kept_and_approved(client):
    sup = client("supervisor")
    d = data(sup.get("/api/daily/WX-A-20260612"))
    rep = d.get("report", d)
    assert rep["status"] == "approved" and rep["source"] == "mes_import"
    assert (rep["planned_qty"], rep["completed_qty"], rep["inspected_qty"], rep["qualified_qty"]) == (0, 0, 0, 0)
    assert rep["plan_completion_rate"] == {"value": None, "text": "不适用"}
    assert rep["inspection_pass_rate"] == {"value": None, "text": "不适用"}


def test_daily_counts_and_erp(client):
    sup = client("supervisor")
    assert data(sup.get("/api/daily", params={"page_size": 1}))["total"] == 260
    assert data(sup.get("/api/daily", params={"status": "submitted"}))["total"] == 9
    assert data(sup.get("/api/daily", params={"status": "approved", "page_size": 1}))["total"] == 251
    assert data(sup.get("/api/erp/orders", params={"page_size": 1}))["total"] == 61
    assert data(sup.get("/api/erp/orders", params={"status": "active", "page_size": 1}))["total"] == 53
    assert data(sup.get("/api/erp/orders", params={"status": "cancelled", "page_size": 1}))["total"] == 8
    cal = data(sup.get("/api/daily/calendar"))
    s = cal["summary"]
    assert (s["required"], s["approved"], s["missing"], s["not_approved"]) == (270, 251, 10, 9)


BASELINE = [
    ("monthly", "2026-11", "ALL", (42, 40, 1, 1), (27894, 26867, 26121, 25740), ("96.32%", "98.54%"), (8, 4885), True),
    ("monthly", "2026-11", "A", (21, 21, 0, 0), (12308, 12120, 11748, 11544), ("98.47%", "98.26%"), (4, 1925), False),
    ("monthly", "2026-11", "B", (21, 19, 1, 1), (15586, 14747, 14373, 14196), ("94.62%", "98.77%"), (4, 2960), True),
    ("weekly", "2026-11-30", "ALL", (10, 8, 1, 1), (4865, 4719, 4568, 4480), ("97.00%", "98.07%"), (7, 2480), True),
    ("weekly", "2026-11-30", "A", (5, 3, 1, 1), (1674, 1578, 1512, 1470), ("94.27%", "97.22%"), (4, 1100), True),
    ("weekly", "2026-11-30", "B", (5, 5, 0, 0), (3191, 3141, 3056, 3010), ("98.43%", "98.49%"), (3, 1380), False),
    ("monthly", "2026-12", "ALL", (8, 6, 1, 1), (3328, 3187, 3091, 3020), ("95.76%", "97.70%"), (5, 1630), True),
]


@pytest.mark.parametrize("type_,period,scope,cov,mes,rates,erp,partial", BASELINE)
def test_baseline_numbers(client, type_, period, scope, cov, mes, rates, erp, partial):
    p = preview(client("supervisor"), type_, period, scope)
    check_numbers(p, cov, mes, rates, erp, partial)
    assert p["scope"] == scope and p["type"] == type_ and p["is_preview"] is True
    assert p["cutoff_date"] == "2026-12-06"
    assert len(p["snapshot_sha256"]) == 64 and p["generated_at"].endswith("+08:00")
    assert len(p["mes"]["report_ids"]) == cov[1]
    assert len(p["erp"]["order_ids"]) == erp[0]
    assert len(p["coverage"]["missing_items"]) == cov[2]
    assert len(p["coverage"]["not_approved_items"]) == cov[3]
    if scope == "ALL":
        assert [b["scope"] for b in p["by_line"]] == ["A", "B"]


def test_period_keys_and_details(client):
    sup = client("supervisor")
    w = preview(sup, "weekly", "2026-12-03", "ALL")
    assert w["period_key"] == "W2026-11-30"
    assert (w["period_start"], w["period_end"], w["effective_end"]) == ("2026-11-30", "2026-12-06", "2026-12-06")
    assert w["truncated_by_cutoff"] is False
    assert w["coverage"]["missing_items"] == [{"date": "2026-12-02", "line_id": "A"}]
    na = w["coverage"]["not_approved_items"]
    assert len(na) == 1 and na[0]["report_id"] == "WX-A-20261203" and na[0]["status"] == "submitted"
    assert w["mes"]["plan_completion_rate"]["value"] == pytest.approx(0.97, abs=1e-4)
    m = preview(sup, "monthly", "2026-11", "ALL")
    assert m["period_key"] == "M2026-11"
    assert (m["period_start"], m["period_end"]) == ("2026-11-01", "2026-11-30")
    assert m["coverage"]["missing_items"] == [{"date": "2026-11-12", "line_id": "B"}]
    assert m["coverage"]["not_approved_items"][0]["report_id"] == "WX-B-20261124"
    dec = preview(sup, "monthly", "2026-12", "ALL")
    assert dec["truncated_by_cutoff"] is True and dec["effective_end"] == "2026-12-06"
    assert dec["period_end"] == "2026-12-31"


def test_period_out_of_range_and_bad_params(client):
    sup = client("supervisor")
    err(sup.get("/api/reports/preview", params={"type": "monthly", "period": "2027-01", "scope": "ALL"}),
        422, "PERIOD_OUT_OF_RANGE")
    err(sup.get("/api/reports/preview", params={"type": "yearly", "period": "2026-11", "scope": "ALL"}),
        422, "VALIDATION_ERROR")
    err(sup.get("/api/reports/preview", params={"type": "weekly", "period": "2026-11-30", "scope": "C"}),
        422, "VALIDATION_ERROR")
