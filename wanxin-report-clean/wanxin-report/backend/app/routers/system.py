"""系统类接口：健康、自检、口径配置、模式切换、审计查询与导出、备份与恢复。"""
import csv
import io
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from starlette.responses import Response

from .. import backup, core, llm, ops, settings
from ..core import ApiError, handle

router = APIRouter()
SUP = ("supervisor",)
AUDIT_COLS = ["id", "ts", "request_id", "trace_id", "identity_id", "role", "line_id", "action", "object_type",
              "object_id", "result", "code", "summary", "client_ip"]
MIN_FREE_BYTES = 200 * 1024 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _metrics() -> dict:
    return backup._setting("METRICS", "metrics", default={}) or {}


def _paging(query):
    def _int(name, default):
        try:
            return int(query.get(name) or default)
        except (TypeError, ValueError):
            return default
    return max(1, _int("page", 1)), min(200, max(1, _int("page_size", 50)))


def _db_item(mode: str, quick: str, free: int):
    """自检「运行库」项：WAL 模式、完整性检查、所在磁盘剩余空间，三样都正常才算通过。"""
    size = f"{free / 1024 ** 3:.1f} GB" if free >= 1024 ** 3 else f"{free / 1024 ** 2:.0f} MB"
    if mode != "wal":
        return False, f"运行库当前日志模式为 {mode}，请重启服务。"
    if quick != "ok":
        return False, "运行库完整性检查没有通过，请停止录入，并由生产主管在「备份」页用最近一份校验通过的备份恢复。"
    if free < MIN_FREE_BYTES:
        return False, f"运行库所在磁盘只剩 {size}（低于 200 MB），写入和备份可能失败，请尽快清理磁盘。"
    return True, f"运行库已启用 WAL 模式，完整性检查通过，所在磁盘剩余 {size}。"


def _backup_item():
    """自检「备份目录」项：可写、最近一次定时备份没有失败、最近一份备份没有超过定时间隔的 3 倍。"""
    bdir = backup.backup_dir()
    where = f"（备份目录：{bdir}）" if os.environ.get("WX_BACKUP_DIR", "").strip() else ""
    try:
        if settings.backup_key():
            where = "新备份加密保存。" + where
    except ValueError:
        return False, "备份口令 WX_BACKUP_KEY 少于 12 个字符，备份没有进行。请换成更长的口令并重启服务。"
    if not os.access(bdir, os.W_OK):
        return False, f"备份目录不可写，请检查目录权限。{where}"
    sched = backup.schedule_status()
    if sched.get("last_error"):
        return False, f"最近一次定时备份失败（{sched.get('last_error_at')}），请检查备份目录与磁盘空间后手动备份一次。{where}"
    if sched.get("copy_error"):
        return False, f"备份已生成，但复制到第二备份目录失败（{sched.get('copy_error_at')}），请检查 WX_BACKUP_COPY_DIR 指向的目录。{where}"
    files = backup._files()
    if not files:
        return False, f"备份目录里还没有任何备份，请手动备份一次。{where}"
    newest = datetime.strptime(files[0].name[10:25], "%Y%m%d_%H%M%S").replace(tzinfo=core.TZ)
    minutes = backup.interval_min()
    if (core.now_dt() - newest).total_seconds() > minutes * 60 * 3:
        return False, (f"最近一份备份停在 {newest.isoformat(timespec='seconds')}，已超过定时间隔（{minutes:g} 分钟）的 3 倍，"
                       f"定时备份可能没有在运行，请手动备份一次；之后仍不更新请重启服务。{where}")
    return True, f"备份目录可写，现有 {len(files)} 份备份，最近一份在 {newest.isoformat(timespec='seconds')}。{where}"


