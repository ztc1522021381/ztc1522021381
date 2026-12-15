"""核心层：存储访问、响应信封、会话鉴权、审计、二次确认、OA 办理记录、执行轨迹、限流。"""
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from logging.handlers import RotatingFileHandler

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from . import settings

TZ = timezone(timedelta(hours=8))
logger = logging.getLogger("wx")
if not logger.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)
    logger.propagate = False

IDENTITIES = {
    "line_a": {"identity_id": "line_a", "role": "filler", "line_id": "A", "name": "A 线填报员"},
    "line_b": {"identity_id": "line_b", "role": "filler", "line_id": "B", "name": "B 线填报员"},
    "supervisor": {"identity_id": "supervisor", "role": "supervisor", "line_id": None, "name": "生产主管"},
    "manager": {"identity_id": "manager", "role": "manager", "line_id": None, "name": "管理人员"},
}
ROLE_TEXT = {"filler": "填报员", "supervisor": "生产主管", "manager": "管理人员"}

HTTP_STATUS = {
    "AUTH_REQUIRED": 401, "FORBIDDEN_ROLE": 403, "FORBIDDEN_LINE": 403, "OA_ROUTE_DENIED": 403,
    "HOST_NOT_ALLOWED": 403, "PASSWORD_CHANGE_REQUIRED": 403, "ORIGIN_NOT_ALLOWED": 403, "NOT_FOUND": 404, "INVALID_STATE": 409,
    "DUPLICATE_ACTION": 409, "PUBLISH_NO_CHANGE": 409, "PREVIEW_STALE": 409, "BACKUP_CHECKSUM_MISMATCH": 409,
    "CONFIRM_REQUIRED": 400, "CONFIRM_TOKEN_INVALID": 400, "INPUT_TOO_LONG": 413, "VALIDATION_ERROR": 422,
    "PERIOD_OUT_OF_RANGE": 422, "RATE_LIMITED": 429, "AUDIT_WRITE_FAILED": 500, "INTERNAL_ERROR": 500,
}

STEPS = [("auth", "会话鉴权"), ("injection_check", "提示词注入检测"), ("intent_route", "意图识别与工具路由"),
         ("tool_exec", "后端计算 / 制度检索"), ("permission_filter", "权限过滤"),
         ("generate", "模型生成或规则降级"), ("audit", "审计留痕")]


def now_dt() -> datetime:
    return datetime.now(TZ)


def now_iso() -> str:
    return now_dt().isoformat(timespec="seconds")


class _FileFormatter(logging.Formatter):
    """wx 日志器的行本身是带 ts 的 JSON，原样写入；其他日志器（uvicorn）的行补上 +08:00 时间与级别。"""

    def format(self, record):
        text = super().format(record)
        return text if record.name == "wx" else f"{now_iso()} {record.levelname} {text}"


