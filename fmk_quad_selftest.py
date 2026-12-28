#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""烛龙内核四维补齐自测：八组断言（方案 v0.1 第四节）。零依赖，可复跑。
覆盖空间维（spatial/query_by_place）、因果维（cause_of/cause_chain）、
属性维（entity_timeline），并复跑时序自测与原八组自测确认无回归。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmk_quad as q

PASS, FAIL = [], []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(f"[{'OK' if cond else 'FAIL'}] {name}")


def iso(ts):
    import datetime
    return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def main():
    import time
    now = time.time()
    D = 86400

    # ---------- 空间维 ----------
    # 1) spatial 缺省 None 向后兼容：无 spatial 字段、spatial 非法值均不抛错、返回 None
    check("① spatial 缺省/非法返回 None 向后兼容",
          q.parse_spatial({"statement": "无空间标注"}) is None
          and q.parse_spatial({"spatial": "不是字典"}) is None
          and q.parse_spatial({"spatial": {}}) is None
          and q.parse_spatial({"spatial": {"place": "上海", "lat": "31.2", "lng": None}}) == {"place": "上海"})

    # 2) spatial 有值按地点过滤命中：三条目两处地点，关键词只命中其一
    entries_sp = [
        {"kind": "z_new", "ts": iso(now), "payload": {"z_id": "Z-SP1", "spatial": {"place": "上海徐汇", "lat": 31.19, "lng": 121.44}}},
        {"kind": "z_new", "ts": iso(now), "payload": {"z_id": "Z-SP2", "spatial": {"place": "深圳南山", "relation": "办公地"}}},
        {"kind": "z_new", "ts": iso(now), "payload": {"z_id": "Z-SP3"}},  # 无 spatial，永不命中
    ]
    hits = q.query_by_place(entries_sp, "上海")
    check("② 按地点过滤命中且无关条目不混入",
          len(hits) == 1 and hits[0][0] == "Z-SP1" and hits[0][1]["place"] == "上海徐汇"
          and q.query_by_place(entries_sp, "深圳")[0][0] == "Z-SP2"
          and q.query_by_place(entries_sp, "  ") == []
          and q.query_by_place(entries_sp, "杭州") == [])

    # ---------- 因果维 ----------
    # 3) cause_of 三级链 A→B→C 完整回溯：查 A 得 [A, B, C]
    def z(zid, cause=None):
        p = {"z_id": zid}
        if cause:
            p["cause_of"] = cause
        return {"kind": "z_new", "ts": iso(now), "payload": p}

    entries_c = [z("Z-A", "Z-B"), z("Z-B", "Z-C"), z("Z-C")]
    chain, ring = q.cause_chain(entries_c, "Z-A")
    check("③ 三级因果链完整回溯 A→B→C", chain == ["Z-A", "Z-B", "Z-C"] and ring is False)

    # 4) 因果环 A→B→A：标记 ring=True，不无限递归
    entries_ring = [z("Z-A", "Z-B"), z("Z-B", "Z-A")]
    chain, ring = q.cause_chain(entries_ring, "Z-A")
    check("④ 因果环安全截断 ring=True", chain == ["Z-A", "Z-B"] and ring is True)

    # 5) 悬空指向：cause_of 指向不存在的条目，返回截断链不抛错；查询不存在条目同样安全
    entries_dangle = [z("Z-A", "Z-GHOST")]
    chain, ring = q.cause_chain(entries_dangle, "Z-A")
    check("⑤ 悬空指向安全截断不抛错", chain == ["Z-A", "Z-GHOST"] and ring is False
          and q.cause_chain(entries_dangle, "Z-NOPE") == (["Z-NOPE"], False))

    # ---------- 属性维 ----------
    # 6) entity_timeline 按实体聚合且时间有序：三事件乱序写入，输出按时间升序
    ent = "DID-BR-000002"
    entries_t = [
        {"kind": "z_new", "ts": iso(now - 2 * D), "payload": {"z_id": "Z-E2", "did": ent, "state": "第二态"}},
        {"kind": "z_new", "ts": iso(now - 3 * D), "payload": {"z_id": "Z-E1", "entity": ent, "statement": "初始状态"}},
        {"kind": "z_new", "ts": iso(now - D), "payload": {"z_id": "Z-E3", "did": ent, "statement": "第三态"}},
        {"kind": "z_new", "ts": iso(now), "payload": {"z_id": "Z-E4", "did": "DID-OTHER", "statement": "无关条目"}},
    ]
    rows = q.entity_timeline(entries_t, ent)
    check("⑥ 时间线按实体聚合且时间有序",
          [r[2] for r in rows] == ["Z-E1", "Z-E2", "Z-E3"] and rows[0][1] == "z_new")

    # 7) 无关实体不串线：查另一实体只回它自己的条目；ts 解析失败条目跳过
    rows_other = q.entity_timeline(entries_t, "DID-OTHER")
    entries_bad = entries_t + [{"kind": "z_new", "ts": "不是时间", "payload": {"z_id": "Z-BAD", "did": ent, "statement": "坏时间戳"}}]
    check("⑦ 无关实体不串线且坏时间戳跳过",
          [r[2] for r in rows_other] == ["Z-E4"]
          and [r[2] for r in q.entity_timeline(entries_bad, ent)] == ["Z-E1", "Z-E2", "Z-E3"])

    # 8) 无回归：复跑时序自测（12 断言）与原八组自测（8 断言）仍全绿
    here = os.path.dirname(os.path.abspath(__file__))
    rc1 = os.system(f'"{sys.executable}" {os.path.join(here, "fmk_temporal_selftest.py")} >/dev/null 2>&1')
    rc2 = os.system(f'"{sys.executable}" {os.path.join(here, "fmk_selftest.py")} >/dev/null 2>&1')
    check("⑧ 时序自测与原八组自测复跑仍全绿",
          os.WEXITSTATUS(rc1) == 0 and os.WEXITSTATUS(rc2) == 0)

    print(f"\n四维自测结果：{len(PASS)} 过 / {len(FAIL)} 败")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