def _archive_item():
    """自检「审计归档」项：归档目录可写、最近一次归档没有失败。"""
    st = ops.archive_status()
    where = f"（归档目录：{ops.archive_dir()}）" if os.environ.get("WX_AUDIT_ARCHIVE_DIR", "").strip() else ""
    if st["error"]:
        return False, f"最近一次审计归档失败（{st['error_at']}），请检查归档目录是否存在、是否可写。{where}"
    if not os.access(ops.archive_dir(), os.W_OK):
        return False, f"审计归档目录不可写，请检查目录权限。{where}"
    if not st["count"]:
        return True, f"审计按日归档已开启；还没有满一天的审计记录，暂无归档文件。{where}"
    return True, f"审计已按日归档 {st['count']} 天，最近一天是 {st['last']}。{where}"


def _listen_item(argv, served=None):
    """自检「监听地址」项：实际监听地址取自启动参数（或服务器方式启动时的配置）。
    只监听本机算通过；对内网开放时，必须不是模拟身份，且账号口令方式要有 HTTPS。"""
    host = served
    for i, arg in enumerate(argv if served is None else ()):
        if arg == "--host" and i + 1 < len(argv):
            host = argv[i + 1]
        elif arg.startswith("--host="):
            host = arg[len("--host="):]
    if host is None:
        return True, "未能从启动参数确认监听地址（按启动脚本约定为 127.0.0.1）。"
    if host.strip("[]").lower() in LOOPBACK:
        return True, f"服务只监听本机地址 {host}:{settings.PORT}（取自启动参数）。"
    mode, tls = settings.auth_mode(), settings.tls_files() is not None
    if mode == "demo":
        return False, f"服务正监听在 {host}，本机以外的电脑可以访问；当前是免口令的模拟身份，请改回 127.0.0.1。"
    how = "账号口令登录" if mode == "account" else "统一登录"
    if mode == "account" and not tls and os.environ.get("WX_ALLOW_HTTP") != "1":
        return False, f"服务正监听在 {host}，使用{how}但没有启用 HTTPS，口令会在内网明文传输。"
    return True, f"服务对内网开放（{host}:{settings.PORT}），使用{how}，{'已启用 HTTPS' if tls else 'HTTPS 由前面的网关负责'}。"


@router.get("/api/health")
async def health(request: Request):
    def fn(ctx):
        try:
            ctx.db.execute("SELECT 1").fetchone()
            db = "ok"
        except Exception:
            db = "error"
        return {"status": "ok" if db == "ok" else "degraded", "service": "wx-report", "version": "1.0.0",
                "contract_version": "1.0.0", "db": db, "model": llm.get_mode(ctx.db),
                "cutoff_date": settings.CUTOFF, "auth_mode": settings.auth_mode()}
    return await handle(request, fn, login=False)


@router.get("/api/selfcheck")
async def selfcheck(request: Request):
    def fn(ctx):
        items = []

        def add(key, ok, message):
            items.append({"key": key, "ok": bool(ok), "message": message})

        try:
            mode = str(ctx.db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            quick = str(ctx.db.execute("PRAGMA quick_check").fetchone()[0]).lower()
            add("db_wal", *_db_item(mode, quick, shutil.disk_usage(settings.db_path().parent).free))
        except Exception:
            add("db_wal", False, "运行库检查没有完成（日志模式、完整性或磁盘空间读取失败），请重启服务后再看。")
        raw = backup._setting("raw_dir", "RAW_DIR")
        raw_count = sum(1 for p in Path(raw).rglob("*") if p.is_file() and not p.name.startswith(".")) if raw and Path(raw).is_dir() else 0
        add("raw_files", raw_count == 12, f"原件目录共 {raw_count} 个文件（应为 12 个）。")
        try:
            batches = ctx.db.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0]
        except Exception:
            batches = 0
        add("import", batches > 0, "三表已完成清洗导入。" if batches > 0 else "还没有导入批次，请重启服务触发首次导入。")
        try:
            add("backup_dir", *_backup_item())
        except Exception:
            add("backup_dir", False, "备份目录不可用，请检查该目录是否存在、是否有写入权限。")
        try:
            add("audit_archive", *_archive_item())
        except Exception:
            add("audit_archive", False, "审计归档目录不可用，请检查该目录是否存在、是否有写入权限。")
        dist = backup._setting("frontend_dist", "FRONTEND_DIST")
        has_dist = bool(dist) and (Path(dist) / "index.html").is_file()
        add("frontend_dist", has_dist, "工作台页面已就绪。" if has_dist else "没有找到工作台页面文件，请先构建前端页面。")
        m = llm.get_mode(ctx.db)
        add("model", True, f"模型模式：{m['mode']}。{m['message']}")
        add("listen_addr", *_listen_item(sys.argv, settings.served_host))
        return {"items": items}
    return await handle(request, fn)


