"""日报：字段校验、草稿、状态机动作（表单与对话共用同一套函数）。"""
import re
from datetime import date

from .. import settings
from ..core import (ApiError, confirm_begin, confirm_consume, now_iso, oa_obj, oa_route_allowed, oa_write, ratio,
                    simple_trace)

STATUS_TEXT = {"draft": "草稿", "submitted": "已提交待审", "returned": "退回待改", "approved": "审核通过"}
QTY_FIELDS = ("planned_qty", "completed_qty", "inspected_qty", "qualified_qty")
REQUIRED_FIELDS = ("date",) + QTY_FIELDS
FIELD_TEXT = {"date": "业务日期", "planned_qty": "计划量", "completed_qty": "完工量", "inspected_qty": "检验量",
              "qualified_qty": "合格量", "note": "备注", "reason": "退回理由"}
ACTION_ROLE = {"submit": "filler", "resubmit": "filler", "approve": "supervisor", "return": "supervisor"}
ACTION_TEXT = {"submit": "提交", "resubmit": "修订重提", "approve": "审核通过", "return": "退回"}
ACTION_MSG = {"submit": "已提交，等待主管审核。", "resubmit": "已修订重提，等待主管复核。",
              "approve": "已审核通过并锁定。", "return": "已退回，请填报员按理由修改后重提。"}
TRANSITIONS = {"submit": ("draft", "submitted"), "resubmit": ("returned", "submitted"),
               "approve": ("submitted", "approved"), "return": ("submitted", "returned")}
DUPLICATE_STATE = {"submit": "submitted", "resubmit": "submitted", "approve": "approved", "return": "returned"}
RID_RE = re.compile(r"^WX-([AB])-(\d{8})$")


def report_obj(row) -> dict:
    r = dict(row)
    return {"report_id": r["report_id"], "date": r["date"], "line_id": r["line_id"],
            "planned_qty": r["planned_qty"], "completed_qty": r["completed_qty"],
            "inspected_qty": r["inspected_qty"], "qualified_qty": r["qualified_qty"], "note": r["note"] or "",
            "status": r["status"], "status_text": STATUS_TEXT.get(r["status"], r["status"]),
            "review_flag": r["review_flag"],
            "plan_completion_rate": ratio(r["completed_qty"], r["planned_qty"]),
            "inspection_pass_rate": ratio(r["qualified_qty"], r["inspected_qty"]),
            "return_reason": r["return_reason"], "revision": r["revision"], "source": r["source"],
            "created_by": r["created_by"], "submitted_at": r["submitted_at"], "reviewed_at": r["reviewed_at"],
            "reviewed_by": r["reviewed_by"], "updated_at": r["updated_at"]}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _v(field, rule, message) -> dict:
    return {"field": field, "rule": rule, "message": message}


def validate(db, line_id, fields) -> tuple:
    """返回 (缺失必填项, 违规项)。"""
    missing = [f for f in REQUIRED_FIELDS if fields.get(f) is None or fields.get(f) == ""]
    violations = []
    d = fields.get("date")
    if d not in (None, ""):
        try:
            if not isinstance(d, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
                raise ValueError
            date.fromisoformat(d)
        except ValueError:
            violations.append(_v("date", "bad_date", "业务日期格式应为 YYYY-MM-DD。"))
        else:
            if d < settings.DATA_START:
                violations.append(_v("date", "before_data_start", f"业务日期不能早于 {settings.DATA_START}。"))
            elif d > settings.CUTOFF:
                violations.append(_v("date", "after_cutoff", f"业务日期不能晚于统计截止日 {settings.CUTOFF}。"))
            else:
                row = db.execute("SELECT required FROM calendar WHERE date=? AND line_id=?", (d, line_id)).fetchone()
                if row is None or not row["required"]:
                    violations.append(_v("date", "not_required_day", f"{d} 不是 {line_id} 线的应报日，无需填报。"))
    for f in QTY_FIELDS:
        v = fields.get(f)
        if v is not None and v != "" and (not _is_int(v) or v < 0):
            violations.append(_v(f, "non_negative_int", f"{FIELD_TEXT[f]}必须是不小于 0 的整数。"))
    q, i, c = fields.get("qualified_qty"), fields.get("inspected_qty"), fields.get("completed_qty")
    if _is_int(q) and _is_int(i) and q > i:
        violations.append(_v("qualified_qty", "qualified_le_inspected", "合格量不能大于检验量。"))
    if _is_int(i) and _is_int(c) and i > c:
        violations.append(_v("inspected_qty", "inspected_le_completed", "检验量不能大于完工量。"))
    note = fields.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > 200):
        violations.append(_v("note", "too_long", "备注不能超过 200 字。"))
    return missing, violations


