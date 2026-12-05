# -*- coding: utf-8 -*-
"""CR-印尼-10 红测乙 · 失败测乙：封袋灯把超标刷成可签色。

封袋签发页只读“含水合规集合”，超标批必须被剔出可签集合；
含水册侧的超标徽记不得被封袋灯刷绿。
"""
from _cr_f09_env import BATCH_HI, BATCH_OK, SEAL_FORMAL, env, write_moisture  # noqa: F401


def test_hi_b_pack_lamp_excludes_overlimit_batch(env):
    call = env
    st, _ = write_moisture(call, "MOIS-HI-B", BATCH_HI, 13.5)
    assert st == 200
    st, _ = write_moisture(call, "MOIS-OK-B", BATCH_OK, 9.0)
    assert st == 200

    # 封袋签发页的“可签灯”：合规集合只见合规侧
    from services.packs_svc import signable_batches

    signable = signable_batches()
    assert BATCH_OK in signable, "合规批必须在可签集合内"
    assert BATCH_HI not in signable, "超标批不得被封袋灯刷成可签色"

    # 汇总口径同样不得把超标统计进可签
    from services.packs_svc import page_bundle

    bundle = page_bundle()
    assert BATCH_HI not in bundle.get("signable_batches", [])


def test_hi_b_moisture_badge_stays_red(env):
    call = env
    write_moisture(call, "MOIS-HI-B2", BATCH_HI, 13.5)

    st, payload = call("GET", "/api/moistures")
    assert st == 200
    row = next(r for r in payload["items"] if r["batch_no"] == BATCH_HI)
    assert row.get("moisture_flag") == "overlimit", "含水徽仍须标红超标"
    assert float(row.get("pct")) > 12.0

    st, summary = call("GET", "/api/moistures/summary")
    assert st == 200
    assert summary.get("overlimit_count", 0) >= 1, "含水汇总须保留超标计数"


def test_hi_b_gate_cross_read_carries_overlimit(env):
    call = env
    write_moisture(call, "MOIS-HI-B3", BATCH_HI, 13.5)

    st, snap = call("GET", f"/api/gate/snapshot?ref={BATCH_HI}")
    assert st == 200
    # 种子册 MOIS-07(pct=17.0) 同属超标，门闩应一并列出；这里只钉本批在册
    assert BATCH_HI in snap["readiness"].get("overlimit_batches", [])
    assert BATCH_HI not in snap["readiness"].get("compliant_batches", [])

    st, triage = call("GET", "/api/gate/triage")
    assert st == 200
    refs = {item.get("ref") for item in triage.get("items", [])}
    assert BATCH_HI in refs, "联读门闩须把超标批列入阻断队列"


def test_hi_b_compliant_batch_still_sealable(env):
    """对照轨：合规批照常签发，证明门闩只堵超标、不误伤。"""
    call = env
    write_moisture(call, "MOIS-OK-B2", BATCH_OK, 9.0)

    st, payload = call(
        "POST",
        "/api/packs",
        {
            "pack_no": "PACK-OK-B",
            "batch_no": BATCH_OK,
            "bag_code": "BAG-OK-B",
            "status": SEAL_FORMAL,
            "note": "合规批正常签发",
        },
    )
    assert st == 200, payload
    assert payload["item"]["status"] == SEAL_FORMAL
