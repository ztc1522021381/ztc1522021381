"""周报/月报：预览、签发、正式版回查。"""
from fastapi import APIRouter, Request

from .. import core, xlsx_export
from ..core import handle, paginate
from ..services import reports as svc

router = APIRouter()
SUP = ("supervisor",)
READERS = ("supervisor", "manager")


@router.get("/api/reports/preview")
async def preview(request: Request):
    def fn(ctx):
        out = svc.compute(ctx.db, ctx.query.get("type"), ctx.query.get("period"), ctx.query.get("scope"))
        if ctx.query.get("format") == "xlsx":
            ctx.audit("report_export", object_type=out["type"], object_id=f"{out['period_key']}:{out['scope']}",
                      summary=f"导出预览 {out['period_key']} {out['scope']}（未签发）")
            return xlsx_export.response(xlsx_export.report(ctx, out), "preview_" + core.now_dt().strftime("%Y%m%d_%H%M%S") + ".xlsx")
        ctx.audit("report_preview", object_type=out["type"], object_id=f"{out['period_key']}:{out['scope']}",
                  summary=f"预览 {out['period_key']} {out['scope']}")
        return out
    return await handle(request, fn, roles=SUP)


@router.post("/api/reports/publish")
async def publish(request: Request):
    return await handle(request, lambda ctx: svc.publish(ctx, ctx.body), roles=SUP, rate="write")


@router.get("/api/reports/published")
async def published_list(request: Request):
    def fn(ctx):
        q = ctx.query
        return paginate(ctx, svc.list_published(ctx, q.get("type"), q.get("period_key"), q.get("scope"),
                                                q.get("version")))
    return await handle(request, fn, roles=READERS)


@router.get("/api/reports/published/{report_no}")
async def published_detail(request: Request, report_no: str):
    def fn(ctx):
        out = svc.get_published(ctx, report_no, ctx.query.get("compare_to"))
        if ctx.query.get("format") == "xlsx":  # 导出的就是这个身份在页面上能看到的那份（管理人员看到的是去掉明细的版本）
            ctx.audit("report_export", object_type=out["type"], object_id=report_no, summary=f"导出正式报表 {report_no}")
            return xlsx_export.response(xlsx_export.report(ctx, out["snapshot"], out), report_no + ".xlsx")
        return out
    return await handle(request, fn, roles=READERS)