def _raise_violations(violations):
    raise ApiError("VALIDATION_ERROR", violations[0]["message"], "请按提示修改后重试。", {"fields": violations})


def _hard_check(violations, rules):
    hard = [v for v in violations if v["rule"] in rules]
    if hard:
        _raise_violations(hard)


def _result(db, row) -> dict:
    obj = report_obj(row)
    missing, violations = validate(db, obj["line_id"], obj)
    return {"report": obj, "missing_fields": missing, "violations": violations,
            "can_submit": not missing and not violations}


def _deny_line(ctx, object_id, action=None):
    return ApiError("FORBIDDEN_LINE", f"当前身份是 {ctx.name}，不能查看或处理其他产线的日报。", "请切换到有权限的身份后重试。",
                    audit={"action": "access_denied", "object_type": "daily", "object_id": object_id,
                           "summary": "跨产线访问被拒绝"},
                    oa=({"action": action, "object_type": "daily", "object_id": object_id, "result": "denied",
                         "message": "跨产线操作被拒绝，状态未变。"} if action else None))


def draft_upsert(ctx, fields, source="form") -> dict:
    if ctx.role != "filler":
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，不能填报日报。", "请切换到产线填报员身份后重试。",
                       audit={"action": "access_denied", "object_type": "daily", "summary": "非填报员尝试保存草稿"})
    line = ctx.line_id
    data = {k: fields.get(k) for k in REQUIRED_FIELDS}
    data["note"] = fields.get("note") or ""
    if data["date"] in (None, ""):
        _raise_violations([_v("date", "required", "请先填写业务日期。")])
    _, violations = validate(ctx.db, line, data)
    _hard_check(violations, ("bad_date", "before_data_start", "after_cutoff", "not_required_day",
                             "non_negative_int", "too_long"))
    d = data["date"]
    report_id = f"WX-{line}-{d.replace('-', '')}"
    row = ctx.db.execute("SELECT * FROM daily_reports WHERE date=? AND line_id=?", (d, line)).fetchone()
    ts = now_iso()
    if row is not None and row["status"] != "draft":
        raise ApiError("DUPLICATE_ACTION",
                       f"{line} 线 {d} 已有日报 {row['report_id']}（{STATUS_TEXT[row['status']]}），不能重复新建。",
                       "可以改为查询这条日报；若已被退回，请在原记录上修订后重提。",
                       {"report_id": row["report_id"], "status": row["status"]},
                       audit={"action": "daily_draft_save", "result": "failed", "object_type": "daily",
                              "object_id": row["report_id"], "summary": "同线同日已有日报，拒绝重复新建"})
    vals = (data["planned_qty"], data["completed_qty"], data["inspected_qty"], data["qualified_qty"], data["note"])
    if row is None:
        ctx.db.execute(
            "INSERT INTO daily_reports (report_id, date, line_id, planned_qty, completed_qty, inspected_qty,"
            " qualified_qty, note, status, review_flag, revision, source, created_by, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?, 'draft', 'none', 1, ?, ?, ?)",
            (report_id, d, line) + vals + (source, ctx.identity_id, ts))
    else:
        ctx.db.execute("UPDATE daily_reports SET planned_qty=?, completed_qty=?, inspected_qty=?, qualified_qty=?,"
                       " note=?, source=?, updated_at=? WHERE report_id=?", vals + (source, ts, row["report_id"]))
        report_id = row["report_id"]
    ctx.audit("daily_draft_save", object_type="daily", object_id=report_id, summary=f"保存草稿 {report_id}")
    return _result(ctx.db, ctx.db.execute("SELECT * FROM daily_reports WHERE report_id=?", (report_id,)).fetchone())


