"""制度接口：有权查阅的现行制度列表与条款。"""
from fastapi import APIRouter, Request

from ..core import handle
from ..services import kb

router = APIRouter()


@router.get("/api/kb/docs")
async def kb_docs(request: Request):
    def fn(ctx):
        items = kb.list_docs(ctx.db, ctx.role)
        ctx.audit("kb_view", object_type="kb", object_id="list", summary=f"查看制度列表，共 {len(items)} 份")
        return {"items": items}
    return await handle(request, fn)


@router.get("/api/kb/docs/{doc_id}")
async def kb_doc(request: Request, doc_id: str):
    def fn(ctx):
        data = kb.get_doc(ctx.db, ctx.role, doc_id)
        ctx.audit("kb_view", object_type="kb", object_id=f"{doc_id}@{data['doc']['version']}",
                  summary=f"查看制度 {doc_id} {data['doc']['version']}")
        return data
    return await handle(request, fn)
