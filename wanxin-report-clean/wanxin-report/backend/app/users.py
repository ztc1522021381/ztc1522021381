"""账号（一人一号）：口令只存加盐散列；账号由维护人员在服务器上用命令行管理。

用法（在 backend 目录下，用包内的 Python）：
  python -m app.users list
  python -m app.users add <账号> --name <姓名> --role filler|supervisor|manager [--line A|B] [--no-password]
  python -m app.users passwd <账号>      重置口令（打印一次性初始口令，下次登录必须修改）
  python -m app.users disable|enable|unlock <账号>
"""
import argparse
import hashlib
import hmac
import re
import secrets
import sys
from datetime import timedelta

from . import core

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.@-]{1,63}$")
ITERATIONS = 200_000
MAX_FAILS = 5
LOCK_MINUTES = 15
BAD_LOGIN = "账号或口令不正确。"


def hash_password(password: str, salt: str | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations).hex()
    return f"pbkdf2_sha256${iterations}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, _ = stored.split("$")
        return hmac.compare_digest(hash_password(password, salt, int(iterations)), stored)
    except (ValueError, AttributeError):
        return False


def password_problem(password, username: str = "") -> str | None:
    """口令规则：8 到 64 位，同时有字母和数字，不能和账号相同。合规返回 None。"""
    if not isinstance(password, str) or not 8 <= len(password) <= 64:
        return "口令长度需要 8 到 64 位。"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "口令需要同时包含字母和数字。"
    if password.lower() == (username or "").lower():
        return "口令不能和账号相同。"
    return None


def get(db, username):
    return db.execute("SELECT * FROM users WHERE username=?", (str(username or "").strip().lower(),)).fetchone()


def identity(db, username):
    """有效账号对应的身份（与模拟身份同一结构）；账号不存在或已停用返回 None。"""
    u = get(db, username)
    if u is None or not u["active"]:
        return None
    return {"identity_id": u["username"], "role": u["role"], "line_id": u["line_id"], "name": u["name"],
            "must_change": bool(u["must_change"]) and bool(u["pw_hash"])}


def create(db, username, name, role, line_id=None, password=None) -> None:
    username = str(username or "").strip().lower()
    if not USERNAME_RE.match(username) or username in core.IDENTITIES:
        raise ValueError("账号只能用小写字母、数字和 _ . @ -，长度 2 到 64 位，且不能与模拟身份同名。")
    if role not in core.ROLE_TEXT:
        raise ValueError("角色只能是 filler（填报员）、supervisor（生产主管）、manager（管理人员）。")
    if (role == "filler") != (line_id in ("A", "B")):
        raise ValueError("填报员必须指定产线 A 或 B，其他角色不指定产线。")
    if not str(name or "").strip():
        raise ValueError("请填写姓名。")
    if get(db, username):
        raise ValueError("这个账号已经存在。")
    ts = core.now_iso()
    db.execute("INSERT INTO users (username, name, role, line_id, pw_hash, must_change, created_at, updated_at)"
               " VALUES (?,?,?,?,?,1,?,?)",
               (username, str(name).strip(), role, line_id, hash_password(password) if password else "", ts, ts))


def set_password(db, username, password, must_change: bool) -> None:
    db.execute("UPDATE users SET pw_hash=?, must_change=?, failed_count=0, locked_until=NULL, updated_at=?"
               " WHERE username=?", (hash_password(password), 1 if must_change else 0, core.now_iso(), username))


