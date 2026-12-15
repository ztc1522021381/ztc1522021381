"""万新电气生产运营报表智能体 · 后端入口：单端口托管接口与工作台页面。"""
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import FileResponse, HTMLResponse, Response

import threading

from . import backup, core, ops, settings
from .routers import auth, chat, daily, kb, reports, system, traces

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
FRIENDLY_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>万新电气生产运营报表</title></head>
<body style="font-family:'Segoe UI','Microsoft YaHei',sans-serif;background:#F3F3F3;padding:48px">
<div style="max-width:560px;margin:auto;background:#fff;border:1px solid #e5e5e5;border-radius:8px;padding:24px">
<h2>后端服务已启动，但还没有找到工作台页面</h2>
<p>发生了什么：没有找到前端构建产物 <code>frontend/dist</code>。</p>
<p>下一步：请先运行 <code>scripts\\build_frontend.bat</code> 构建页面，或向交付方索取带页面的完整包，然后刷新本页。</p>
<p>接口健康检查：<a href="/api/health">/api/health</a></p></div></body></html>"""


@asynccontextmanager
async def lifespan(_app):
    core.setup_file_log()
    core.bootstrap()
    try:
        backup.create_backup("startup")
        backup.start_scheduler()
    except Exception as e:  # 备份失败不阻断启动，自检接口会给出提示
        core.logger.error(json.dumps({"ts": core.now_iso(), "level": "error", "event": "startup_backup_failed",
                                      "error": type(e).__name__}))
        backup._schedule.update(last_error=type(e).__name__, last_error_at=core.now_iso())
        ops.system_audit("backup_failed", "failed", f"启动备份失败（{type(e).__name__}）", "backup", "startup")
        threading.Thread(target=ops.alert, args=("backup_failed", "启动时备份失败，请检查备份目录、磁盘空间与备份口令配置。"),
                         daemon=True).start()

    def _startup_ops():
        try:
            backup.flush_pruned()
            ops.tick(backup.backup_dir())
        except Exception:
            pass
        if settings.alert_webhook():
            ops.alert("service_start", "服务已启动。", "info")
    threading.Thread(target=_startup_ops, name="wx-startup-ops", daemon=True).start()
    try:
        from . import llm
        llm.probe()
    except Exception:  # 探测失败不阻断启动，按规则模式运行
        pass
    yield
    if settings.alert_webhook():
        ops.alert("service_stop", "服务已停止（正常退出）。", "info")


app = FastAPI(title="wx-report", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def gateway(request: Request, call_next):
    """网关层：Host 白名单、写接口来源校验；开发模式下放开本机 5173。"""
    host = (request.headers.get("host") or "").lower()
    if host not in settings.allowed_hosts():
        return core.plain_error_response("HOST_NOT_ALLOWED", "访问地址不在允许范围内。",
                                         f"请用 {'https' if settings.tls_files() else 'http'}://127.0.0.1:{settings.PORT}"
                                         " 或维护人员登记的内网地址打开本系统。")
    origin = request.headers.get("origin")
    allowed = settings.allowed_origins()
    dev_cors = origin is not None and origin in settings.DEV_ORIGINS and origin in allowed
    if request.method == "OPTIONS" and dev_cors:
        response = Response(status_code=204)
    elif request.method in WRITE_METHODS and origin is not None and origin not in allowed:
        return core.plain_error_response("ORIGIN_NOT_ALLOWED", "请求来源不在允许范围内。",
                                         f"请直接在 http://127.0.0.1:{settings.PORT} 的页面里操作。")
    else:
        response = await call_next(request)
    if dev_cors:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Headers"] = "content-type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, OPTIONS"
        response.headers["Vary"] = "Origin"
    return response


for _module in (system, auth, daily, reports, kb, traces, chat):
    app.include_router(_module.router)


def _not_found():
    return core.plain_error_response("NOT_FOUND", "没有这个接口或页面。", "请核对地址，或回到首页重新进入。")


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def api_not_found(rest: str):
    return _not_found()


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api"):
        return _not_found()
    return HTMLResponse("<h3>没有找到这个页面，请回到首页。</h3>", status_code=exc.status_code)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return core.plain_error_response("INTERNAL_ERROR", "系统内部出了点问题，本次操作没有生效。", "请稍后重试。")


@app.get("/{path:path}")
async def frontend(path: str):
    dist = settings.frontend_dist()
    index = dist / "index.html"
    if not index.is_file():
        return HTMLResponse(FRIENDLY_PAGE)
    if path:
        target = (dist / path).resolve()
        if target.is_file() and dist.resolve() in target.parents:
            return FileResponse(str(target))
    return FileResponse(str(index), headers={"Cache-Control": "no-cache"})