def load_report(ctx, report_id, action=None):
    """按权限取日报：先判角色与产线，再判是否存在。"""
    if ctx.role not in ("filler", "supervisor"):
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，无权查看日报。", "请切换到有权限的身份后重试。",
                       audit={"action": "access_denied", "object_type": "daily", "object_id": report_id,
                              "summary": "角色无权访问日报"})
    m = RID_RE.match(report_id or "")
    if ctx.role == "filler" and m and m.group(1) != ctx.line_id:
        raise _deny_line(ctx, report_id, action)
    sql = "SELECT * FROM daily_reports WHERE report_id=?"
    params = [report_id]
    if ctx.role == "filler":
        sql += " AND line_id=?"
        params.append(ctx.line_id)
    else:
        sql += " AND status<>'draft'"
    row = ctx.db.execute(sql, params).fetchone()
    if row is None:
        raise ApiError("NOT_FOUND", f"没有找到日报 {report_id}。", "请核对日报编号，或先在日报页查看列表。")
    return row


def update_report(ctx, report_id, fields) -> dict:
    if ctx.role != "filler":
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，不能修改日报。", "请切换到产线填报员身份后重试。",
                       audit={"action": "access_denied", "object_type": "daily", "object_id": report_id,
                              "summary": "非填报员尝试修改日报"})
    row = load_report(ctx, report_id)
    if row["status"] not in ("draft", "returned"):
        raise ApiError("INVALID_STATE", f"日报 {report_id} 当前是「{STATUS_TEXT[row['status']]}」，不能修改。",
                       "只有草稿或被退回的日报可以修改。", {"status": row["status"]},
                       audit={"action": "daily_draft_save", "result": "failed", "object_type": "daily",
                              "object_id": report_id, "summary": "状态不允许修改"})
    data = report_obj(row)
    for k in QTY_FIELDS + ("note",):
        if k in fields:
            data[k] = fields[k] if k != "note" else (fields[k] or "")
    _, violations = validate(ctx.db, row["line_id"], data)
    _hard_check(violations, ("non_negative_int", "too_long"))
    ctx.db.execute("UPDATE daily_reports SET planned_qty=?, completed_qty=?, inspected_qty=?, qualified_qty=?, note=?,"
                   " updated_at=? WHERE report_id=?",
                   (data["planned_qty"], data["completed_qty"], data["inspected_qty"], data["qualified_qty"],
                    data["note"], now_iso(), report_id))
    ctx.audit("daily_draft_save", object_type="daily", object_id=report_id, summary=f"修改日报 {report_id}")
    return _result(ctx.db, ctx.db.execute("SELECT * FROM daily_reports WHERE report_id=?", (report_id,)).fetchone())


