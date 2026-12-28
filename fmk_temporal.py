#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""联邦记忆内核 FMK 时序扩展 v0.1

三件套：as-of 时间点重放 / temporal 时序字段（向后兼容）/ 新鲜度分级与时序出域门。
不变量：append-only、prev-hash 链、K 租户门、原文不出域滑窗——全部原样保持。
零第三方依赖。temporal 缺失按 baseline+不限处理，不抛错。
"""
import time
from datetime import datetime, timedelta

# 真值分级（沿用 S3 口径）
T_BASELINE, T_CONDITIONAL, T_HYPOTHESIS = "baseline", "conditional", "hypothesis"
FRESH_DAYS, AGING_DAYS = 30, 90


def parse_temporal(payload: dict) -> dict:
    """解析条目 temporal 块；缺失/非法一律回落 baseline+不限（向后兼容，不抛错）。"""
    t = payload.get("temporal") or {}
    ttype = t.get("type") if t.get("type") in (T_BASELINE, T_CONDITIONAL, T_HYPOTHESIS) else T_BASELINE
    vf, vu = t.get("valid_from"), t.get("valid_until")
    return {"type": ttype,
            "valid_from": vf if isinstance(vf, (int, float)) else None,
            "valid_until": vu if isinstance(vu, (int, float)) else None}


def _ts(v):
    """把 ISO 秒级时间戳或 epoch 数统一成 epoch 秒；解析不了返回 None。"""
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v).timestamp()
        except ValueError:
            return None
    return None


def pool_as_of(entries, as_of):
    """时间点重放：只用 ts ≤ as_of 的 journal 记录重放池状态（与 fmk_kernel.pool_state 同构）。"""
    cut = _ts(as_of)
    if cut is None:
        raise ValueError("as_of 无法解析为时间")
    replay = [r for r in entries if _ts(r.get("ts")) is not None and _ts(r["ts"]) <= cut]
    pool = {}
    for rec in replay:
        p = rec["payload"]
        if rec["kind"] == "z_new":
            pool[p["z_id"]] = {**p, "tenants_verified": list(p.get("tenants_verified", [])),
                               "state": "draft", "history": [(rec["rec_id"], "z_new")]}
        elif rec["kind"] == "z_verify":
            z = pool.get(p["z_id"])
            if z and p["tenant_did"] not in z["tenants_verified"]:
                z["tenants_verified"].append(p["tenant_did"])
                z["history"].append((rec["rec_id"], "z_verify"))
        elif rec["kind"] == "z_correct":
            z = pool.get(p["z_id"])
            if z:
                z["corrected_by"] = p.get("correct_rec", "")
                z["history"].append((rec["rec_id"], "z_correct"))
        elif rec["kind"] == "z_state":
            z = pool.get(p["z_id"])
            if z:
                z["state"] = p["state"]
                z["history"].append((rec["rec_id"], f"z_state->{p['state']}"))
    return pool


def freshness(z, now=None) -> str:
    """新鲜度分级：fresh(<30d) / aging(30–90d) / stale(>90d 或已过窗)。"""
    now = _ts(now) if now is not None else time.time()
    t = parse_temporal(z)
    created = _ts(z.get("ts")) or _ts(t["valid_from"])
    if t["valid_until"] is not None and now > t["valid_until"]:
        return "stale"
    if created is None:
        return "fresh"
    age_days = (now - created) / 86400.0
    if age_days > AGING_DAYS:
        return "stale"
    return "aging" if age_days > FRESH_DAYS else "fresh"


def temporal_publish_gate(z, now=None):
    """时序出域门：hypothesis 超窗 / conditional 过期 → 拒绝；baseline 与未过期条目放行。
    返回 (bool, 原因)。续期走 z_correct 更正条目（append-only）。"""
    now = _ts(now) if now is not None else time.time()
    t = parse_temporal(z)
    if t["valid_until"] is None:
        return True, "OK"
    if now > t["valid_until"]:
        return False, f"时序出域拦截：{t['type']} 已过 valid_until（续期须走更正条目）"
    return True, "OK"
