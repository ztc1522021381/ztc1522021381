"""身份与会话：默认 4 个模拟身份；也可配置为账号口令（一人一号）或统一登录网关。Cookie 会话。"""
import secrets
from datetime import timedelta

from fastapi import APIRouter, Request

from .. import settings, users
from ..core import IDENTITIES, ApiError, handle, now_dt, now_iso, sha256_text, validation_error

router = APIRouter()

NAV = {
    "filler": ["workbench", "daily", "kb", "oa", "health", "help"],
    "supervisor": ["workbench", "daily", "report_preview", "published", "kb", "oa", "cleaning", "audit", "backup",
                   "health", "help"],
    "manager": ["workbench", "published", "kb", "health", "help"],
}
NAV_TEXT = {"workbench": "工作台", "daily": "日报", "report_preview": "报表预览与签发", "published": "正式报表",
            "kb": "制度", "oa": "办理记录", "cleaning": "清洗报告", "audit": "审计", "backup": "备份",
            "health": "系统健康", "help": "使用帮助"}
EXAMPLES = {
    "filler": ["补报 12 月 2 日的生产情况", "我 12 月 3 日的日报审核了吗", "日报必填哪些项？"],
    "supervisor": ["看 11 月 30 日到 12 月 6 日的周报", "哪一条线还有日报没通过审核？", "11 月月报里的计划完成率怎么算？"],
    "manager": ["查看最新正式周报", "查看 11 月正式月报", "计划完成率的口径是什么？"],
}


def revoke_session(db, session_sha, pending_status="cancelled_by_switch"):
    ts = now_iso()
    db.execute("UPDATE sessions SET revoked_at=? WHERE token_sha256=? AND revoked_at IS NULL", (ts, session_sha))
    db.execute("UPDATE pending_actions SET status=? WHERE session_sha256=? AND status='pending'",
               (pending_status, session_sha))
    db.execute("UPDATE conversations SET status='closed', updated_at=? WHERE session_sha256=? AND status='active'",
               (ts, session_sha))


@router.get("/api/auth/identities")
async def identities(request: Request):
    def fn(ctx):
        mode = settings.auth_mode()  # 账号与统一登录方式下不对外列出任何身份
        return {"items": [dict(v) for v in IDENTITIES.values()] if mode == "demo" else [], "auth_mode": mode}
    return await handle(request, fn, login=False)


def _fail(ctx, username, message, next_step):
    """登录失败：失败计数与审计先落库，再返回错误（否则会随回滚一起丢失）。"""
    ctx.audit("login_failed", "failed", "identity", str(username)[:40], "AUTH_REQUIRED", message)
    ctx.db.execute("COMMIT")
    raise ApiError("AUTH_REQUIRED", message, next_step)


def _account_identity(ctx):
    """账号口令或统一登录：核对后返回身份；失败时抛出错误。"""
    if settings.auth_mode() == "sso":
        username = (ctx.request.headers.get(settings.sso_header()) or "").strip().lower()
        if ctx.client_ip not in settings.sso_proxies() or not username:
            _fail(ctx, username or "-", "没有收到统一登录网关转来的身份。", "请从公司统一登录入口进入本系统。")
        ident = users.identity(ctx.db, username)
        if ident is None:
            _fail(ctx, username, f"统一登录账号 {username[:40]} 还没有在本系统登记角色。", "请联系系统维护人员登记后再试。")
        return {**ident, "must_change": False}
    username, password = ctx.body.get("username"), ctx.body.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        raise validation_error("username", "required", "请输入账号和口令。")
    row, problem = users.check_login(ctx.db, username, password)
    if row is None:
        _fail(ctx, username.strip().lower(), problem, "请核对后重试；忘记口令请联系系统维护人员重置。")
    return users.identity(ctx.db, row["username"])


