# -*- coding: utf-8 -*-
"""CR-印尼-10 红测甲 · 失败测甲：含水超标仍落封签且签发行抬升。

复现“超标偷签发”：封袋岗只认含水超标禁签发封袋。
修复前预期：超标批可直接 POST 出正式封签、草稿也能抬升到已签发（红）。
"""
from _cr_f09_env import BATCH_HI, SEAL_FORMAL, env, write_moisture  # noqa: F401


def _formal_pack_rows(call):
    _, payload = call("GET", "/api/packs")
    return [
        r
        for r in payload["items"]
        if r.get("batch_no") == BATCH_HI and r.get("status") == SEAL_FORMAL
    ]


def test_hi_a_overlimit_cannot_create_formal_seal(env):
    call = env
    st, _ = write_moisture(call, "MOIS-HI-A", BATCH_HI, 13.5)
    assert st == 200  # 复测本身允许登记，红的是封袋，不是含水册

    # 试探点签发：超标批直接落正式封签 —— 修复前为 200（假绿）
    before = len(_formal_pack_rows(call))
    st, payload = call(
        "POST",
        "/api/packs",
        {
            "pack_no": "PACK-HI-A",
            "batch_no": BATCH_HI,
            "bag_code": "BAG-HI-A",
            "status": SEAL_FORMAL,
            "note": "封袋席超标偷签发试探",
        },
    )
    after = len(_formal_pack_rows(call))

    assert st == 400, f"超标批必须拒签，实际 {st} {payload}"
    assert "超标" in payload.get("error", ""), f"拒因必须钉明含水超标，实际 {payload}"
    assert after == before, "封签正式行不得增加"


def test_hi_a_overlimit_draft_cannot_be_promoted(env):
    call = env
    write_moisture(call, "MOIS-HI-A2", BATCH_HI, 13.5)

    # 草稿建档允许（封袋席可先建草稿），但抬升到已签发必须被门闩拦下
    st, payload = call(
        "POST",
        "/api/packs",
        {
            "pack_no": "PACK-HI-A2",
            "batch_no": BATCH_HI,
            "bag_code": "BAG-HI-A2",
            "status": "草稿",
        },
    )
    assert st == 200, payload
    pack_id = payload["item"]["id"]

    before = len(_formal_pack_rows(call))
    st, payload = call("POST", f"/api/packs/{pack_id}/status", {"status": SEAL_FORMAL})
    after = len(_formal_pack_rows(call))

    assert st == 400, f"超标批签发行不得抬升，实际 {st} {payload}"
    assert "超标" in payload.get("error", "")
    assert after == before, "抬升失败后封签正式行不得增加"

    # 封袋列表回读：拒因角标钉在封袋芯片上
    st, payload = call("GET", "/api/packs")
    row = next(r for r in payload["items"] if r["id"] == pack_id)
    assert row.get("moisture_block") in {"overlimit", "hi"}, f"封袋芯片须带超标拒因，实际 {row}"
    assert "超标" in row.get("reject_reason", "")
