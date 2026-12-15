"""周报/月报：口径计算、预览、签发（不可变快照）与回查。"""
import calendar as pycal
import copy
import json
import re
from datetime import date, timedelta

from .. import settings
from ..core import (ApiError, canonical, confirm_begin, confirm_consume, now_iso, oa_route_allowed, oa_write, ratio,
                    sha256_text, simple_trace, validation_error)

TYPE_TEXT = {"weekly": "周报", "monthly": "月报"}


def _period(type_, period):
    period = (period or "").strip()
    if type_ == "weekly":
        m = re.fullmatch(r"W?(\d{4}-\d{2}-\d{2})", period)
        try:
            d = date.fromisoformat(m.group(1)) if m else None
        except ValueError:
            d = None
        if d is None:
            raise validation_error("period", "bad_date", "周报周期请填写周内任意一天，格式 YYYY-MM-DD。")
        start = d - timedelta(days=d.weekday())
        return f"W{start.isoformat()}", start, start + timedelta(days=6)
    m = re.fullmatch(r"M?(\d{4})-(\d{2})(?:-\d{2})?", period)
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise validation_error("period", "bad_date", "月报周期格式应为 YYYY-MM。")
    y, mo = int(m.group(1)), int(m.group(2))
    return f"M{y:04d}-{mo:02d}", date(y, mo, 1), date(y, mo, pycal.monthrange(y, mo)[1])


def _section(db, lines, start, end) -> dict:
    marks = ",".join("?" * len(lines))
    orders = db.execute(
        f"SELECT order_id, order_qty FROM erp_orders WHERE status='active' AND line_id IN ({marks})"
        f" AND due_date BETWEEN ? AND ? ORDER BY due_date, order_id", lines + [start, end]).fetchall()
    erp = {"active_due_orders": len(orders), "order_qty": sum(o["order_qty"] for o in orders),
           "order_ids": [o["order_id"] for o in orders]}
    reps = db.execute(
        f"SELECT report_id, planned_qty, completed_qty, inspected_qty, qualified_qty FROM daily_reports"
        f" WHERE status='approved' AND review_flag='none' AND line_id IN ({marks}) AND date BETWEEN ? AND ?"
        f" ORDER BY date, line_id", lines + [start, end]).fetchall()
    tot = {k: sum(r[k] or 0 for r in reps) for k in ("planned_qty", "completed_qty", "inspected_qty", "qualified_qty")}
    mes = {**tot, "plan_completion_rate": ratio(tot["completed_qty"], tot["planned_qty"]),
           "inspection_pass_rate": ratio(tot["qualified_qty"], tot["inspected_qty"]),
           "report_ids": [r["report_id"] for r in reps]}
    cal = db.execute(
        f"SELECT c.date, c.line_id, d.report_id, d.status, d.review_flag FROM calendar c"
        f" LEFT JOIN daily_reports d ON d.date=c.date AND d.line_id=c.line_id"
        f" WHERE c.required=1 AND c.line_id IN ({marks}) AND c.date BETWEEN ? AND ? ORDER BY c.date, c.line_id",
        lines + [start, end]).fetchall()
    cov = {"required": len(cal), "approved": 0, "missing": 0, "not_approved": 0, "missing_items": [],
           "not_approved_items": []}
    for r in cal:
        if r["status"] == "approved" and r["review_flag"] == "none":
            cov["approved"] += 1
        elif r["status"] in (None, "draft"):
            cov["missing"] += 1
            cov["missing_items"].append({"date": r["date"], "line_id": r["line_id"]})
        else:
            cov["not_approved"] += 1
            cov["not_approved_items"].append({"report_id": r["report_id"], "date": r["date"], "line_id": r["line_id"],
                                              "status": r["status"] if r["review_flag"] == "none" else "pending_review"})
    return {"erp": erp, "mes": mes, "coverage": cov}