def do_action(ctx, report_id, action, body, conversation_id=None) -> dict:
    """submit / resubmit / approve / return：路由 → 产线 → 状态 → 二次确认。"""
    body = body or {}
    audit_action = f"daily_{action}"

    def fail_oa(result, from_status=None, message="状态未变。"):
        return {"action": action, "object_type": "daily", "object_id": report_id, "from_status": from_status,
                "result": result, "message": message}

    # ① 角色门禁与 OA 路由
    if ctx.role != ACTION_ROLE[action]:
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，不能对日报执行「{ACTION_TEXT[action]}」。",
                       "请切换到有权限的身份后重试。",
                       audit={"action": "access_denied", "object_type": "daily", "object_id": report_id,
                              "summary": f"角色无权执行 {action}"},
                       oa=fail_oa("denied", message="角色无权执行该动作，状态未变。"))
    if not oa_route_allowed(ctx.db, action, ctx.role, "daily"):
        raise ApiError("OA_ROUTE_DENIED", f"OA 流程配置里没有「{ctx.name} {ACTION_TEXT[action]}日报」这条路由。",
                       "请联系主管核对 OA 流程配置。",
                       audit={"action": "access_denied", "object_type": "daily", "object_id": report_id,
                              "summary": f"OA 路由不含 {action}"},
                       oa=fail_oa("denied", message="OA 路由不含该动作，状态未变。"))
    # ② 产线绑定（含存在性）
    row = load_report(ctx, report_id, action)
    status = row["status"]
    # ③ 对象状态
    need, target = TRANSITIONS[action]
    if status != need:
        if status == DUPLICATE_STATE[action] and not (action == "resubmit" and row["revision"] <= 1):
            raise ApiError("DUPLICATE_ACTION",
                           f"日报 {report_id} 已是「{STATUS_TEXT[status]}」，不需要重复{ACTION_TEXT[action]}。",
                           "无需再次操作，可在办理记录里查看上一次的处理结果。", {"status": status},
                           audit={"action": audit_action, "result": "failed", "object_type": "daily",
                                  "object_id": report_id, "summary": f"重复{ACTION_TEXT[action]}，状态未变"},
                           oa=fail_oa("duplicate", status, f"重复{ACTION_TEXT[action]}，状态未变。"))
        raise ApiError("INVALID_STATE",
                       f"日报 {report_id} 当前是「{STATUS_TEXT[status]}」，不能{ACTION_TEXT[action]}。",
                       "请先查看日报当前状态，再选择可用的操作。", {"status": status},
                       audit={"action": audit_action, "result": "failed", "object_type": "daily",
                              "object_id": report_id, "summary": f"状态不符，不能{ACTION_TEXT[action]}"},
                       oa=fail_oa("invalid_state", status, f"状态不符，不能{ACTION_TEXT[action]}，状态未变。"))
    obj = report_obj(row)
    reason = None
    if action in ("submit", "resubmit"):
        missing, violations = validate(ctx.db, row["line_id"], obj)
        problems = [_v(f, "required", f"{FIELD_TEXT[f]}还没有填写。") for f in missing] + violations
        if problems:
            _raise_violations(problems)
    if action == "return":
        reason = body.get("reason")
        reason = reason.strip() if isinstance(reason, str) else ""
        if len(reason) < 2:
            _raise_violations([_v("reason", "required", "退回必须填写理由（2 到 200 字）。")])
        if len(reason) > 200:
            _raise_violations([_v("reason", "too_long", "退回理由不能超过 200 字。")])
    payload = {"report_id": report_id, "status": status, "revision": obj["revision"], "reason": reason,
               **{k: obj[k] for k in QTY_FIELDS}, "note": obj["note"]}
    # ④ 二次确认
    if body.get("confirm") is not True:
        preview = {**obj, "action": action, "action_text": ACTION_TEXT[action], "from_status": status,
                   "to_status": target, "to_status_text": STATUS_TEXT[target], "reason": reason}
        token = confirm_begin(ctx, action, "daily", report_id, payload, preview, conversation_id)
        return {"preview": preview, **token}
    confirm_consume(ctx, body.get("confirm_token"), action, "daily", report_id, payload)
    ts = now_iso()
    if action == "submit":
        ctx.db.execute("UPDATE daily_reports SET status='submitted', submitted_at=?, updated_at=? WHERE report_id=?",
                       (ts, ts, report_id))
    elif action == "resubmit":
        ctx.db.execute("UPDATE daily_reports SET status='submitted', revision=revision+1, submitted_at=?,"
                       " updated_at=? WHERE report_id=?", (ts, ts, report_id))
    elif action == "approve":
        ctx.db.execute("UPDATE daily_reports SET status='approved', reviewed_at=?, reviewed_by=?, updated_at=?"
                       " WHERE report_id=?", (ts, ctx.identity_id, ts, report_id))
    else:
        ctx.db.execute("UPDATE daily_reports SET status='returned', return_reason=?, reviewed_at=?, reviewed_by=?,"
                       " updated_at=? WHERE report_id=?", (reason, ts, ctx.identity_id, ts, report_id))
    oa = oa_write(ctx, action, "daily", report_id, status, target, reason=reason, message=ACTION_MSG[action],
                  object_line=row["line_id"])
    ctx.audit(audit_action, object_type="daily", object_id=report_id,
              summary=f"{ACTION_TEXT[action]} {report_id}：{status} → {target}")
    new_row = ctx.db.execute("SELECT * FROM daily_reports WHERE report_id=?", (report_id,)).fetchone()
    trace = simple_trace(ctx, f"daily.{action}", "executed", ACTION_MSG[action], refs=[
        {"type": "daily", "id": report_id, "label": f"{row['line_id']} 线 {row['date']} 日报"},
        {"type": "oa", "id": oa["oa_id"], "label": f"办理记录 {oa['oa_id']}"}])
    return {"report": report_obj(new_row), "oa_record": oa, "trace": trace}


