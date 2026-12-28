#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FMK 时序扩展自测：六组断言（方案 v0.1 第四节）。零依赖，可复跑。
原八组断言由 fmk_selftest.py 覆盖，本文件只测时序三件套与向后兼容。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmk_kernel as k
import fmk_temporal as tp

PASS, FAIL = [], []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(f"[{'OK' if cond else 'FAIL'}] {name}")


def main():
    now = time.time()
    D = 86400
    # 构造 journal 时间线：T0 建 z（hypothesis，窗 10 天）→ T0+1d 验证1 → T0+2d 验证2 → T0+3d 验证3
    t0 = now - 5 * D
    iso = lambda ts: __import__("datetime").datetime.fromtimestamp(ts).isoformat(timespec="seconds")

    entries = [
        {"kind": "z_new", "ts": iso(t0), "rec_id": "r0",
         "payload": {"z_id": "Z-T1", "did": "DID-BR-000002", "statement": "临时假说条目",
                     "evidence_ptrs": [], "tenants_verified": ["DID-BR-000002"],
                     "temporal": {"type": "hypothesis", "valid_from": t0, "valid_until": t0 + 10 * D}}},
        {"kind": "z_verify", "ts": iso(t0 + D), "rec_id": "r1",
         "payload": {"z_id": "Z-T1", "tenant_did": "DID-TENANT-B"}},
        {"kind": "z_verify", "ts": iso(t0 + 2 * D), "rec_id": "r2",
         "payload": {"z_id": "Z-T1", "tenant_did": "DID-TENANT-C"}},
        {"kind": "z_verify", "ts": iso(t0 + 3 * D), "rec_id": "r3",
         "payload": {"z_id": "Z-T1", "tenant_did": "DID-TENANT-D"}},
    ]

    # 1) as-of 时间点重放：T0+1.5d 查询只见建条人+首个验证租户（B、C、D 的验证在更晚时刻，不可见）
    pool_mid = k.recompute_states(tp.pool_as_of(entries, iso(t0 + 1.5 * D)))
    check("as-of 重放：T2 验证在更早时刻不可见",
          len(pool_mid["Z-T1"]["tenants_verified"]) == 2
          and "DID-TENANT-C" not in pool_mid["Z-T1"]["tenants_verified"]
          and "DID-TENANT-D" not in pool_mid["Z-T1"]["tenants_verified"]
          and pool_mid["Z-T1"]["state"] == "verified")
    pool_full = k.recompute_states(tp.pool_as_of(entries, iso(now)))
    check("as-of 重放：至当前时刻验证租户齐",
          len(pool_full["Z-T1"]["tenants_verified"]) == 4 and pool_full["Z-T1"]["state"] == "publishable")

    # 2) 向后兼容：无 temporal 字段的旧条目按 baseline+不限处理
    old_style = {"z_id": "Z-OLD", "did": "DID-BR-000002", "statement": "旧条目",
                 "tenants_verified": ["a", "b", "c"], "evidence_ptrs": []}
    check("旧条目 temporal 缺省为 baseline 不限",
          tp.parse_temporal(old_style) == {"type": "baseline", "valid_from": None, "valid_until": None})
    ok, _ = tp.temporal_publish_gate(old_style, now=now)
    check("旧条目时序门放行", ok)
    ok, _ = k.publish_gate(old_style, set())
    check("旧条目完整出域门放行（行为与扩展前一致）", ok)

    # 3) hypothesis 超窗 → publish 拒绝
    expired = dict(pool_full["Z-T1"])
    expired["valid_until"] = t0 + 10 * D  # 窗口 t0+10d，now=t0+5d 未超 → 先确认未超
    ok, reason = tp.temporal_publish_gate(pool_full["Z-T1"], now=now)
    check("hypothesis 未超窗放行", ok)
    ok, reason = tp.temporal_publish_gate(pool_full["Z-T1"], now=t0 + 11 * D)
    check("hypothesis 超窗拒绝", not ok and "时序出域拦截" in reason)

    # 4) conditional 过期拒绝；z_correct 续期（新 valid_until）后恢复
    cond = {"z_id": "Z-C1", "did": "DID-BR-000002", "statement": "场景条件条目",
            "tenants_verified": ["a", "b", "c"], "evidence_ptrs": [],
            "temporal": {"type": "conditional", "valid_from": t0, "valid_until": now - D}}
    ok, _ = tp.temporal_publish_gate(cond, now=now)
    check("conditional 过期拒绝", not ok)
    renewed = dict(cond, temporal={"type": "conditional", "valid_from": t0, "valid_until": now + 30 * D})
    ok, _ = tp.temporal_publish_gate(renewed, now=now)
    check("更正续期后恢复可发布资格", ok)

    # 5) baseline 永久不受限
    base = {"z_id": "Z-B1", "did": "DID-BR-000002", "statement": "永久基线条目",
            "tenants_verified": ["a", "b", "c"], "evidence_ptrs": [],
            "temporal": {"type": "baseline", "valid_from": t0, "valid_until": None}}
    ok, _ = k.publish_gate(base, set())
    check("baseline 永久条目完整出域门放行", ok)

    # 6) 新鲜度分级
    fresh_z = {"ts": iso(now - 5 * D), "temporal": {"type": "baseline", "valid_from": None, "valid_until": None}}
    aging_z = {"ts": iso(now - 60 * D), "temporal": {"type": "baseline", "valid_from": None, "valid_until": None}}
    stale_z = {"ts": iso(now - 120 * D), "temporal": {"type": "baseline", "valid_from": None, "valid_until": None}}
    check("新鲜度三级分级", tp.freshness(fresh_z, now=now) == "fresh"
          and tp.freshness(aging_z, now=now) == "aging" and tp.freshness(stale_z, now=now) == "stale")

    # 7) 链校验不破坏：扩展后原八组自测仍全绿（同进程复跑）
    rc = os.system(f'"{sys.executable}" {os.path.join(os.path.dirname(__file__), "fmk_selftest.py")} >/dev/null 2>&1')
    check("原八组自测在扩展后仍全绿", os.WEXITSTATUS(rc) == 0)

    print(f"\n时序自测结果：{len(PASS)} 过 / {len(FAIL)} 败")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