def compute(db, type_, period, scope) -> dict:
    if type_ not in ("weekly", "monthly"):
        raise validation_error("type", "required", "报表类型只能是 weekly（周报）或 monthly（月报）。")
    scope = (scope or "ALL").upper()
    if scope not in ("A", "B", "ALL"):
        raise validation_error("scope", "required", "范围只能是 A、B 或 ALL。")
    key, start, end = _period(type_, period)
    s, e = start.isoformat(), end.isoformat()
    if e < settings.DATA_START or s > settings.CUTOFF:
        raise ApiError("PERIOD_OUT_OF_RANGE", f"所选周期不在数据范围 {settings.DATA_START} 至 {settings.CUTOFF} 之内。",
                       "请选择该范围内的周或月。", {"data_start": settings.DATA_START, "cutoff_date": settings.CUTOFF})
    eff_start, eff_end = max(s, settings.DATA_START), min(e, settings.CUTOFF)
    lines = ["A", "B"] if scope == "ALL" else [scope]
    sec = _section(db, lines, eff_start, eff_end)
    partial = sec["coverage"]["approved"] < sec["coverage"]["required"]
    out = {"type": type_, "period_key": key, "period_start": s, "period_end": e, "effective_end": eff_end,
           "truncated_by_cutoff": e > settings.CUTOFF, "scope": scope, "cutoff_date": settings.CUTOFF,
           "erp": sec["erp"], "mes": sec["mes"], "coverage": sec["coverage"], "partial": partial,
           "partial_label": "部分数据" if partial else None}
    if scope == "ALL":
        out["by_line"] = []
        for ln in ("A", "B"):
            one = _section(db, [ln], eff_start, eff_end)
            p = one["coverage"]["approved"] < one["coverage"]["required"]
            out["by_line"].append({"scope": ln, **one, "partial": p, "partial_label": "部分数据" if p else None})
    out["sources"] = dict(settings.METRICS["sources"])
    out["snapshot_sha256"] = sha256_text(canonical(out))
    out["generated_at"] = now_iso()
    out["is_preview"] = True
    return out


def compute_range(db, start, end, scope) -> dict:
    """任意起止日期的口径合计：只用于预览问答，不能签发。口径与周报、月报相同。"""
    scope = (scope or "ALL").upper()
    if scope not in ("A", "B", "ALL"):
        raise validation_error("scope", "required", "范围只能是 A、B 或 ALL。")
    if end < settings.DATA_START or start > settings.CUTOFF:
        raise ApiError("PERIOD_OUT_OF_RANGE", f"所选日期不在数据范围 {settings.DATA_START} 至 {settings.CUTOFF} 之内。",
                       "请选择该范围内的日期。", {"data_start": settings.DATA_START, "cutoff_date": settings.CUTOFF})
    eff_start, eff_end = max(start, settings.DATA_START), min(end, settings.CUTOFF)
    sec = _section(db, ["A", "B"] if scope == "ALL" else [scope], eff_start, eff_end)
    partial = sec["coverage"]["approved"] < sec["coverage"]["required"]
    return {"type": "range", "period_start": eff_start, "period_end": eff_end, "effective_end": eff_end, "scope": scope,
            "cutoff_date": settings.CUTOFF, **sec, "partial": partial, "partial_label": "部分数据" if partial else None,
            "is_preview": True}


def cancelled_orders(db, start, end, scope) -> list:
    """期间内交期到期、已取消的工单（不计入 ERP 到期有效工单统计）。"""
    lines = ["A", "B"] if (scope or "ALL").upper() == "ALL" else [scope.upper()]
    marks = ",".join("?" * len(lines))
    rows = db.execute(
        f"SELECT order_id, line_id, due_date, order_qty FROM erp_orders WHERE status='cancelled' AND line_id IN ({marks})"
        f" AND due_date BETWEEN ? AND ? ORDER BY due_date, order_id", lines + [start, end]).fetchall()
    return [dict(r) for r in rows]


def _latest(db, type_, key, scope):
    return db.execute("SELECT * FROM published_reports WHERE type=? AND period_key=? AND scope=?"
                      " ORDER BY version_num DESC LIMIT 1", (type_, key, scope)).fetchone()