def setup_file_log():
    """服务真实启动时调用：把 wx 与 uvicorn.error 两个日志器同时写入轮转文件。目录不可写只提示，不影响启动。"""
    if os.environ.get("WX_LOG_FILE") == "0":
        return None
    try:
        folder = settings.log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(str(folder / "wx_report.log"), encoding="utf-8",
                                      maxBytes=settings.env_int("WX_LOG_MAX_MB", 5) * 1024 * 1024,
                                      backupCount=settings.env_int("WX_LOG_KEEP", 10))
    except OSError as e:
        print(f"[日志] 日志目录不可写（{type(e).__name__}），本次运行的日志只输出到启动窗口，不写入文件。", flush=True)
        return None
    handler.setFormatter(_FileFormatter("%(message)s"))
    for name in ("wx", "uvicorn.error"):
        logging.getLogger(name).addHandler(handler)
    return handler


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def ratio(num, den) -> dict:
    """比率对象：先合计后相除，十进制四舍五入到两位小数；分母为 0 显示「不适用」。"""
    if num is None or den is None or den == 0:
        return {"value": None, "text": "不适用"}
    q = Decimal(int(num)) / Decimal(int(den))
    value = float(q.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
    text = f"{(q * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}%"
    return {"value": value, "text": text}


class ApiError(Exception):
    def __init__(self, code, message, next_step="", details=None, audit=None, oa=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.next_step = next_step
        self.details = details or {}
        self.audit = audit
        self.oa = oa


def validation_error(field, rule, message, next_step="请按提示修改后重试。"):
    return ApiError("VALIDATION_ERROR", message, next_step,
                    {"fields": [{"field": field, "rule": rule, "message": message}]})


# ---------------- 存储 ----------------
def connect() -> sqlite3.Connection:
    path = settings.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=5, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=5000")
    return db


_boot_lock = threading.Lock()


def bootstrap() -> None:
    """幂等：建表；无导入批次时离线清洗导入并生成 initial 备份。"""
    with _boot_lock:
        db = connect()
        try:
            db.executescript((settings.BACKEND_DIR / "app" / "schema.sql").read_text(encoding="utf-8"))
            count = db.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0]
            if count == 0:
                from . import importer
                importer.run_import(db)
                imported = True
            else:
                imported = False
        finally:
            db.close()
        if imported:
            from . import backup
            backup.create_backup("initial")


# ---------------- 限流 ----------------
_rate_lock = threading.Lock()
_rate_hits: dict = {}
_RATE_CONF = {"chat": ("RATE_CHAT_PER_MIN", 20), "write": ("RATE_WRITE_PER_MIN", 30), "login": ("RATE_LOGIN_PER_MIN", 30)}


def rate_reset() -> None:
    with _rate_lock:
        _rate_hits.clear()


def _rate_check(kind: str, key: str):
    env, default = _RATE_CONF[kind]
    limit = settings.env_int(env, default)
    now = time.monotonic()
    with _rate_lock:
        q = _rate_hits.setdefault((kind, key), deque())
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= limit:
            return max(1, int(60 - (now - q[0])) + 1)
        q.append(now)
    return None


# ---------------- 请求编号 ----------------
_seq_lock = threading.Lock()
_seq_state = {"key": None, "n": 0}


def _next_trace_id(db) -> str:
    day = now_dt().strftime("%Y%m%d")
    key = (day, str(settings.db_path()))
    with _seq_lock:
        if _seq_state["key"] != key:
            prefix = f"tr_{day}_"
            n1 = db.execute("SELECT MAX(CAST(substr(trace_id, 13) AS INTEGER)) FROM traces WHERE trace_id LIKE ?",
                            (prefix + "%",)).fetchone()[0] or 0
            n2 = db.execute("SELECT MAX(CAST(substr(trace_id, 13) AS INTEGER)) FROM audit_log WHERE trace_id LIKE ?",
                            (prefix + "%",)).fetchone()[0] or 0
            _seq_state["key"] = key
            _seq_state["n"] = max(n1, n2, _seq_state["n"] if _seq_state["key"] and _seq_state["key"][0] == day else 0)
        _seq_state["n"] += 1
        return f"tr_{day}_{_seq_state['n']:04d}"


# ---------------- 请求上下文 ----------------
class Ctx:
    def __init__(self, request, request_id):
        self.request = request
        self.db = None
        self.identity = None
        self.session_sha = None
        self.request_id = request_id
        self.trace_id = "tr_" + now_dt().strftime("%Y%m%d") + "_0000"
        self.client_ip = request.client.host if request.client else ""
        self.body = {}
        self.query = dict(request.query_params)
        self.set_cookie = None
        self.clear_cookie = False

    @property
    def identity_id(self):
        return self.identity["identity_id"] if self.identity else None

    @property
    def role(self):
        return self.identity["role"] if self.identity else None

    @property
    def line_id(self):
        return self.identity["line_id"] if self.identity else None

    @property
    def name(self):
        return self.identity["name"] if self.identity else "未登录"

    def audit(self, action, result="success", object_type=None, object_id=None, code=None, summary=""):
        fail = ApiError("AUDIT_WRITE_FAILED", "审计记录写入失败，本次操作已撤销，数据没有变化。",
                        "请稍后重试；若持续出现请联系系统维护人员检查审计存储。")
        if os.environ.get("WX_FAULT_AUDIT") == "1":
            raise fail
        try:
            self.db.execute(
                "INSERT INTO audit_log (ts, request_id, trace_id, identity_id, role, line_id, action, object_type,"
                " object_id, result, code, summary, client_ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (now_iso(), self.request_id, self.trace_id, self.identity_id, self.role, self.line_id, action,
                 object_type, object_id, result, code, (summary or "")[:500], self.client_ip))
        except sqlite3.Error:
            raise fail


