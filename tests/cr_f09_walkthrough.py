# -*- coding: utf-8 -*-
"""CR-印尼-10 五页巡检脚本：出厂封袋→含水复测→色泽杯测→出豆冷却→生豆入仓。

进程内走完整 http_core.handle 链路（含登录态），验证：
1) 五页 GET/HTML 与各自 API 列表均可用；
2) CR-印尼-10 含水复测超标后，封袋页签发见红、拒因回读、含水徽仍超标；
3) 联读门闩 snapshot/triage/board 三页对读一致。
"""
import json
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="cr_f09_walk_"))

import db as db_mod

db_mod.DATA = tmp
db_mod.DB_PATH = tmp / "coffroast.sqlite3"

from auth import login
from http_core import boot, handle

boot()
token = login("dispatcher", "coffroast")
COOKIES = {"coffroast_session": token}
HEADERS = {"X-Coffroast-Token": token}
BATCH = "CR-印尼-10"


def call(method, path, body=None, raw=False):
    st, payload, ct, *_ = handle(method, path, body or {}, COOKIES, HEADERS)
    if raw:
        return st, payload, ct
    return st, json.loads(payload.decode("utf-8"))


failures = []

# 五页 HTML 巡检（题目给定顺序）
pages = ["packs", "moistures", "cups", "cools", "beans"]
for slug in pages:
    st, body, ct = call("GET", f"/{slug}.html", raw=True)
    ok = st == 200 and "text/html" in ct
    print(f"[{'OK' if ok else 'FAIL'}] 页面 /{slug}.html -> {st} {ct}")
    if not ok:
        failures.append(slug)

# 五页 API 列表巡检
for slug in ["packs", "moistures", "cups", "cools", "beans"]:
    st, payload = call("GET", f"/api/{slug}")
    ok = st == 200 and "items" in payload
    print(f"[{'OK' if ok else 'FAIL'}] 列表 /api/{slug} -> {st}（{len(payload.get('items', []))} 行）")
    if not ok:
        failures.append(f"api/{slug}")

# 邻工序正常写入（色泽杯测→出豆冷却 合规侧）
st, _ = call("POST", "/api/cools", {
    "cool_no": "COOL-WALK", "batch_no": BATCH, "exit_c": 40.0, "status": "降温中",
})
assert st == 200
st, _ = call("POST", "/api/cups", {
    "cup_no": "CUP-WALK", "batch_no": BATCH, "agtron": 65.0, "status": "已完成",
})
assert st == 200
print("[OK] 出豆冷却 / 色泽杯测 正常写入")

# 含水复测：超标亮红灯
st, moist = call("POST", "/api/moistures", {
    "moist_no": "MOIS-WALK", "batch_no": BATCH, "pct": 13.5, "status": "已完成",
})
assert st == 200
st, rows = call("GET", "/api/moistures")
hi = next(r for r in rows["items"] if r["batch_no"] == BATCH)
assert hi["moisture_flag"] == "overlimit", hi
print(f"[OK] 含水徽仍超标：flag={hi['moisture_flag']} reason={hi.get('reject_reason')}")

# 封袋席试探签发：必须见红
st, err = call("POST", "/api/packs", {
    "pack_no": "PACK-WALK", "batch_no": BATCH, "bag_code": "BAG-WALK",
    "status": "已签发",
})
assert st == 400 and "超标" in err["error"], (st, err)
print(f"[OK] 封袋签发被拒：{err['error']}")

# 封签行不增 + 拒因钉芯片
st, packs = call("GET", "/api/packs")
formal = [r for r in packs["items"] if r["batch_no"] == BATCH and r["status"] == "已签发"]
assert not formal, formal
st, draft = call("POST", "/api/packs", {
    "pack_no": "PACK-WALK-D", "batch_no": BATCH, "bag_code": "BAG-WALK-D", "status": "草稿",
})
assert st == 200
st, packs = call("GET", "/api/packs")
row = next(r for r in packs["items"] if r["pack_no"] == "PACK-WALK-D")
assert row["moisture_block"] == "overlimit" and "超标" in row["reject_reason"], row
print(f"[OK] 封签正式行不增；草稿芯片拒因角标：{row['moisture_block']}")

# 联读三门对读
st, snap = call("GET", f"/api/gate/snapshot?ref={BATCH}")
assert BATCH in snap["readiness"]["overlimit_batches"]
st, triage = call("GET", "/api/gate/triage")
assert BATCH in {i["ref"] for i in triage["items"]}
st, board = call("GET", "/api/gate/board")
assert board["chain"]
print(f"[OK] 联读 snapshot/triage/board 均挂出 {BATCH} 超标阻断")

print("\n巡检结果：", "全部通过" if not failures else f"失败页={failures}")
raise SystemExit(1 if failures else 0)
