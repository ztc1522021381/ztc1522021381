"""测试公共夹具：每个用例一份独立运行库（由模板库复制），无密钥环境。"""
import os
import shutil
import sqlite3
import sys
from pathlib import Path

os.environ.pop("LLM_API_KEY", None)
os.environ.pop("WX_FORCE_MOCK", None)
os.environ.pop("WX_FAULT_AUDIT", None)
os.environ.pop("WX_DEV", None)

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

BASE_URL = "http://127.0.0.1:8000"


@pytest.fixture(scope="session")
def template_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("wx_template")
    os.environ["WX_DATA_DIR"] = str(d)
    from app import core

    core.bootstrap()
    db = d / "wx_report.db"
    assert db.exists(), "首次导入后应生成运行库"
    con = sqlite3.connect(str(db))
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        con.close()
    return d


@pytest.fixture
def client(template_dir, tmp_path, monkeypatch):
    target = tmp_path / "data"
    shutil.copytree(str(template_dir), str(target), ignore=shutil.ignore_patterns("*-wal", "*-shm"))
    monkeypatch.setenv("WX_DATA_DIR", str(target))
    monkeypatch.delenv("WX_FAULT_AUDIT", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("WX_FORCE_MOCK", raising=False)
    from app import core

    core.rate_reset()
    from app.main import app

    def login(identity_id=None):
        c = TestClient(app, base_url=BASE_URL)
        if identity_id:
            r = c.post("/api/auth/login", json={"identity_id": identity_id})
            assert r.status_code == 200, r.text
            assert r.json()["ok"] is True
        return c

    return login
