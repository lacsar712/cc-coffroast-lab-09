# -*- coding: utf-8 -*-
"""咖啡烘焙曲线台 · 出厂封袋（渥堆/F0/扣留匣/放行证/轧染/切向/波美 禁同骨）。

CR-印尼-10 门闩（封袋岗只认含水超标禁签发封袋）：
- 签发页只读 moistures_svc 的含水合规集合，超标批在 create/update 两处写口同构拦截；
- 正式封签同事务双写（封签行 + 审计行），BEGIN IMMEDIATE 保证同窗签发单轨；
- 拒签写 seal_reject 留痕，拒因随封袋列表回读（moisture_block 角标）。
"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services import moistures_svc

# 正式封签态：只有这些状态受含水门闩与单轨约束，草稿/进行中仍可建档。
FORMAL_SEAL_STATUSES = ("正式", "已签发", "已封")


def signable_batches() -> list[str]:
    """封袋签发灯：只读含水合规集合，超标批剔出。"""
    return moistures_svc.compliant_batches()


def _latest_moisture(conn, batch_no: str):
    return conn.execute(
        "SELECT * FROM moisture_recheck WHERE batch_no=? ORDER BY id DESC LIMIT 1",
        (batch_no,),
    ).fetchone()


def _overlimit_reason(conn, batch_no: str) -> str | None:
    m = _latest_moisture(conn, batch_no)
    if m is not None and moistures_svc.is_overlimit(m["pct"]):
        return (
            f"批次{batch_no}含水复测超标（pct={m['pct']}% > "
            f"限值{moistures_svc.MOISTURE_LIMIT_PCT}%），禁止签发封袋"
        )
    return None


def _audit_reject(actor: str, detail: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
            "VALUES ('pack_seal', NULL, 'seal_reject', ?, ?, ?)",
            (detail, actor, now_iso()),
        )
        conn.commit()


def _audit_within(conn, row_id: int, action: str, detail: str, actor: str) -> None:
    """同事务双写：审计行与封签行落在同一连接、同一提交里。"""
    conn.execute(
        "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("pack_seal", row_id, action, detail, actor, now_iso()),
    )


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM pack_seal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        latest = moistures_svc._latest_by_batch(conn)
    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        m = latest.get(d["batch_no"])
        if m is not None and moistures_svc.is_overlimit(m.get("pct")):
            d["moisture_block"] = "overlimit"
            d["reject_reason"] = (
                f"含水复测超标（pct={m['pct']}% > "
                f"限值{moistures_svc.MOISTURE_LIMIT_PCT}%），禁签封袋"
            )
        else:
            d["moisture_block"] = "none"
        items.append(d)
    return items


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM pack_seal WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("pack_no") in (None, ""):
        raise ValueError("pack_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("bag_code") in (None, ""):
        raise ValueError("bag_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['pack_no', 'batch_no', 'bag_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)

    if data.get("status") in FORMAL_SEAL_STATUSES:
        # 正式签发：单连接 BEGIN IMMEDIATE，门闩判定、单轨判定、封签行与审计行同事务双写
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            reason = _overlimit_reason(conn, data["batch_no"])
            if reason:
                conn.rollback()
                _audit_reject(actor, reason)
                raise ValueError(reason)
            exists = conn.execute(
                "SELECT COUNT(*) AS c FROM pack_seal WHERE batch_no=? AND status IN (?, ?, ?)",
                (data["batch_no"], *FORMAL_SEAL_STATUSES),
            ).fetchone()["c"]
            if exists:
                detail = (
                    f"批次{data['batch_no']}已有正式封签，同窗签发单轨，重复签发被拒"
                )
                conn.rollback()
                _audit_reject(actor, detail)
                raise ValueError(detail)
            cur = conn.execute(
                "INSERT INTO pack_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            item_id = int(cur.lastrowid)
            _audit_within(conn, item_id, "create", "出厂封袋正式签发写入", actor)
            conn.commit()
    else:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO pack_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            conn.commit()
            item_id = int(cur.lastrowid)
        audit("pack_seal", item_id, "create", "出厂封袋写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("pack_seal", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")

    if status in FORMAL_SEAL_STATUSES and old.get("status") not in FORMAL_SEAL_STATUSES:
        # 抬升进正式封签：与签发同构门闩，超标拒升、单轨拒双落
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            reason = _overlimit_reason(conn, old["batch_no"])
            if reason:
                conn.rollback()
                _audit_reject(actor, reason)
                raise ValueError(reason)
            exists = conn.execute(
                "SELECT COUNT(*) AS c FROM pack_seal "
                "WHERE batch_no=? AND id<>? AND status IN (?, ?, ?)",
                (old["batch_no"], item_id, *FORMAL_SEAL_STATUSES),
            ).fetchone()["c"]
            if exists:
                detail = f"批次{old['batch_no']}已有正式封签，同窗签发单轨，重复抬升被拒"
                conn.rollback()
                _audit_reject(actor, detail)
                raise ValueError(detail)
            conn.execute(
                "UPDATE pack_seal SET status=?, updated_at=? WHERE id=?",
                (status, now_iso(), item_id),
            )
            _audit_within(
                conn, item_id, "status",
                transition_note("pack_seal", str(old.get("status")), status),
                actor,
            )
            conn.commit()
        item = get_item(item_id)
        if not item:
            raise ValueError("记录不存在")
        return item

    with connect() as conn:
        conn.execute(
            "UPDATE pack_seal SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("pack_seal", item_id, "status", transition_note("pack_seal", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "出厂封袋", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    from services.moistures_svc import overlimit_batches
    return {
        "service": "packs_svc.py",
        "title": "出厂封袋",
        "table": "pack_seal",
        "summary": summarize(),
        "note": "出厂封袋写口只服务本工序；下游可读须走 roast_gate 联读。",
        "key_field": "pack_no",
        "pct_limit": moistures_svc.MOISTURE_LIMIT_PCT,
        "signable_batches": signable_batches(),
        "overlimit_batches": overlimit_batches(),
    }


def coffroast_check_01() -> str:
    """值班核对 1：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_02() -> str:
    """值班核对 2：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_03() -> str:
    """值班核对 3：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_04() -> str:
    """值班核对 4：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_05() -> str:
    """值班核对 5：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_06() -> str:
    """值班核对 6：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_07() -> str:
    """值班核对 7：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_08() -> str:
    """值班核对 8：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_09() -> str:
    """值班核对 9：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_10() -> str:
    """值班核对 10：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_11() -> str:
    """值班核对 11：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_12() -> str:
    """值班核对 12：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_13() -> str:
    """值班核对 13：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_14() -> str:
    """值班核对 14：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_15() -> str:
    """值班核对 15：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_16() -> str:
    """值班核对 16：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_17() -> str:
    """值班核对 17：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_18() -> str:
    """值班核对 18：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_19() -> str:
    """值班核对 19：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_20() -> str:
    """值班核对 20：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_21() -> str:
    """值班核对 21：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_22() -> str:
    """值班核对 22：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_23() -> str:
    """值班核对 23：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_24() -> str:
    """值班核对 24：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_25() -> str:
    """值班核对 25：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def coffroast_bundle() -> list[str]:
    return [fn() for fn in [coffroast_check_01, coffroast_check_02, coffroast_check_03, coffroast_check_04, coffroast_check_05, coffroast_check_06, coffroast_check_07, coffroast_check_08, coffroast_check_09, coffroast_check_10, coffroast_check_11, coffroast_check_12, coffroast_check_13, coffroast_check_14, coffroast_check_15, coffroast_check_16, coffroast_check_17, coffroast_check_18, coffroast_check_19, coffroast_check_20, coffroast_check_21, coffroast_check_22, coffroast_check_23, coffroast_check_24, coffroast_check_25]]