@router.get("/api/config/metrics")
async def config_metrics(request: Request):
    return await handle(request, lambda ctx: {**_metrics(), "cutoff_date": settings.CUTOFF})


@router.post("/api/system/model-mode")
async def model_mode(request: Request):
    def fn(ctx):
        mode = (ctx.body or {}).get("mode")
        if mode not in ("mock", "auto"):
            raise ApiError("VALIDATION_ERROR", "模式只能是“模拟模式”或“自动”。", "请重新选择后再试。",
                           details={"fields": [{"field": "mode", "rule": "required", "message": "mode 只能取 mock 或 auto"}]})
        llm.set_mode(ctx.db, mode)
        ctx.audit("model_mode_switch", object_type="setting", object_id="model_mode",
                  summary="切换为模拟模式" if mode == "mock" else "切换为自动模式")
        return {"model": llm.get_mode(ctx.db)}
    return await handle(request, fn, roles=SUP, rate="write")


@router.get("/api/system/model-config")
async def model_config(request: Request):
    return await handle(request, lambda ctx: llm.config_view(), roles=SUP)


@router.post("/api/system/model-config")
async def model_config_set(request: Request):
    """页面上保存模型地址、模型名和密钥：写进本地 .env 并立即生效。密钥不回显，不进审计和日志。"""
    def fn(ctx):
        body = ctx.body or {}
        base_url, model, api_key = (str(body.get(k) or "").strip() for k in ("base_url", "model", "api_key"))
        fields = llm.check_config(base_url, model, api_key)
        if fields:
            raise ApiError("VALIDATION_ERROR", "模型配置没有保存：" + fields[0]["message"], "请改正后再保存。",
                           details={"fields": fields})
        try:
            llm.save_config(base_url, model, api_key)
        except OSError:
            raise ApiError("VALIDATION_ERROR", "模型配置没有保存：配置文件写不进去。", "请检查程序目录是否可写，或直接编辑 backend 目录下的 .env 文件。")
        llm.probe()  # 立刻试连一次（最多 3 秒），让页面马上知道能不能用
        ctx.audit("model_config_set", object_type="setting", object_id="model_config",
                  summary=f"更新模型配置：地址 {base_url}，模型 {model}，密钥{'已更换' if api_key else '未改动'}")
        return {"model": llm.get_mode(ctx.db), "config": llm.config_view()}
    return await handle(request, fn, roles=SUP, rate="write")


def _audit_where(query):
    where, args = [], []
    for field in ("identity_id", "action", "result"):
        v = (query.get(field) or "").strip()
        if v:
            where.append(f"{field}=?")
            args.append(v)
    f = (query.get("from") or "").strip()
    t = (query.get("to") or "").strip()
    if f:
        where.append("ts>=?")
        args.append(f + "T00:00:00+08:00" if len(f) == 10 else f)
    if t:
        where.append("ts<=?")
        args.append(t + "T23:59:59+08:00" if len(t) == 10 else t)
    return (" WHERE " + " AND ".join(where)) if where else "", args


@router.get("/api/audit")
async def audit_list(request: Request):
    def fn(ctx):
        page, size = _paging(ctx.query)
        where, args = _audit_where(ctx.query)
        total = ctx.db.execute("SELECT COUNT(*) FROM audit_log" + where, args).fetchone()[0]
        rows = ctx.db.execute("SELECT " + ", ".join(AUDIT_COLS) + " FROM audit_log" + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
                              args + [size, (page - 1) * size]).fetchall()
        return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": size}
    return await handle(request, fn, roles=SUP)


