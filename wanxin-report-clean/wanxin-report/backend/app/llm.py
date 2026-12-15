"""模型适配层：通用 Chat Completions 兼容接口，live / mock / fallback 三模式。

密钥只从环境变量 LLM_API_KEY 读取，不入库、不写日志、不回显。
页面「模型设置」保存时把它写进本机的 .env（与手工编辑 .env 是同一种注入方式），并更新当前进程的环境变量。
"""
from __future__ import annotations

import os
import re
import threading
import time

from . import core, settings

_RETRY_AFTER_S = 60
_lock = threading.Lock()
_state = {"ok": None, "reason": None, "last_check_at": None, "fail_mono": 0.0}

_MESSAGES = {
    "FORCED_MOCK": "当前为模拟模式，不连接外部模型，数字仍为真实计算。",
    "NO_KEY": "未配置模型密钥，已使用规则模式。",
    "BAD_KEY": "模型密钥无效，已切换为规则模式，数字不受影响。",
    "NETWORK": "模型暂不可用，已切换为规则模式，数字不受影响。",
    "TIMEOUT": "模型响应超时，已切换为规则模式，数字不受影响。",
    None: "模型连接正常。",
}


def _base_url() -> str:
    return (os.environ.get("LLM_BASE_URL") or "https://api.deepseek.com").rstrip("/")


def _model() -> str:
    return os.environ.get("LLM_MODEL") or "deepseek-chat"


def _timeout() -> float:
    try:
        v = float(os.environ.get("LLM_TIMEOUT_S") or 8)
        return v if v > 0 else 8.0
    except ValueError:
        return 8.0


def _key() -> str:
    value = (os.environ.get("LLM_API_KEY") or "").strip()
    return "" if value == _PLACEHOLDER else value  # 示例文件里的占位值不算已配置


_PLACEHOLDER = "your_api_key_here"
# 三项都只接受不含空格、引号和命令行特殊符号的写法：值会原样写进 .env，由启动脚本逐行读取
_URL_RE = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~\-/]*)?$")
_KEY_RE = re.compile(r"^[A-Za-z0-9._\-]{8,200}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/\-]{1,80}$")


def config_view() -> dict:
    """页面「模型设置」显示用：地址、模型名、是否已有密钥。从不返回密钥本身。"""
    return {"base_url": _base_url(), "model": _model(), "key_set": bool(_key()),
            "forced_mock": os.environ.get("WX_FORCE_MOCK") == "1", "env_file": str(settings.env_file())}


def check_config(base_url: str, model: str, api_key: str) -> list:
    """校验页面提交的模型配置，返回字段错误列表（不含任何提交的值）。api_key 为空表示沿用现有密钥。"""
    fields = []
    if not _URL_RE.match(base_url) or len(base_url) > 200:
        fields.append({"field": "base_url", "rule": "format", "message": "模型地址要以 http:// 或 https:// 开头，只含字母、数字、点、短横线和斜杠。"})
    if not _MODEL_RE.match(model):
        fields.append({"field": "model", "rule": "format", "message": "模型名称只能含字母、数字、点、短横线、冒号和斜杠。"})
    if api_key and (not _KEY_RE.match(api_key) or api_key == _PLACEHOLDER):
        fields.append({"field": "api_key", "rule": "format", "message": "密钥只能含字母、数字、点、短横线和下划线，至少 8 位。"})
    if not api_key and not _key():
        fields.append({"field": "api_key", "rule": "required", "message": "还没有密钥，请填写。"})
    return fields


def save_config(base_url: str, model: str, api_key: str = ""):
    """把模型配置写进本地 .env（只改这三行，其余原样保留），并立即对当前进程生效。返回写入的文件路径。"""
    values = {"LLM_BASE_URL": base_url.rstrip("/"), "LLM_MODEL": model}
    if api_key:
        values["LLM_API_KEY"] = api_key
    path = settings.env_file()
    try:
        text = path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        text = ""
    newline = "\r\n" if "\r\n" in text else ("\n" if text else os.linesep)
    lines = re.split(r"\r\n|\n", text)
    if lines and lines[-1] == "":
        lines.pop()
    for name, value in values.items():
        for i, old in enumerate(lines):
            if old.lstrip("\ufeff").startswith(name + "="):
                lines[i] = ("\ufeff" if old.startswith("\ufeff") else "") + f"{name}={value}"
                break
        else:
            lines.append(f"{name}={value}")
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes((newline.join(lines) + newline).encode("utf-8", "surrogateescape"))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    os.environ.update(values)
    reset_state()
    return path