@router.post("/api/auth/login")
async def login(request: Request):
    def fn(ctx):
        demo = settings.auth_mode() == "demo"
        account = None if demo else _account_identity(ctx)
        identity_id = ctx.body.get("identity_id") if demo else account["identity_id"]
        if demo and (not isinstance(identity_id, str) or identity_id not in IDENTITIES):
            raise ApiError("VALIDATION_ERROR", "没有这个身份，只能从 4 个模拟身份里选择。", "请回到登录页重新选择身份。",
                           {"fields": [{"field": "identity_id", "rule": "required", "message": "身份不在可选范围内。"}]},
                           audit={"action": "login_failed", "result": "failed", "object_type": "identity",
                                  "object_id": str(identity_id)[:40], "summary": "未知身份登录"})
        old = ctx.identity
        if ctx.session_sha:
            revoke_session(ctx.db, ctx.session_sha)
        ident = dict(IDENTITIES[identity_id]) if demo else account
        token = secrets.token_hex(32)
        now = now_dt()
        sha = sha256_text(token)
        ctx.db.execute("INSERT INTO sessions (token_sha256, identity_id, role, line_id, created_at, expires_at, client_ip)"
                       " VALUES (?,?,?,?,?,?,?)",
                       (sha, identity_id, ident["role"], ident["line_id"], now.isoformat(timespec="seconds"),
                        (now + timedelta(seconds=settings.SESSION_MAX_AGE)).isoformat(timespec="seconds"),
                        ctx.client_ip))
        ctx.identity, ctx.session_sha = ident, sha
        if old:
            ctx.audit("switch_identity", object_type="identity", object_id=identity_id,
                      summary=f"由 {old['name']} 切换为 {ident['name']}，旧会话与待确认项已作废")
        else:
            ctx.audit("login", object_type="identity", object_id=identity_id, summary=f"{ident['name']} 登录")
        ctx.set_cookie = token
        return {"identity": ident, "nav": _nav(ident["role"]), "examples": EXAMPLES[ident["role"]],
                "switched": bool(old), "auth_mode": settings.auth_mode()}
    return await handle(request, fn, login=False, rate="login")


def _nav(role):
    return [{"key": k, "label": NAV_TEXT[k]} for k in NAV[role]]


@router.post("/api/auth/logout")
async def logout(request: Request):
    def fn(ctx):
        revoke_session(ctx.db, ctx.session_sha, "cancelled")
        ctx.audit("logout", object_type="identity", object_id=ctx.identity_id, summary=f"{ctx.name} 退出")
        ctx.clear_cookie = True
        return {"logged_out": True}
    return await handle(request, fn, rate="write")


@router.get("/api/auth/me")
async def me(request: Request):
    return await handle(request, lambda ctx: {"identity": dict(ctx.identity), **ctx.identity, "nav": _nav(ctx.role),
                                              "examples": EXAMPLES[ctx.role], "auth_mode": settings.auth_mode()})


@router.post("/api/auth/password")
async def change_password(request: Request):
    """本人修改口令（仅账号口令方式）；修改后本人在其他设备上的登录全部失效。"""
    def fn(ctx):
        if settings.auth_mode() != "account":
            raise ApiError("INVALID_STATE", "当前登录方式下没有本地口令可改。", "统一登录的口令请到公司统一登录平台修改。")
        old, new = ctx.body.get("old_password"), ctx.body.get("new_password")
        row = users.get(ctx.db, ctx.identity_id)
        if not isinstance(old, str) or not users.verify_password(old, row["pw_hash"]):
            raise ApiError("VALIDATION_ERROR", "原口令不正确。", "请重新输入原口令。",
                           {"fields": [{"field": "old_password", "rule": "mismatch", "message": "原口令不正确。"}]},
                           audit={"action": "change_password", "result": "failed", "object_type": "identity",
                                  "object_id": ctx.identity_id, "summary": "修改口令失败：原口令不正确"})
        problem = users.password_problem(new, ctx.identity_id) or ("新口令不能和原口令相同。" if new == old else None)
        if problem:
            raise validation_error("new_password", "weak", problem)
        users.set_password(ctx.db, ctx.identity_id, new, must_change=False)
        ctx.db.execute("UPDATE sessions SET revoked_at=? WHERE identity_id=? AND token_sha256<>? AND revoked_at IS NULL",
                       (now_iso(), ctx.identity_id, ctx.session_sha))
        ctx.audit("change_password", object_type="identity", object_id=ctx.identity_id, summary=f"{ctx.name} 修改了口令")
        return {"changed": True}
    return await handle(request, fn, rate="login")
