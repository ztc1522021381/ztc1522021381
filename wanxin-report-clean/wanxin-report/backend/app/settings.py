"""集中配置：路径、环境变量、口径与制度清单。路径函数每次调用即时读取环境变量。"""
import json
import os
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
VERSION = "1.0.0"
CONTRACT_VERSION = "1.0.0"
SERVICE = "wx-report"

METRICS = json.loads((BACKEND_DIR / "config" / "metrics.json").read_text(encoding="utf-8"))
KB_MANIFEST = json.loads((BACKEND_DIR / "config" / "kb_manifest.json").read_text(encoding="utf-8"))
DATA_START = METRICS["data_start"]


def _cutoff() -> str:
    """统计截止日：默认取口径配置；增量导入了更晚的数据后，用 WX_CUTOFF 往后延（重启生效，不能早于默认值）。"""
    raw = (os.environ.get("WX_CUTOFF") or "").strip()
    try:
        if raw and date.fromisoformat(raw).isoformat() == raw and raw >= METRICS["cutoff_date"]:
            return raw
    except ValueError:
        pass
    return METRICS["cutoff_date"]


CUTOFF = _cutoff()


def _port() -> int:
    """监听端口，默认 8000；手动启动时可用环境变量 WX_PORT 改（须与 uvicorn 的 --port 一致）。"""
    try:
        value = int(os.environ.get("WX_PORT", "").strip() or 8000)
    except ValueError:
        return 8000
    return value if 1024 <= value <= 65535 else 8000


PORT = _port()
ALLOWED_HOSTS = (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
SAME_ORIGINS = (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
DEV_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
MAX_BODY_BYTES = 16 * 1024
SESSION_MAX_AGE = 28800
CONFIRM_TTL_S = 300


def env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, "").strip() or default)
        return value if value > 0 else default
    except ValueError:
        return default


def data_dir() -> Path:
    return Path(os.environ.get("WX_DATA_DIR") or (ROOT_DIR / "data"))


def db_path() -> Path:
    return data_dir() / "wx_report.db"


def backup_dir() -> Path:
    """备份目录，默认在运行库目录下；WX_BACKUP_DIR 可指到另一块盘。"""
    custom = (os.environ.get("WX_BACKUP_DIR") or "").strip()
    return Path(custom) if custom else data_dir() / "backups"


def backup_copy_dir():
    """第二备份目录（WX_BACKUP_COPY_DIR）：每次备份完成后再复制一份过去；不设则不复制。"""
    custom = (os.environ.get("WX_BACKUP_COPY_DIR") or "").strip()
    return Path(custom) if custom else None


def log_dir() -> Path:
    """日志目录，默认在运行库目录下；可用 WX_LOG_DIR 改。"""
    custom = (os.environ.get("WX_LOG_DIR") or "").strip()
    return Path(custom) if custom else data_dir() / "logs"


def export_dir() -> Path:
    return data_dir() / "exports"


def raw_dir() -> Path:
    return Path(os.environ.get("WX_RAW_DIR") or (ROOT_DIR / "data" / "raw"))


def env_file() -> Path:
    """页面上保存模型配置时写入的本地 .env：仓库根目录已有 .env 就写它（启动脚本先读它），否则写 backend 目录下的 .env。"""
    custom = (os.environ.get("WX_ENV_FILE") or "").strip()
    if custom:
        return Path(custom)
    root = ROOT_DIR / ".env"
    return root if root.exists() else BACKEND_DIR / ".env"


def frontend_dist() -> Path:
    return Path(os.environ.get("FRONTEND_DIST") or (ROOT_DIR / "frontend" / "dist"))


def _csv(name: str) -> list:
    return [x.strip().lower() for x in (os.environ.get(name) or "").split(",") if x.strip()]


def allowed_hosts() -> tuple:
    """允许的访问地址：本机两个地址，加上 WX_ALLOWED_HOSTS 里登记的内网地址或域名（带不带端口都认）。"""
    extra = []
    for h in _csv("WX_ALLOWED_HOSTS"):
        extra += [h] if ":" in h else [h, f"{h}:{PORT}"]
    return ALLOWED_HOSTS + tuple(extra)