def check_login(db, username, password):
    """核对口令。返回 (账号行, 错误提示)；连续输错 5 次锁定 15 分钟。失败计数由本函数写入，调用方负责提交。"""
    u = get(db, username)
    if u is None or not u["active"] or not u["pw_hash"]:
        hash_password(str(password or ""), "00" * 16)  # 账号不存在时也做一次散列，响应时间不泄露账号是否存在
        return None, BAD_LOGIN
    now = core.now_iso()
    if u["locked_until"] and u["locked_until"] > now:
        return None, f"这个账号因连续输错口令已被锁定，请 {LOCK_MINUTES} 分钟后再试，或请维护人员解锁。"
    if isinstance(password, str) and verify_password(password, u["pw_hash"]):
        db.execute("UPDATE users SET failed_count=0, locked_until=NULL WHERE username=?", (u["username"],))
        return u, None
    fails = u["failed_count"] + 1
    locked = (core.now_dt() + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds") if fails >= MAX_FAILS else None
    db.execute("UPDATE users SET failed_count=?, locked_until=? WHERE username=?",
               (0 if locked else fails, locked, u["username"]))
    return None, BAD_LOGIN


# ---------------- 命令行 ----------------
def _audit(db, username, summary):
    db.execute("INSERT INTO audit_log (ts, request_id, trace_id, identity_id, role, line_id, action, object_type,"
               " object_id, result, code, summary, client_ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (core.now_iso(), "req_cli", None, "system", None, None, "user_admin", "user", username, "success", None,
                summary, ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.users", description="账号管理（在服务器上执行）")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("list", help="列出全部账号")
    a = sp.add_parser("add", help="新建账号，打印一次性初始口令")
    a.add_argument("username")
    a.add_argument("--name", required=True)
    a.add_argument("--role", required=True, choices=sorted(core.ROLE_TEXT))
    a.add_argument("--line", choices=("A", "B"))
    a.add_argument("--no-password", action="store_true", help="只给统一登录用，不设本地口令")
    for cmd, text in (("passwd", "重置口令"), ("disable", "停用"), ("enable", "启用"), ("unlock", "解除锁定")):
        sp.add_parser(cmd, help=text).add_argument("username")
    args = ap.parse_args(argv)
    core.bootstrap()
    db = core.connect()
    try:
        if args.cmd == "list":
            rows = db.execute("SELECT * FROM users ORDER BY username").fetchall()
            for u in rows:
                state = "停用" if not u["active"] else ("锁定中" if (u["locked_until"] or "") > core.now_iso() else "正常")
                print(f"{u['username']}\t{u['name']}\t{core.ROLE_TEXT[u['role']]}\t{u['line_id'] or '-'}\t{state}"
                      f"\t{'仅统一登录' if not u['pw_hash'] else ('待改口令' if u['must_change'] else '已设口令')}")
            print(f"共 {len(rows)} 个账号。")
            return 0
        username = args.username.strip().lower()
        db.execute("BEGIN IMMEDIATE")
        if args.cmd == "add":
            initial = None if args.no_password else secrets.token_urlsafe(9) + "7a"
            create(db, username, args.name, args.role, args.line, initial)
            _audit(db, username, f"新建账号：{args.name}（{core.ROLE_TEXT[args.role]}{' ' + args.line + ' 线' if args.line else ''}）")
            db.execute("COMMIT")
            print(f"已新建账号 {username}。" + (f"\n一次性初始口令：{initial}\n请当面转交本人，首次登录后必须修改。" if initial
                                             else "该账号没有本地口令，只能通过统一登录进入。"))
            return 0
        if get(db, username) is None:
            raise ValueError("没有这个账号。")
        if args.cmd == "passwd":
            initial = secrets.token_urlsafe(9) + "7a"
            set_password(db, username, initial, must_change=True)
            db.execute("UPDATE sessions SET revoked_at=? WHERE identity_id=? AND revoked_at IS NULL", (core.now_iso(), username))
            _audit(db, username, "重置口令，原有登录已全部失效")
            print(f"已重置 {username} 的口令。\n一次性初始口令：{initial}\n请当面转交本人，登录后必须修改。")
        elif args.cmd == "unlock":
            db.execute("UPDATE users SET failed_count=0, locked_until=NULL WHERE username=?", (username,))
            _audit(db, username, "解除锁定")
            print(f"已解除 {username} 的锁定。")
        else:
            active = 1 if args.cmd == "enable" else 0
            db.execute("UPDATE users SET active=?, updated_at=? WHERE username=?", (active, core.now_iso(), username))
            if not active:
                db.execute("UPDATE sessions SET revoked_at=? WHERE identity_id=? AND revoked_at IS NULL",
                           (core.now_iso(), username))
            _audit(db, username, "启用账号" if active else "停用账号，原有登录已全部失效")
            print(f"已{'启用' if active else '停用'} {username}。")
        db.execute("COMMIT")
        return 0
    except ValueError as e:
        if db.in_transaction:
            db.execute("ROLLBACK")
        print(f"[错误] {e}")
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
