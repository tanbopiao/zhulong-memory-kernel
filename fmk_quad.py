#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""烛龙内核四维补齐扩展 v0.1（空间/因果/属性演化）

空间维：spatial 可选字段（place/lat/lng/relation），按地点过滤。
因果维：cause_of 可选字段（指向被解释条目），因果链回溯＋环检测。
属性维：entity_timeline 按实体聚合属性变更时间线。
不变量：append-only、链校验、K 门、原文不出域、时序门——全部原样保持。
零第三方依赖。字段缺失/指向悬空一律安全回落，不抛错。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmk_temporal as tp

# ---------- 空间维 ----------

def parse_spatial(payload: dict):
    """解析条目 spatial 块；缺失/非法返回 None（向后兼容，不抛错）。"""
    s = payload.get("spatial")
    if not isinstance(s, dict):
        return None
    out = {}
    if isinstance(s.get("place"), str) and s["place"]:
        out["place"] = s["place"]
    for k in ("lat", "lng"):
        if isinstance(s.get(k), (int, float)):
            out[k] = float(s[k])
    if isinstance(s.get("relation"), str) and s["relation"]:
        out["relation"] = s["relation"]
    return out or None


def query_by_place(entries, keyword):
    """按地点关键词过滤含 spatial 标注的条目，返回 [(z_id, spatial)]。"""
    hits = []
    kw = str(keyword).strip()
    if not kw:
        return hits
    for rec in entries:
        if rec.get("kind") != "z_new":
            continue
        sp = parse_spatial(rec["payload"])
        if sp and kw in sp.get("place", ""):
            hits.append((rec["payload"]["z_id"], sp))
    return hits


# ---------- 因果维 ----------

def _cause_map(entries):
    """从 journal 提取 cause_of 映射：{解释条目 z_id: 被解释条目 z_id}。"""
    m = {}
    for rec in entries:
        if rec.get("kind") == "z_new":
            c = rec["payload"].get("cause_of")
            if isinstance(c, str) and c:
                m[rec["payload"]["z_id"]] = c
    return m


def cause_chain(entries, z_id, max_depth=32):
    """回溯因果链：从 z_id 沿 cause_of 向上追「因为什么」，返回 (链条列表, 是否遇环)。
    链条形如 [z_id, 它的解释, 解释的解释, ...]；悬空指向安全截断。"""
    m = _cause_map(entries)
    chain, seen, ring = [z_id], {z_id}, False
    cur = z_id
    depth = 0
    while depth < max_depth:
        nxt = m.get(cur)
        if not nxt:
            break
        if nxt in seen:
            ring = True
            break
        chain.append(nxt)
        seen.add(nxt)
        cur = nxt
        depth += 1
    return chain, ring


# ---------- 属性维 ----------

def entity_timeline(entries, entity):
    """按实体聚合属性变更时间线：收集 entity 字段匹配的条目，按时间排序。
    返回 [(ts, kind, z_id, 摘要)]；时间解析失败的条目跳过。"""
    rows = []
    for rec in entries:
        p = rec.get("payload", {})
        if p.get("entity") != entity and p.get("did") != entity:
            continue
        ts = tp._ts(rec.get("ts"))
        if ts is None:
            continue
        summary = p.get("statement") or p.get("correct_rec") or p.get("state") or rec.get("kind", "")
        rows.append((ts, rec.get("kind", ""), p.get("z_id", ""), str(summary)[:80]))
    rows.sort(key=lambda r: r[0])
    return rows