def _envelope(ctx, ok, data=None, error=None):
    return {"ok": ok, "data": data, "error": error, "request_id": ctx.request_id,
            "trace_id": ctx.trace_id, "server_time": now_iso()}


def error_payload(code, message, next_step="", details=None):
    return {"code": code, "message": message, "next_step": next_step, "details": details or {}}


def plain_error_response(code, message, next_step="") -> JSONResponse:
    """网关层（白名单、未知路径）直接返回的信封。"""
    body = {"ok": False, "data": None, "error": error_payload(code, message, next_step),
            "request_id": "req_" + secrets.token_hex(8),
            "trace_id": "tr_" + now_dt().strftime("%Y%m%d") + "_0000", "server_time": now_iso()}
    return JSONResponse(body, status_code=HTTP_STATUS.get(code, 500))


def _load_session(ctx):
    token = ctx.request.cookies.get("wx_session")
    if not token:
        return
    sha = sha256_text(token)
    row = ctx.db.execute("SELECT * FROM sessions WHERE token_sha256=? AND revoked_at IS NULL AND expires_at>?",
                         (sha, now_iso())).fetchone()
    if not row:
        return
    if settings.auth_mode() == "demo":
        ident = dict(IDENTITIES[row["identity_id"]]) if row["identity_id"] in IDENTITIES else None
    else:  # 账号或统一登录：每次请求都核对账号仍然有效，停用后立即失效
        from . import users
        ident = users.identity(ctx.db, row["identity_id"])
        if ident and settings.auth_mode() == "sso":
            ident["must_change"] = False  # 统一登录不使用本地口令
    if ident:
        ctx.identity, ctx.session_sha = ident, sha


def _apply_cookies(ctx, resp):
    if ctx.set_cookie:
        resp.set_cookie("wx_session", ctx.set_cookie, max_age=settings.SESSION_MAX_AGE, path="/",
                        httponly=True, samesite="lax", secure=settings.cookie_secure())
    elif ctx.clear_cookie:
        resp.delete_cookie("wx_session", path="/", httponly=True, samesite="lax")
    return resp


_RETRY = object()


def _run(request, fn, login, roles, rate, raw):
    """查询类请求（GET）先按只读快照执行，不占写锁，别人正在写入时也不用排队；
    中途需要写入（如记审计）而与别的写入冲突时，整个请求改用写事务重跑一次。"""
    out = _run_once(request, fn, login, roles, rate, raw, request.method != "GET")
    return _run_once(request, fn, login, roles, rate, raw, True) if out is _RETRY else out


