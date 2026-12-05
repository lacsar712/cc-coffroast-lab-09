# -*- coding: utf-8 -*-
"""CR-印尼-10 红测丙 · 争用失败测：同一批双端抢签发双落。

两路封袋工并点签发，同事务双写对账：
- 超标批双端抢签：两路皆红，正式封签零行；
- 合规批双端抢签：单轨放行，正式封签至多一行；
- 含水册与封袋列表对读收口，封签正式行全部落在合规侧。
"""
from concurrent.futures import ThreadPoolExecutor

from _cr_f09_env import (  # noqa: F401
    BATCH_HI,
    BATCH_OK,
    FORMAL_STATUSES,
    SEAL_FORMAL,
    env,
    write_moisture,
)


def _issue(call, pack_no: str, batch_no: str) -> tuple[int, dict]:
    return call(
        "POST",
        "/api/packs",
        {
            "pack_no": pack_no,
            "batch_no": batch_no,
            "bag_code": "BAG-" + pack_no,
            "status": SEAL_FORMAL,
            "note": "双路并点签发",
        },
    )


def test_hi_c_overlimit_double_race_both_rejected(env):
    call = env
    write_moisture(call, "MOIS-HI-C", BATCH_HI, 13.5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda i: _issue(call, f"PACK-HI-C{i}", BATCH_HI),
                (1, 2),
            )
        )

    statuses = sorted(st for st, _ in results)
    assert statuses == [400, 400], f"超标批双路抢签必须双红，实际 {statuses} {results}"
    for _, payload in results:
        assert "超标" in payload.get("error", "")

    _, packs = call("GET", "/api/packs")
    leaked = [
        r
        for r in packs["items"]
        if r["batch_no"] == BATCH_HI and r["status"] in FORMAL_STATUSES
    ]
    assert not leaked, "超标批不得并排双落正式封签"


def test_hi_c_compliant_double_race_single_rail(env):
    call = env
    write_moisture(call, "MOIS-OK-C", BATCH_OK, 9.0)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda i: _issue(call, f"PACK-OK-C{i}", BATCH_OK),
                (1, 2),
            )
        )

    ok = [r for st, r in results if st == 200]
    red = [r for st, r in results if st != 200]
    assert len(ok) == 1, f"同窗签发必须单轨，实际放行 {len(ok)} 路：{results}"
    assert len(red) == 1, f"另一路必须拒回，实际 {results}"

    _, packs = call("GET", "/api/packs")
    formal = [
        r
        for r in packs["items"]
        if r["batch_no"] == BATCH_OK and r["status"] in FORMAL_STATUSES
    ]
    assert len(formal) == 1, "同事务双写下合规批正式封签至多一行"


def test_hi_c_ledgers_reconcile(env):
    call = env
    write_moisture(call, "MOIS-HI-C2", BATCH_HI, 13.5)
    write_moisture(call, "MOIS-OK-C2", BATCH_OK, 9.0)

    # 一路超标偷签（红）、一路合规正签（绿）
    hi_result = _issue(call, "PACK-HI-LED", BATCH_HI)
    ok_result = _issue(call, "PACK-OK-LED", BATCH_OK)
    assert hi_result[0] == 400
    assert ok_result[0] == 200

    # 含水册与封袋列表对读：正式封签行全部落在合规集合内
    from services.moistures_svc import compliant_batches

    signable = set(compliant_batches())
    _, packs = call("GET", "/api/packs")
    for row in packs["items"]:
        if row["status"] in FORMAL_STATUSES:
            assert row["batch_no"] in signable, (
                f"封签正式行 {row['pack_no']} 落在超标侧，两册分裂"
            )

    # 拒签留痕：审计册须记 seal_reject，含水超标禁签可追溯
    from db import connect

    with connect() as conn:
        rejects = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE action='seal_reject'"
        ).fetchone()["c"]
    assert rejects >= 1, "超标偷签被拒须写入审计留痕"