def _meta(row) -> dict:
    return {k: row[k] for k in ("report_no", "type", "period_key", "period_start", "period_end", "scope", "version",
                                "publisher_id", "publisher_name", "published_at", "oa_record_id", "snapshot_sha256")}


def publish(ctx, body, conversation_id=None) -> dict:
    body = body or {}
    type_ = body.get("type")
    if ctx.role != "supervisor":
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，不能签发报表。", "请切换到生产主管身份后重试。",
                       audit={"action": "access_denied", "object_type": "report", "summary": "角色无权签发报表"})
    preview = compute(ctx.db, type_, body.get("period"), body.get("scope"))
    key, scope = preview["period_key"], preview["scope"]
    obj_key = f"{key}:{scope}"
    if not oa_route_allowed(ctx.db, "publish", ctx.role, type_):
        raise ApiError("OA_ROUTE_DENIED", f"OA 流程配置里没有「{ctx.name}签发{TYPE_TEXT[type_]}」这条路由。",
                       "请联系主管核对 OA 流程配置。",
                       audit={"action": "access_denied", "object_type": type_, "object_id": obj_key,
                              "summary": "OA 路由不含 publish"},
                       oa={"action": "publish", "object_type": type_, "object_id": obj_key, "result": "denied",
                           "message": "OA 路由不含该动作。"})
    latest = _latest(ctx.db, type_, key, scope)
    if latest is not None and latest["snapshot_sha256"] == preview["snapshot_sha256"]:
        raise ApiError("PUBLISH_NO_CHANGE", f"数据与最新正式版 {latest['report_no']} 完全相同，不需要重复签发。",
                       "可直接查看该正式版；数据有变化后再签发新版本。", {"report_no": latest["report_no"]},
                       audit={"action": "report_publish", "result": "failed", "object_type": type_,
                              "object_id": latest["report_no"], "summary": "与最新正式版相同，未重复签发"},
                       oa={"action": "publish", "object_type": type_, "object_id": latest["report_no"],
                           "from_status": "published", "result": "duplicate", "message": "与最新正式版相同，未重复签发。"})
    payload = {"type": type_, "period_key": key, "scope": scope}
    if body.get("confirm") is not True:
        token = confirm_begin(ctx, "publish", type_, obj_key, payload, preview, conversation_id)
        return {"preview": preview, **token}
    pending = confirm_consume(ctx, body.get("confirm_token"), "publish", type_, obj_key, payload)
    if json.loads(pending["preview_json"]).get("snapshot_sha256") != preview["snapshot_sha256"]:
        raise ApiError("PREVIEW_STALE", "预览之后数据有变化，之前的预览已经过时。", "请重新预览、核对数字后再签发。",
                       audit={"action": "report_publish", "result": "failed", "object_type": type_,
                              "object_id": obj_key, "summary": "预览已过时，未签发"})
    num = (latest["version_num"] + 1) if latest is not None else 1
    version = f"v{num}"
    compact = key[1:].replace("-", "")
    report_no = f"RPT-{'W' if type_ == 'weekly' else 'M'}-{compact}-{scope}-{version}"
    ts = now_iso()
    snapshot = {**preview, "is_preview": False}
    oa = oa_write(ctx, "publish", type_, report_no, "preview", "published", report_version=version,
                  message=f"已签发正式{TYPE_TEXT[type_]} {version}。")
    ctx.db.execute(
        "INSERT INTO published_reports (report_no, type, period_key, period_start, period_end, scope, version,"
        " version_num, publisher_id, publisher_name, published_at, oa_record_id, snapshot_sha256, snapshot_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (report_no, type_, key, preview["period_start"], preview["period_end"], scope, version, num, ctx.identity_id,
         ctx.name, ts, oa["oa_id"], preview["snapshot_sha256"], json.dumps(snapshot, ensure_ascii=False)))
    ctx.audit("report_publish", object_type=type_, object_id=report_no, summary=f"签发 {report_no}")
    trace = simple_trace(ctx, "report.publish", "executed", f"已签发 {report_no}", refs=[
        {"type": "report", "id": report_no, "label": f"正式{TYPE_TEXT[type_]} {version}"},
        {"type": "oa", "id": oa["oa_id"], "label": f"办理记录 {oa['oa_id']}"}])
    row = ctx.db.execute("SELECT * FROM published_reports WHERE report_no=?", (report_no,)).fetchone()
    return {"published": {**_meta(row), "snapshot": snapshot}, "oa_record": oa, "trace": trace}


