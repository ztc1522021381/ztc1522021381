"""对话入口、待确认动作确认/取消、工具注册表。"""
from fastapi import APIRouter, Request

from app.core import handle
from app.agent import harness, registry

router = APIRouter()


@router.post("/api/chat")
async def chat(request: Request):
    return await handle(request, harness.chat_turn, rate="chat")


@router.post("/api/chat/confirm")
async def chat_confirm(request: Request):
    return await handle(request, harness.chat_confirm, rate="chat")


@router.get("/api/tools")
async def tools(request: Request):
    return await handle(request, lambda ctx: {"items": registry.tools_for(ctx.role)})
