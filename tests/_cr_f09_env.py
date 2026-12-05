# -*- coding: utf-8 -*-
"""CR-印尼-10 含水超标禁签发封袋 · 红测共用夹具。

每个用例使用独立临时库：db 模块在导入时固化 DATA/DB_PATH，
这里直接 monkeypatch 模块全局，保证各用例互不串库。
"""
import json
from pathlib import Path

import pytest

import db as db_mod

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

BATCH_HI = "CR-印尼-10"          # 含水超标批（值守日志挂红）
BATCH_OK = "CR-印尼-10-合规"     # 含水合规对照批
FORMAL_STATUSES = ("正式", "已签发", "已封")
SEAL_FORMAL = "已签发"


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "DATA", tmp_path)
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "coffroast.sqlite3")
    monkeypatch.setenv("LAB_FRONTEND", str(FRONTEND))

    from auth import login
    from http_core import boot

    boot()
    token = login("dispatcher", "coffroast")
    assert token

    def call(method: str, path: str, body: dict | None = None, tok: str | None = token):
        from http_core import handle

        cookies = {"coffroast_session": tok} if tok else {}
        headers = {"X-Coffroast-Token": tok} if tok else {}
        resp = handle(method, path, body or {}, cookies, headers)
        status, payload = resp[0], json.loads(resp[1].decode("utf-8"))
        return status, payload

    return call


def write_moisture(call, moist_no: str, batch_no: str, pct: float) -> tuple[int, dict]:
    return call(
        "POST",
        "/api/moistures",
        {
            "moist_no": moist_no,
            "batch_no": batch_no,
            "pct": pct,
            "status": "已完成",
            "note": f"CR-印尼-10 值守复测 pct={pct}",
        },
    )