@router.get("/api/audit/export")
async def audit_export(request: Request):
    def fn(ctx):
        where, args = _audit_where(ctx.query)
        rows = ctx.db.execute("SELECT " + ", ".join(AUDIT_COLS) + " FROM audit_log" + where + " ORDER BY id", args).fetchall()
        ctx.audit("audit_export", object_type="audit", object_id="csv", summary=f"导出审计记录 {len(rows)} 条")
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow(AUDIT_COLS)
        for r in rows:
            writer.writerow(["" if r[c] is None else r[c] for c in AUDIT_COLS])
        name = "audit_" + datetime.now(core.TZ).strftime("%Y%m%d_%H%M%S") + ".csv"
        return Response(content=("﻿" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return await handle(request, fn, roles=SUP)


@router.get("/api/backups")
async def backups_list(request: Request):
    return await handle(request, lambda ctx: {"items": backup.list_backups()}, roles=SUP)


@router.get("/api/backups/retention")
async def backups_retention(request: Request):
    return await handle(request, lambda ctx: backup.retention(), roles=SUP)


@router.post("/api/backups/retention")
async def backups_retention_set(request: Request):
    def fn(ctx):
        days = (ctx.body or {}).get("days")
        if isinstance(days, bool) or days not in backup.RETENTION_CHOICES:
            raise ApiError("VALIDATION_ERROR", "保留时长只能从给出的几项里选。", "请重新选择后再试。",
                           details={"fields": [{"field": "days", "rule": "enum", "message": "days 只能取 0、30、90、180、365"}]})
        backup.set_retention_days(days)
        ctx.audit("backup_retention_set", object_type="setting", object_id="backup_retention",
                  summary="自动备份保留时长改为：" + ("一直保留" if days == 0 else f"{days} 天，到期后每天最新一份移入归档目录"))
        return backup.retention()
    return await handle(request, fn, roles=SUP, rate="write")


@router.post("/api/backups")
async def backups_create(request: Request):
    def fn(ctx):
        info = backup.create_backup("manual")
        ctx.audit("backup_create", object_type="backup", object_id=info["name"], summary="手动备份 " + info["name"])
        return info
    return await handle(request, fn, roles=SUP, rate="write")


@router.get("/api/backups/{name}/download")
async def backups_download(request: Request, name: str):
    def fn(ctx):
        path = backup.backup_dir() / name
        if not backup.NAME_RE.match(name) or not path.is_file():
            raise ApiError("NOT_FOUND", "没有找到这份备份。", "请刷新备份列表后重试。")
        ctx.audit("backup_download", object_type="backup", object_id=name, summary="下载备份 " + name)
        return Response(content=path.read_bytes(), media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return await handle(request, fn, roles=SUP)


@router.post("/api/backups/{name}/restore")
async def backups_restore(request: Request, name: str):
    def fn(ctx):
        if (ctx.body or {}).get("confirm") is not True:
            raise ApiError("CONFIRM_REQUIRED", "恢复备份会覆盖当前数据，需要先确认。", "请在弹窗里核对备份名称后点“确认恢复”。")
        # 恢复要整体替换运行库，必须在当前事务之外进行
        ctx.db.execute("COMMIT")
        try:
            pre = backup.restore(name)
        except ApiError as e:
            ctx.db.execute("BEGIN IMMEDIATE")
            if e.audit is None:
                e.audit = {"action": "backup_restore", "object_type": "backup", "object_id": name,
                           "summary": "恢复备份失败：" + e.code, "result": "failed"}
            raise
        ctx.db.execute("BEGIN IMMEDIATE")
        ctx.audit("backup_restore", object_type="backup", object_id=name,
                  summary=f"已从 {name} 恢复，恢复前另存 {pre['name']}，全部会话已作废")
        ctx.clear_cookie = True
        return {"restored": name, "pre_restore": pre, "sessions_revoked": True}
    return await handle(request, fn, roles=SUP, rate="write")