def phrase_enabled() -> bool:
    """是否让模型组织语言（会把工具结果和条款原文发给模型）。WX_LLM_PHRASE=0 时关闭，模型只做意图兜底。"""
    return (os.environ.get("WX_LLM_PHRASE") or "1").strip() != "0"


def _setting_mode(db) -> str:
    if db is None:
        return "auto"
    try:
        row = db.execute("SELECT value FROM settings WHERE key='model_mode'").fetchone()
        return (row[0] if row else "auto") or "auto"
    except Exception:
        return "auto"


def _obj(mode, configured, reason):
    with _lock:
        last = _state["last_check_at"]
    return {"mode": mode, "configured": configured, "reason": reason, "message": _MESSAGES.get(reason, _MESSAGES["NETWORK"]),
            "model": _model(), "last_check_at": last or core.now_iso()}


def get_mode(db) -> dict:
    """返回健康接口里的 model 对象。"""
    configured = bool(_key())
    if os.environ.get("WX_FORCE_MOCK") == "1" or _setting_mode(db) == "mock":
        return _obj("mock", configured, "FORCED_MOCK")
    if not configured:
        return _obj("fallback", False, "NO_KEY")
    with _lock:
        failed = _state["ok"] is False
        recent = (time.monotonic() - _state["fail_mono"]) < _RETRY_AFTER_S
        reason = _state["reason"]
    if failed and recent:
        return _obj("fallback", True, reason or "NETWORK")
    return _obj("live", True, None)


def set_mode(db, mode: str) -> None:
    """mode 取 mock / auto，写入 settings 表（随调用方事务提交）。"""
    if mode not in ("mock", "auto"):
        raise ValueError("mode")
    db.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES ('model_mode', ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (mode, core.now_iso()),
    )


def _record(ok: bool, reason):
    with _lock:
        _state["ok"] = ok
        _state["reason"] = None if ok else reason
        _state["last_check_at"] = core.now_iso()
        if not ok:
            _state["fail_mono"] = time.monotonic()


def probe() -> None:
    """启动时验证一次密钥与连通性，让健康状态从第一次请求起就如实（否则错密钥要等到第一次对话才发现）。

    只在配置了密钥且未强制模拟时执行；只发一个词，不含任何业务数据；最多等 3 秒，失败只是降级为规则模式。
    """
    if not _key() or os.environ.get("WX_FORCE_MOCK") == "1":
        return
    import httpx

    try:
        resp = httpx.post(
            _base_url() + "/chat/completions",
            headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/json"},
            json={"model": _model(), "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1, "stream": False},
            timeout=min(_timeout(), 3.0),
        )
        if resp.status_code in (401, 403):
            _record(False, "BAD_KEY")
        elif resp.status_code >= 400:
            _record(False, "NETWORK")
        else:
            _record(True, None)
    except httpx.TimeoutException:
        _record(False, "TIMEOUT")
    except Exception:
        _record(False, "NETWORK")


def reset_state() -> None:
    """测试用：清空最近一次探测结果。"""
    with _lock:
        _state.update({"ok": None, "reason": None, "last_check_at": None, "fail_mono": 0.0})


def complete(db, messages: list, max_tokens: int = 400, timeout_s: float | None = None):
    """调用上游一次。成功返回 {"text","prompt_tokens","completion_tokens","duration_ms"}，任何失败返回 None。"""
    if get_mode(db)["mode"] != "live":
        return None
    import httpx

    started = time.monotonic()
    timeout = _timeout() if timeout_s is None else max(0.5, min(float(timeout_s), _timeout()))
    try:
        resp = httpx.post(
            _base_url() + "/chat/completions",
            headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/json"},
            json={"model": _model(), "messages": messages, "max_tokens": max_tokens, "temperature": 0.2, "stream": False},
            timeout=timeout,
        )
        if resp.status_code in (401, 403):
            _record(False, "BAD_KEY")
            return None
        if resp.status_code >= 400:
            _record(False, "NETWORK")
            return None
        body = resp.json()
        text = (body["choices"][0]["message"].get("content") or "").strip()
        usage = body.get("usage") or {}
        if not text:
            _record(False, "NETWORK")
            return None
        _record(True, None)
        return {"text": text,
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "duration_ms": int((time.monotonic() - started) * 1000)}
    except httpx.TimeoutException:
        _record(False, "TIMEOUT")
        return None
    except Exception:
        _record(False, "NETWORK")
        return None