def _run_once(request, fn, login, roles, rate, raw, immediate):
    ctx = Ctx(request, "req_" + secrets.token_hex(8))
    started = time.perf_counter()
    db = None
    code = None
    try:
        try:
            if not settings.db_path().exists():
                bootstrap()
            db = connect()
            ctx.db = db
            ctx.trace_id = _next_trace_id(db)
            if raw is None:
                raise ApiError("INPUT_TOO_LONG", "提交的内容超过 16 KB 上限。", "请精简内容后重试。")
            if request.method in ("POST", "PUT"):
                if raw.strip():
                    ctype = request.headers.get("content-type", "")
                    if "application/json" not in ctype.lower():
                        raise validation_error("body", "required", "请求体只接受 JSON 格式。")
                    try:
                        ctx.body = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        raise validation_error("body", "required", "请求体不是合法的 JSON。")
                    if not isinstance(ctx.body, dict):
                        raise validation_error("body", "required", "请求体必须是 JSON 对象。")
            db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            _load_session(ctx)
            if rate:
                key = ctx.client_ip if rate == "login" else (ctx.session_sha or ctx.client_ip)
                wait = _rate_check(rate, key)
                if wait is not None:
                    raise ApiError("RATE_LIMITED", "操作太频繁了，请稍等一会儿再试。", f"请在 {wait} 秒后重试。",
                                   {"retry_after_s": wait},
                                   audit={"action": "rate_limited", "summary": f"{rate} 限流", "result": "denied"})
            if login and not ctx.identity:
                raise ApiError("AUTH_REQUIRED", "还没有登录，或登录已失效。", "请回到登录页选择一个身份后重试。")
            if login and ctx.identity.get("must_change") and not request.url.path.startswith("/api/auth/"):
                raise ApiError("PASSWORD_CHANGE_REQUIRED", "首次登录或口令被重置后，需要先修改口令。",
                               "请在弹出的窗口里设置新口令后再继续。")
            if roles and ctx.role not in roles:
                raise ApiError("FORBIDDEN_ROLE", f"当前身份是{ctx.name}，无权使用该功能。", "请切换到有权限的身份后重试。",
                               audit={"action": "access_denied", "object_type": "api",
                                      "object_id": request.url.path, "summary": "角色无权访问该接口"})
            result = fn(ctx)
            db.execute("COMMIT")
            if isinstance(result, Response):
                return _apply_cookies(ctx, result)
            return _apply_cookies(ctx, JSONResponse(_envelope(ctx, True, result)))
        except ApiError as e:
            if e.code == "AUDIT_WRITE_FAILED" and not immediate and os.environ.get("WX_FAULT_AUDIT") != "1":
                code = "RETRY_AS_WRITE"
                return _RETRY
            err = e
            if db is not None:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                if (e.audit or e.oa) and e.code != "AUDIT_WRITE_FAILED":
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        if e.oa and ctx.identity:
                            o = dict(e.oa)
                            oa_write(ctx, o["action"], o["object_type"], o["object_id"], o.get("from_status"),
                                     o.get("from_status"), result=o.get("result", "denied"), result_code=e.code,
                                     reason=o.get("reason"), message=o.get("message") or e.message,
                                     object_line=o.get("object_line"))
                        if e.audit:
                            a = dict(e.audit)
                            ctx.audit(a.get("action", "access_denied"), a.get("result", "denied"),
                                      a.get("object_type"), a.get("object_id"), e.code, a.get("summary") or e.message)
                        db.execute("COMMIT")
                    except ApiError as e2:
                        if db.in_transaction:
                            db.execute("ROLLBACK")
                        err = e2
                    except sqlite3.Error:
                        if db.in_transaction:
                            db.execute("ROLLBACK")
                        err = ApiError("AUDIT_WRITE_FAILED", "审计记录写入失败，本次操作已撤销，数据没有变化。",
                                       "请稍后重试；若持续出现请联系系统维护人员。")
            code = err.code
            body = _envelope(ctx, False, None, error_payload(err.code, err.message, err.next_step, err.details))
            resp = JSONResponse(body, status_code=HTTP_STATUS.get(err.code, 500))
            if err.code == "RATE_LIMITED":
                resp.headers["Retry-After"] = str(err.details.get("retry_after_s", 60))
            return resp
        except Exception as exc:  # 堆栈只进日志、不回显；只记异常类型与出错位置，不记异常消息（可能带出用户输入）
            if isinstance(exc, sqlite3.OperationalError) and not immediate:
                code = "RETRY_AS_WRITE"
                return _RETRY
            code = "INTERNAL_ERROR"
            stack = [f"{f.filename}:{f.lineno} {f.name}" for f in traceback.extract_tb(exc.__traceback__)]
            logger.error(json.dumps({"ts": now_iso(), "level": "error", "request_id": ctx.request_id,
                                     "path": request.url.path, "error": type(exc).__name__, "stack": stack},
                                    ensure_ascii=False))
            if db is not None and db.in_transaction:
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            body = _envelope(ctx, False, None, error_payload(
                "INTERNAL_ERROR", "系统内部出了点问题，本次操作没有生效。", "请稍后重试；若持续出现请联系系统维护人员。"))
            return JSONResponse(body, status_code=500)
    finally:
        if db is not None:
            db.close()
        logger.info(json.dumps({"ts": now_iso(), "level": "info", "request_id": ctx.request_id,
                                "trace_id": ctx.trace_id, "method": request.method, "path": request.url.path,
                                "identity_id": ctx.identity_id, "code": code,
                                "duration_ms": int((time.perf_counter() - started) * 1000)}, ensure_ascii=False))


