"""日报、应报日历、OA 路由与办理记录、ERP 工单、清洗报告。"""
import json
import sqlite3

from fastapi import APIRouter, Request

from .. import core, xlsx_export
from ..core import ApiError, handle, oa_obj, paginate, validation_error
from ..services import daily as svc

router = APIRouter()
FILLER = ("filler",)
SUP = ("supervisor",)
BOTH = ("filler", "supervisor")
STATUSES = ("draft", "submitted", "returned", "approved")


@router.get("/api/data/cleaning-report")
async def cleaning_report(request: Request):
    def fn(ctx):
        rows = ctx.db.execute("SELECT report_json FROM import_batches ORDER BY id").fetchall()
        if not rows:
            raise ApiError("NOT_FOUND", "还没有导入批次。", "请重启服务完成首次导入。")
        later = [json.loads(r["report_json"]) for r in rows[1:]]  # 首批是完整清洗报告，其后是增量导入记录
        return {**json.loads(rows[0]["report_json"]), "incremental": later}
    return await handle(request, fn, roles=SUP)


@router.post("/api/data/import-incremental")
async def import_incremental(request: Request):
    """增量导入：不带 confirm 只预览会新增什么；confirm 为真才写入。只有生产主管可用。"""
    def fn(ctx):
        from .. import importer
        try:
            report = importer.incremental(ctx.db, apply=ctx.body.get("confirm") is True)
        except (ApiError, sqlite3.Error):
            raise
        except Exception as e:  # 文件缺失、损坏、缺少工作表或列：整个事务回滚，什么都不写
            raise ApiError("INVALID_STATE", "原件目录里的文件读不出来，没有导入任何数据。",
                           "请确认「产线日报与应报日历」和「ERP工单计划」两份表格完整、没有被其他程序占用后重试。",
                           {"error": type(e).__name__})
        if report["applied"]:
            ctx.audit("data_import", object_type="import_batch", object_id="incremental",
                      summary=(f"增量导入：日报 {len(report['mes']['inserted'])} 条，应报日 {report['calendar']['new']} 个，"
                               f"工单新增 {len(report['erp']['new'])} 张、更新 {len(report['erp']['updated'])} 张，"
                               f"制度新载入 {len(report['kb']['new'])} 份、状态变更 {len(report['kb']['status_changed'])} 份"))
        return report
    return await handle(request, fn, roles=SUP, rate="write")


@router.get("/api/daily/calendar")
async def daily_calendar(request: Request):
    return await handle(request, lambda ctx: svc.calendar(ctx, ctx.query.get("date_from"), ctx.query.get("date_to"),
                                                           ctx.query.get("line")), roles=BOTH)


@router.get("/api/daily")
async def daily_list(request: Request):
    def fn(ctx):
        status = ctx.query.get("status") or None
        if status and status not in STATUSES:
            raise validation_error("status", "required", "状态只能是 draft、submitted、returned、approved。")
        items = svc.list_reports(ctx, ctx.query.get("line"), status, ctx.query.get("date_from"), ctx.query.get("date_to"))
        if ctx.query.get("format") == "xlsx":  # 导出：筛选和权限与列表完全相同，只是不分页
            ctx.audit("daily_export", object_type="daily", object_id="xlsx", summary=f"导出日报列表 {len(items)} 条")
            return xlsx_export.response(xlsx_export.dailies(ctx, items, ctx.query), "dailies_" + core.now_dt().strftime("%Y%m%d_%H%M%S") + ".xlsx")
        return paginate(ctx, items)
    return await handle(request, fn, roles=BOTH)


@router.post("/api/daily/draft")
async def daily_draft(request: Request):
    return await handle(request, lambda ctx: svc.draft_upsert(ctx, ctx.body, source="form"), roles=FILLER, rate="write")


@router.get("/api/daily/{report_id}")
async def daily_detail(request: Request, report_id: str):
    def fn(ctx):
        obj = svc.report_obj(svc.load_report(ctx, report_id))
        return {**obj, "report": obj, "oa_records": svc.oa_records_for(ctx, report_id),
                "preset": obj["source"] == "mes_import", "preset_label": "题包预置" if obj["source"] == "mes_import" else None}
    return await handle(request, fn, roles=BOTH)


@router.put("/api/daily/{report_id}")
async def daily_update(request: Request, report_id: str):
    return await handle(request, lambda ctx: svc.update_report(ctx, report_id, ctx.body), roles=FILLER, rate="write")


def _action(action):
    async def endpoint(request: Request, report_id: str):
        return await handle(request, lambda ctx: svc.do_action(ctx, report_id, action, ctx.body), rate="write")
    return endpoint


for _a in ("submit", "resubmit", "approve", "return"):
    router.add_api_route(f"/api/daily/{{report_id}}/{_a}", _action(_a), methods=["POST"])


@router.get("/api/oa/routes")
async def oa_routes(request: Request):
    def fn(ctx):
        rows = ctx.db.execute("SELECT action, actor_role, object_type FROM oa_routes ORDER BY rowid").fetchall()
        return {"items": [dict(r) for r in rows]}
    return await handle(request, fn)


@router.get("/api/oa/records")
async def oa_records(request: Request):
    def fn(ctx):
        q = ctx.query
        sql, params = "SELECT * FROM oa_records WHERE 1=1", []
        if ctx.role == "filler":
            oid = q.get("object_id") or ""
            m = svc.RID_RE.match(oid)
            if m and m.group(1) != ctx.line_id:
                raise ApiError("FORBIDDEN_LINE", f"当前身份是 {ctx.name}，不能查看其他产线日报的办理记录。",
                               "请切换到有权限的身份后重试。",
                               audit={"action": "access_denied", "object_type": "oa", "object_id": oid,
                                      "summary": "跨产线查看办理记录被拒绝"})
            sql += " AND object_type='daily' AND object_line=?"
            params.append(ctx.line_id)
        for col in ("object_type", "object_id", "action"):
            if q.get(col):
                sql += f" AND {col}=?"
                params.append(q[col])
        eff = (q.get("effective") or "true").lower()
        if eff in ("true", "1"):
            sql += " AND effective=1"
        elif eff in ("false", "0"):
            sql += " AND effective=0"
        sql += " ORDER BY created_at DESC, oa_id DESC"
        items = [oa_obj(r) for r in ctx.db.execute(sql, params).fetchall()]
        if q.get("format") == "xlsx":
            ctx.audit("oa_export", object_type="oa", object_id=q.get("object_id"), summary=f"导出办理记录 {len(items)} 条")
            return xlsx_export.response(xlsx_export.oa(ctx, items), "oa_records_" + core.now_dt().strftime("%Y%m%d_%H%M%S") + ".xlsx")
        ctx.audit("oa_view", object_type="oa", object_id=q.get("object_id"), summary=f"查看办理记录 {len(items)} 条")
        return paginate(ctx, items)
    return await handle(request, fn, roles=BOTH)


@router.get("/api/erp/orders")
async def erp_orders(request: Request):
    def fn(ctx):
        q = ctx.query
        sql, params = "SELECT order_id, line_id, due_date, order_qty, status FROM erp_orders WHERE 1=1", []
        for col, key, op in (("due_date", "due_from", ">="), ("due_date", "due_to", "<="), ("line_id", "line", "="),
                             ("status", "status", "=")):
            if q.get(key):
                sql += f" AND {col}{op}?"
                params.append(q[key])
        sql += " ORDER BY due_date, order_id"
        return paginate(ctx, [dict(r) for r in ctx.db.execute(sql, params).fetchall()])
    return await handle(request, fn, roles=SUP)