def _need_reader(ctx):
    if ctx.role not in ("supervisor", "manager"):
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，无权查看正式报表。", "请切换到生产主管或管理人员身份后重试。",
                       audit={"action": "access_denied", "object_type": "report", "summary": "角色无权查看正式报表"})


def list_published(ctx, type=None, period_key=None, scope=None, version=None) -> list:
    _need_reader(ctx)
    sql, params = "SELECT * FROM published_reports WHERE 1=1", []
    for col, val in (("type", type), ("period_key", period_key), ("scope", scope), ("version", version)):
        if val:
            sql += f" AND {col}=?"
            params.append(val)
    sql += " ORDER BY published_at DESC, version_num DESC"
    return [_meta(r) for r in ctx.db.execute(sql, params).fetchall()]


def _redact(snapshot) -> dict:
    """管理人员视图：去掉日报编号与明细，只留条数。"""
    snap = copy.deepcopy(snapshot)
    for sec in [snap] + list(snap.get("by_line") or []):
        mes, cov, erp = sec.get("mes") or {}, sec.get("coverage") or {}, sec.get("erp") or {}
        mes["report_count"] = len(mes.get("report_ids") or [])
        mes["report_ids"] = []
        cov["missing_items"] = []
        cov["not_approved_items"] = []
        erp["order_ids"] = []
    return snap


def _figures(snap) -> dict:
    out = {}
    for k in ("planned_qty", "completed_qty", "inspected_qty", "qualified_qty"):
        out[f"mes.{k}"] = snap["mes"][k]
    for k in ("plan_completion_rate", "inspection_pass_rate"):
        out[f"mes.{k}"] = snap["mes"][k]["value"]
    for k in ("required", "approved", "missing", "not_approved"):
        out[f"coverage.{k}"] = snap["coverage"][k]
    for k in ("active_due_orders", "order_qty"):
        out[f"erp.{k}"] = snap["erp"][k]
    return out


def get_published(ctx, report_no, compare_to=None) -> dict:
    _need_reader(ctx)
    row = ctx.db.execute("SELECT * FROM published_reports WHERE report_no=?", (report_no,)).fetchone()
    if row is None:
        raise ApiError("NOT_FOUND", f"没有找到正式报表 {report_no}。", "请在正式报表列表里选择已签发的版本。")
    snap = json.loads(row["snapshot_json"])
    out = {**_meta(row), "snapshot": _redact(snap) if ctx.role == "manager" else snap}
    if compare_to:
        other = ctx.db.execute("SELECT * FROM published_reports WHERE type=? AND period_key=? AND scope=? AND version=?",
                               (row["type"], row["period_key"], row["scope"], compare_to)).fetchone()
        if other is None:
            raise ApiError("NOT_FOUND", f"没有找到用来对比的版本 {compare_to}。", "请确认该周期已签发过这个版本。")
        a, b = _figures(snap), _figures(json.loads(other["snapshot_json"]))
        diff = {}
        for k in a:
            if a[k] is None or b[k] is None:
                delta = None
            else:
                delta = round(a[k] - b[k], 4) if isinstance(a[k], float) or isinstance(b[k], float) else a[k] - b[k]
            # from/to 是 compare_to/current 的别名：from 为对比版本的值，to 为当前版本的值
            diff[k] = {"current": a[k], "compare_to": b[k], "from": b[k], "to": a[k], "delta": delta}
        out["compare_to"] = {"report_no": other["report_no"], "version": other["version"]}
        out["diff"] = diff
    ctx.audit("report_view", object_type=row["type"], object_id=report_no, summary=f"查看正式报表 {report_no}")
    return out