async def handle(request, fn, *, login=True, roles=None, rate=None) -> Response:
    raw = b""
    if request.method in ("POST", "PUT"):
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > settings.MAX_BODY_BYTES:
            raw = None
        else:
            raw = await request.body()
            if len(raw) > settings.MAX_BODY_BYTES:
                raw = None
    return await run_in_threadpool(_run, request, fn, login, roles, rate, raw)


# ---------------- 二次确认 ----------------
def confirm_begin(ctx, action, object_type, object_id, payload, preview, conversation_id=None) -> dict:
    token = secrets.token_urlsafe(32)
    now = now_dt()
    expires = (now + timedelta(seconds=settings.CONFIRM_TTL_S)).isoformat(timespec="seconds")
    ctx.db.execute(
        "INSERT INTO pending_actions (confirm_token_sha256, session_sha256, identity_id, conversation_id, action,"
        " object_type, object_id, payload_sha256, payload_json, preview_json, status, created_at, expires_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?, 'pending', ?, ?)",
        (sha256_text(token), ctx.session_sha, ctx.identity_id, conversation_id, action, object_type, object_id,
         sha256_text(canonical(payload)), canonical(payload), json.dumps(preview, ensure_ascii=False),
         now.isoformat(timespec="seconds"), expires))
    return {"confirm_token": token, "expires_at": expires}


def confirm_consume(ctx, token, action, object_type, object_id, payload) -> dict:
    if not token or not isinstance(token, str):
        raise ApiError("CONFIRM_REQUIRED", "这一步需要先预览、再确认才会生效。", "请先查看预览，再点「确认」。")
    row = ctx.db.execute("SELECT * FROM pending_actions WHERE confirm_token_sha256=?",
                         (sha256_text(token),)).fetchone()
    ok = (row is not None and row["status"] == "pending" and row["session_sha256"] == ctx.session_sha
          and row["action"] == action and row["object_type"] == object_type and row["object_id"] == object_id
          and row["payload_sha256"] == sha256_text(canonical(payload)) and row["expires_at"] > now_iso())
    if not ok:
        raise ApiError("CONFIRM_TOKEN_INVALID", "确认凭据已失效（可能已过期、已用过、身份已切换或内容有变化）。",
                       "请重新预览后再确认。")
    ctx.db.execute("UPDATE pending_actions SET status='used', used_at=? WHERE confirm_token_sha256=?",
                   (now_iso(), row["confirm_token_sha256"]))
    return dict(row)


# ---------------- OA 路由与办理记录 ----------------
def oa_route_allowed(db, action, role, object_type) -> bool:
    return db.execute("SELECT 1 FROM oa_routes WHERE action=? AND actor_role=? AND object_type=?",
                      (action, role, object_type)).fetchone() is not None


def oa_obj(row) -> dict:
    return {"oa_id": row["oa_id"], "action": row["action"], "actor_id": row["actor_id"],
            "actor_role": row["actor_role"], "actor_line": row["actor_line"], "object_type": row["object_type"],
            "object_id": row["object_id"], "from_status": row["from_status"], "to_status": row["to_status"],
            "report_version": row["report_version"], "reason": row["reason"], "result": row["result"],
            "result_code": row["result_code"], "effective": bool(row["effective"]), "message": row["message"],
            "created_at": row["created_at"], "trace_id": row["trace_id"]}


def oa_write(ctx, action, object_type, object_id, from_status, to_status, result="success", result_code=None,
             reason=None, report_version=None, message="", object_line=None) -> dict:
    day = now_dt().strftime("%Y%m%d")
    n = ctx.db.execute("SELECT COUNT(*) FROM oa_records WHERE oa_id LIKE ?", (f"OA-{day}-%",)).fetchone()[0]
    oa_id = f"OA-{day}-{n + 1:04d}"
    if object_line is None and object_type == "daily" and len(str(object_id)) > 4 and str(object_id)[3] in "AB":
        object_line = str(object_id)[3]
    ctx.db.execute(
        "INSERT INTO oa_records (oa_id, action, actor_id, actor_role, actor_line, object_type, object_id, object_line,"
        " from_status, to_status, report_version, reason, result, result_code, effective, message, created_at, trace_id)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (oa_id, action, ctx.identity_id, ctx.role, ctx.line_id, object_type, str(object_id), object_line, from_status,
         to_status, report_version, reason, result, result_code, 1 if result == "success" else 0, message,
         now_iso(), ctx.trace_id))
    return oa_obj(ctx.db.execute("SELECT * FROM oa_records WHERE oa_id=?", (oa_id,)).fetchone())