def _line_scope(ctx, line):
    """返回 SQL 行级条件用的产线列表；越权直接拒绝。"""
    if ctx.role == "filler":
        if line not in (None, "", ctx.line_id):
            raise _deny_line(ctx, f"line={line}")
        return [ctx.line_id]
    if ctx.role != "supervisor":
        raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，无权查看日报。", "请切换到有权限的身份后重试。",
                       audit={"action": "access_denied", "object_type": "daily", "summary": "角色无权访问日报"})
    if line in (None, "", "ALL"):
        return ["A", "B"]
    if line not in ("A", "B"):
        _raise_violations([_v("line", "required", "产线只能是 A 或 B。")])
    return [line]


def list_reports(ctx, line=None, status=None, date_from=None, date_to=None) -> list:
    lines = _line_scope(ctx, line)
    sql = f"SELECT * FROM daily_reports WHERE line_id IN ({','.join('?' * len(lines))})"
    params = list(lines)
    if ctx.role == "supervisor":
        sql += " AND status<>'draft'"
    if status:
        sql += " AND status=?"
        params.append(status)
    if date_from:
        sql += " AND date>=?"
        params.append(date_from)
    if date_to:
        sql += " AND date<=?"
        params.append(date_to)
    sql += " ORDER BY date DESC, line_id"
    return [report_obj(r) for r in ctx.db.execute(sql, params).fetchall()]


def calendar(ctx, date_from=None, date_to=None, line=None) -> dict:
    lines = _line_scope(ctx, line)
    date_from = max(date_from or settings.DATA_START, settings.DATA_START)
    date_to = min(date_to or settings.CUTOFF, settings.CUTOFF)
    marks = ",".join("?" * len(lines))
    rows = ctx.db.execute(
        f"SELECT c.date, c.line_id, c.required, d.report_id, d.status, d.review_flag FROM calendar c"
        f" LEFT JOIN daily_reports d ON d.date=c.date AND d.line_id=c.line_id"
        f" WHERE c.line_id IN ({marks}) AND c.date BETWEEN ? AND ? ORDER BY c.date, c.line_id",
        list(lines) + [date_from, date_to]).fetchall()
    items = []
    summary = {"required": 0, "approved": 0, "missing": 0, "not_approved": 0}
    for r in rows:
        status, rid = r["status"], r["report_id"]
        if status == "draft" and ctx.role != "filler":
            status, rid = None, None
        required = bool(r["required"])
        state = status if status else ("missing" if required else None)
        items.append({"date": r["date"], "line_id": r["line_id"], "required": required, "state": state,
                      "report_id": rid})
        if required:
            summary["required"] += 1
            if status == "approved" and r["review_flag"] == "none":
                summary["approved"] += 1
            elif status in (None, "draft"):
                summary["missing"] += 1
            else:
                summary["not_approved"] += 1
    return {"items": items, "summary": summary}


def oa_records_for(ctx, report_id) -> list:
    rows = ctx.db.execute("SELECT * FROM oa_records WHERE object_type='daily' AND object_id=? AND effective=1"
                          " ORDER BY created_at, oa_id", (report_id,)).fetchall()
    return [oa_obj(r) for r in rows]
