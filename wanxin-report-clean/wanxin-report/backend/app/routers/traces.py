"""执行轨迹查询：只能查本身份自己的轨迹，生产主管可查全部。"""
import json

from fastapi import APIRouter, Request

from ..core import ApiError, handle

router = APIRouter()


def _paging(query):
    def _int(name, default):
        try:
            return int(query.get(name) or default)
        except (TypeError, ValueError):
            return default
    page = max(1, _int("page", 1))
    size = min(200, max(1, _int("page_size", 50)))
    return page, size


@router.get("/api/traces")
async def list_traces(request: Request):
    def fn(ctx):
        page, size = _paging(ctx.query)
        where, args = "", []
        if ctx.role != "supervisor":
            where, args = " WHERE identity_id=?", [ctx.identity_id]
        total = ctx.db.execute("SELECT COUNT(*) FROM traces" + where, args).fetchone()[0]
        rows = ctx.db.execute(
            "SELECT trace_id, identity_id, role, line_id, conversation_id, entry, intent, outcome, mode, started_at, trace_json "
            "FROM traces" + where + " ORDER BY started_at DESC, trace_id DESC LIMIT ? OFFSET ?",
            args + [size, (page - 1) * size]).fetchall()
        items = []
        for r in rows:
            item = {k: r[k] for k in ("trace_id", "identity_id", "role", "line_id", "conversation_id", "entry",
                                      "intent", "outcome", "mode", "started_at")}
            try:
                item["duration_ms"] = json.loads(r["trace_json"]).get("duration_ms")
            except Exception:
                item["duration_ms"] = None
            items.append(item)
        return {"items": items, "total": total, "page": page, "page_size": size}
    return await handle(request, fn)


@router.get("/api/traces/{trace_id}")
async def get_trace(request: Request, trace_id: str):
    def fn(ctx):
        row = ctx.db.execute("SELECT identity_id, trace_json FROM traces WHERE trace_id=?", (trace_id,)).fetchone()
        if row is not None and ctx.role != "supervisor" and row["identity_id"] != ctx.identity_id:
            raise ApiError("FORBIDDEN_ROLE", "只能查看自己身份的执行轨迹。", "请切换到生产主管身份查看全部轨迹。",
                           audit={"action": "access_denied", "object_type": "trace", "object_id": trace_id,
                                  "summary": "越权查看他人执行轨迹", "result": "denied"})
        if row is None:
            raise ApiError("NOT_FOUND", "没有找到这条执行轨迹。", "请从轨迹列表重新选择。")
        return json.loads(row["trace_json"])
    return await handle(request, fn)