# ---------------- 执行轨迹 ----------------
def current_mode(db) -> str:
    try:
        from . import llm
        return llm.get_mode(db)["mode"]
    except Exception:
        return "fallback"


class TraceBuilder:
    def __init__(self, ctx, entry="chat", conversation_id=None):
        self.ctx = ctx
        self.entry = entry
        self.conversation_id = conversation_id
        self.started_at = now_iso()
        self._t0 = time.perf_counter()
        self._last = self._t0
        self._steps = {}

    def step(self, key, status="ok", summary="", refs=None, mode="rule", duration_ms=None):
        now = time.perf_counter()
        if duration_ms is None:
            duration_ms = int((now - self._last) * 1000)
        self._last = now
        self._steps[key] = {"status": status, "duration_ms": int(duration_ms), "summary": summary,
                            "refs": list(refs or []), "mode": mode}

    def finish(self, intent, outcome, mode="fallback", llm_calls=0, tokens=None) -> dict:
        ctx = self.ctx
        if "audit" not in self._steps:
            self.step("audit", "ok", "已写入审计与轨迹")
        steps = []
        for seq, (key, name) in enumerate(STEPS, start=1):
            s = self._steps.get(key) or {"status": "skipped", "duration_ms": 0, "summary": "本步骤未执行",
                                         "refs": [], "mode": "rule"}
            steps.append({"seq": seq, "key": key, "name": name, **s})
        trace = {"trace_id": ctx.trace_id, "conversation_id": self.conversation_id, "identity_id": ctx.identity_id,
                 "role": ctx.role, "line_id": ctx.line_id, "entry": self.entry, "intent": intent, "outcome": outcome,
                 "mode": mode, "started_at": self.started_at,
                 "duration_ms": int((time.perf_counter() - self._t0) * 1000), "llm_calls": llm_calls,
                 "tokens": tokens or {"prompt": 0, "completion": 0}, "steps": steps}
        ctx.db.execute(
            "INSERT OR REPLACE INTO traces (trace_id, identity_id, role, line_id, conversation_id, entry, intent,"
            " outcome, mode, started_at, trace_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ctx.trace_id, ctx.identity_id, ctx.role, ctx.line_id, self.conversation_id, self.entry, intent, outcome,
             mode, self.started_at, json.dumps(trace, ensure_ascii=False)))
        return trace


def simple_trace(ctx, intent, outcome, summary, refs=None) -> dict:
    """写接口（非对话入口）的 7 步轨迹。"""
    tb = TraceBuilder(ctx, entry="api")
    tb.step("auth", "ok", f"{ctx.name}（{ctx.identity_id}）")
    tb.step("injection_check", "skipped", "表单接口，无自由文本指令")
    tb.step("intent_route", "ok", f"接口直达：{intent}")
    tb.step("tool_exec", "ok", summary, refs=refs)
    tb.step("permission_filter", "ok", "按会话身份完成行级过滤")
    tb.step("generate", "skipped", "表单接口，不调用模型")
    tb.step("audit", "ok", "已写入审计与轨迹")
    return tb.finish(intent, outcome, mode=current_mode(ctx.db))


def paginate(ctx, items: list) -> dict:
    try:
        page = max(1, int(ctx.query.get("page", 1)))
        size = min(200, max(1, int(ctx.query.get("page_size", 50))))
    except (TypeError, ValueError):
        raise validation_error("page", "non_negative_int", "分页参数必须是正整数。")
    return {"items": items[(page - 1) * size: page * size], "total": len(items), "page": page, "page_size": size}
