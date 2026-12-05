# -*- coding: utf-8 -*-
"""CR-印尼-10 并发双请求脚本 · 两路封袋工并点签发。

两种用法：
1) 进程内复现（CI/无服务，默认）：
     python tests/cr_f09_race.py
   临时库内构造一条超标批 + 一条合规批，各发两路并发签发，打印对账结果。
2) 对已起服务压测：
     python tests/cr_f09_race.py --url http://127.0.0.1:13900

退出码：0 表示门闩成立（超标双红、合规单轨），1 表示复现双落事故。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BATCH_HI = "CR-印尼-10"
BATCH_OK = "CR-印尼-10-合规"
FORMAL_STATUSES = ("正式", "已签发", "已封")
SEAL_FORMAL = "已签发"


def _inproc_call_factory():
    tmp = Path(tempfile.mkdtemp(prefix="cr_f09_race_"))
    import db as db_mod

    db_mod.DATA = tmp
    db_mod.DB_PATH = tmp / "coffroast.sqlite3"

    backend = Path(__file__).resolve().parents[1] / "backend"
    sys.path.insert(0, str(backend))

    from auth import login
    from http_core import boot

    boot()
    token = login("dispatcher", "coffroast")

    def call(method, path, body=None):
        from http_core import handle

        cookies = {"coffroast_session": token}
        headers = {"X-Coffroast-Token": token}
        st, payload, *_ = handle(method, path, body or {}, cookies, headers)
        return st, json.loads(payload.decode("utf-8"))

    return call


def _http_call_factory(base_url: str):
    import urllib.request

    def call(method, path, body=None):
        req = urllib.request.Request(
            base_url.rstrip("/") + path,
            method=method,
            data=json.dumps(body or {}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:  # noqa: PERF203 - 脚本可读优先
            return e.code, json.loads(e.read().decode("utf-8"))

    token = call("POST", "/api/login", {"username": "dispatcher", "password": "coffroast"})[1]["token"]

    def authed(method, path, body=None):
        req = urllib.request.Request(
            base_url.rstrip("/") + path,
            method=method,
            data=json.dumps(body or {}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Coffroast-Token": token},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    return authed


def _issue(call, pack_no, batch_no):
    return call(
        "POST",
        "/api/packs",
        {
            "pack_no": pack_no,
            "batch_no": batch_no,
            "bag_code": "BAG-" + pack_no,
            "status": SEAL_FORMAL,
            "note": "并发双请求脚本并点签发",
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="CR-印尼-10 含水超标禁签发 · 并发双请求")
    parser.add_argument("--url", default="", help="已起服务地址；留走进程内临时库")
    args = parser.parse_args()

    call = _http_call_factory(args.url) if args.url else _inproc_call_factory()

    call("POST", "/api/moistures", {
        "moist_no": "MOIS-RACE-HI", "batch_no": BATCH_HI,
        "pct": 13.5, "status": "已完成", "note": "超标批",
    })
    call("POST", "/api/moistures", {
        "moist_no": "MOIS-RACE-OK", "batch_no": BATCH_OK,
        "pct": 9.0, "status": "已完成", "note": "合规批",
    })

    with ThreadPoolExecutor(max_workers=4) as pool:
        hi_results = list(pool.map(
            lambda i: _issue(call, f"PACK-RACE-HI{i}", BATCH_HI), (1, 2)
        ))
        ok_results = list(pool.map(
            lambda i: _issue(call, f"PACK-RACE-OK{i}", BATCH_OK), (1, 2)
        ))

    _, packs = call("GET", "/api/packs")
    formal_hi = [r for r in packs["items"]
                 if r["batch_no"] == BATCH_HI and r["status"] in FORMAL_STATUSES]
    formal_ok = [r for r in packs["items"]
                 if r["batch_no"] == BATCH_OK and r["status"] in FORMAL_STATUSES]

    print("超标批双路结果：", hi_results)
    print("合规批双路结果：", ok_results)
    print("超标批正式封签行数：", len(formal_hi), "（须为 0）")
    print("合规批正式封签行数：", len(formal_ok), "（须为 1）")

    hi_gate = all(st == 400 and "超标" in p.get("error", "") for st, p in hi_results)
    ok_gate = len([1 for st, _ in ok_results if st == 200]) == 1 and len(formal_ok) == 1
    if hi_gate and ok_gate and not formal_hi:
        print("门闩成立：超标双红、同窗签发单轨、两册对读收口。")
        return 0
    print("门闩失守：存在超标双落或单轨失效！")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
