# -*- coding: utf-8 -*-
"""联读门闩 · 咖啡烘焙曲线台。

CR-印尼-10：干仓旁证——封袋联读时把含水超标批钉进 readiness/triage，
封袋正式行与含水合规集合对读收口，防止含水册与封袋灯名册分裂。
"""
from __future__ import annotations
from typing import Any
from db import connect
from services import moistures_svc


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "beans": conn.execute("SELECT * FROM green_bean ORDER BY id DESC LIMIT 8").fetchall(),
        "batches": conn.execute("SELECT * FROM roast_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "curves": conn.execute("SELECT * FROM roast_curve ORDER BY id DESC LIMIT 8").fetchall(),
        "cracks": conn.execute("SELECT * FROM first_crack ORDER BY id DESC LIMIT 8").fetchall(),
        "cools": conn.execute("SELECT * FROM bean_cool ORDER BY id DESC LIMIT 8").fetchall(),
        "cups": conn.execute("SELECT * FROM cup_color ORDER BY id DESC LIMIT 8").fetchall(),
        "moistures": conn.execute("SELECT * FROM moisture_recheck ORDER BY id DESC LIMIT 8").fetchall(),
        "packs": conn.execute("SELECT * FROM pack_seal ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    overlimit = moistures_svc.overlimit_batches()
    compliant = moistures_svc.compliant_batches()
    checks.append({
        "title": "moisture_gate",
        "ok": not overlimit,
        "detail": (
            f"含水限值{moistures_svc.MOISTURE_LIMIT_PCT}% · 超标批={overlimit or '无'}"
            + (f" · 引用={ref}" if ref else "")
        ),
    })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": (
                "联读齐套概览 · 含水合规集合=" + str(compliant)
                if not overlimit
                else "联读齐套概览 · 含水超标批禁签发封袋：" + "、".join(overlimit)
            ),
            "checks": checks,
            "pct_limit": moistures_svc.MOISTURE_LIMIT_PCT,
            "overlimit_batches": overlimit,
            "compliant_batches": compliant,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"] and c["title"] != "moisture_gate":
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    # 含水超标批逐批钉入阻断队列，封袋岗据此拒签
    for batch_no in snap["readiness"]["overlimit_batches"]:
        items.append({
            "kind": "含水超标",
            "ref": batch_no,
            "text": (
                f"批次{batch_no}含水复测超过限值"
                f"{moistures_svc.MOISTURE_LIMIT_PCT}%，禁止签发封袋"
            ),
        })
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '咖啡烘焙曲线台', "triage": t, "chain": '生豆入仓 → 烘焙批 → 温升曲线 → 一爆标记 → 出豆冷却 → 色泽杯测 → 含水复测 → 出厂封袋', "rules": rules_bundle()}