def allowed_origins() -> tuple:
    extra = tuple(f"{s}://{h}" for h in allowed_hosts()[len(ALLOWED_HOSTS):] for s in ("http", "https"))
    base = SAME_ORIGINS + tuple(o.replace("http://", "https://") for o in SAME_ORIGINS) + extra
    return base + DEV_ORIGINS if os.environ.get("WX_DEV") == "1" else base


# ---------------- 登录方式与对内网开放 ----------------
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def auth_mode() -> str:
    """登录方式：demo 模拟身份（默认，免口令，只限本机）、account 账号口令、sso 统一登录网关。写错时按 account 处理。"""
    v = (os.environ.get("WX_AUTH_MODE") or "demo").strip().lower()
    return v if v in ("demo", "account", "sso") else "account"


def bind_host() -> str:
    return (os.environ.get("WX_HOST") or "127.0.0.1").strip()


def is_loopback(host: str) -> bool:
    return (host or "").strip("[]").lower() in LOOPBACK


def tls_files():
    """HTTPS 证书与私钥文件（WX_TLS_CERT、WX_TLS_KEY，PEM 格式）；两项都配置才启用。"""
    cert, key = (os.environ.get("WX_TLS_CERT") or "").strip(), (os.environ.get("WX_TLS_KEY") or "").strip()
    return (cert, key) if cert and key else None


def cookie_secure() -> bool:
    return tls_files() is not None or os.environ.get("WX_COOKIE_SECURE") == "1"


def sso_header() -> str:
    return (os.environ.get("WX_SSO_HEADER") or "X-Remote-User").strip()


def sso_proxies() -> list:
    return _csv("WX_SSO_TRUSTED_PROXIES") or ["127.0.0.1", "::1"]


def exposure_problems(host: str) -> list:
    """对本机以外开放前必须满足的条件；返回不满足的原因（空列表表示可以启动）。"""
    out = []
    tls = tls_files()
    if tls:
        out += [f"找不到 HTTPS 文件：{p}" for p in tls if not Path(p).is_file()]
    try:
        backup_key()
    except ValueError:
        out.append("备份口令 WX_BACKUP_KEY 少于 12 个字符。请换成更长的口令，或删掉这一项（不加密）。")
    if is_loopback(host):
        return out
    mode = auth_mode()
    if mode == "demo":
        out.append("当前是免口令的模拟身份，不能对本机以外开放。请先设置 WX_AUTH_MODE=account（账号口令）或 sso（统一登录）。")
    if mode == "account" and not tls and os.environ.get("WX_ALLOW_HTTP") != "1":
        out.append("账号口令登录对内网开放时必须启用 HTTPS（配置 WX_TLS_CERT 与 WX_TLS_KEY）；"
                   "如果 HTTPS 由前面的网关负责，请设置 WX_ALLOW_HTTP=1。")
    if not _csv("WX_ALLOWED_HOSTS"):
        out.append("请在 WX_ALLOWED_HOSTS 里登记同事访问时使用的地址或域名（例如 192.168.1.20,report.wanxin.local）。")
    return out


def kb_manifest() -> dict:
    """制度清单：每次现读，增量导入时改了清单不用重启。"""
    return json.loads((BACKEND_DIR / "config" / "kb_manifest.json").read_text(encoding="utf-8"))


def backup_key():
    """备份口令（WX_BACKUP_KEY）：设置后新备份加密保存。没设置返回 None；少于 12 个字符视为配置错误。"""
    raw = (os.environ.get("WX_BACKUP_KEY") or "").strip()
    if not raw:
        return None
    if len(raw) < 12:
        raise ValueError("WX_BACKUP_KEY")
    return raw.encode("utf-8")


def alert_webhook() -> str:
    url = (os.environ.get("WX_ALERT_WEBHOOK") or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


served_host = None  # 由 app.serve 启动时写入实际监听地址，供自检显示
