#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""紫府→烛龙内核桥接件 v0.1（接入层实测）

把紫府（zifu-memory）事件流按时间窗同步进烛龙内核（FMK）可信账本：
- 紫府事件 → FMK z_new 提纯条目（entity→did、payload→statement、可选 temporal/spatial/cause_of）；
- 全程走 FMK append-only 唯一写入口，不旁路写 journal；
- 幂等：同一紫府事件指纹只入账一次；
- 出域仍过 FMK 三道门（K 租户门、原文不出域、时序门），桥接不加宽口径。
零第三方依赖。字段缺失/非法一律安全回落，不抛错。
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmk_kernel as k
import fmk_temporal as tp
import fmk_quad as q

BRIDGE_MARK = "zifu_bridge"


def _event_fingerprint(ev: dict) -> str:
    """紫府事件稳定指纹：hash+ts+entity，作 z_id 幂等键。"""
    basis = json.dumps({"h": ev.get("hash"), "ts": ev.get("ts"),
                        "entity": ev.get("entity")}, ensure_ascii=False, sort_keys=True)
    return "Z-ZF-" + hashlib.sha256(basis.encode()).hexdigest()[:12]


def _payload_statement(payload) -> str:
    """从紫府 payload 提炼陈述：优先 statement/text/kind 兜底，提纯层只进陈述不进原文。"""
    if not isinstance(payload, dict):
        return str(payload)[:200] if payload else ""
    for key in ("statement", "text", "summary", "note", "value"):
        v = payload.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()[:200]
    return ""  # 无可提纯陈述，不入账（不造占位句）


def ev_kind(payload) -> str:
    if isinstance(payload, dict):
        return str(payload.get("kind") or "")
    return ""


def zifu_event_to_z(ev: dict, source_entity: str = None) -> dict:
    """紫府事件 → FMK z_new payload。entity 作 did；可选块透传，非法即省略。"""
    entity = source_entity or ev.get("entity") or "zifu-unknown"
    fp = _event_fingerprint(ev)
    payload = {
        "z_id": fp,
        "did": f"DID-ZIFU-{entity}" if not str(entity).startswith("DID-") else str(entity),
        "statement": _payload_statement(ev.get("payload")),
        "evidence_ptrs": [f"zifu:{ev.get('hash') or fp}"],
        "tenants_verified": [f"DID-ZIFU-{entity}" if not str(entity).startswith("DID-") else str(entity)],
        "bridge": BRIDGE_MARK,
    }
    # 可选四维字段：有则透传，桥接不制造
    p = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    if isinstance(p.get("temporal"), dict):
        payload["temporal"] = p["temporal"]
    if isinstance(p.get("spatial"), dict):
        payload["spatial"] = p["spatial"]
    if isinstance(p.get("cause_of"), str) and p["cause_of"]:
        payload["cause_of"] = p["cause_of"]
    if isinstance(p.get("entity"), str) and p["entity"]:
        payload["entity"] = p["entity"]
    return payload


def sync_zifu_events(events: list, seen_path: str = None) -> dict:
    """批量同步：逐条转 z_new 入账；指纹已入账的幂等跳过。
    seen_path 为已同步指纹记录文件（缺省 fmk 目录 seen_zifu.json）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    seen_path = seen_path or os.path.join(here, "seen_zifu.json")
    seen = set()
    if os.path.exists(seen_path):
        try:
            seen = set(json.load(open(seen_path, encoding="utf-8")))
        except (ValueError, OSError):
            seen = set()
    synced, skipped = [], []
    for ev in events:
        payload = zifu_event_to_z(ev)
        if payload["z_id"] in seen:
            skipped.append(payload["z_id"])
            continue
        if not payload["statement"]:
            skipped.append(payload["z_id"])  # 无可提纯陈述，不入账
            continue
        rec = k.append_record("z_new", payload)
        seen.add(payload["z_id"])
        synced.append(rec["rec_id"])
    tmp = seen_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False)
    os.replace(tmp, seen_path)
    return {"synced": synced, "skipped": skipped}
