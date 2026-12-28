#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FMK v0.1 自测：覆盖五条核心规则的代码级断言。零依赖，可复跑。"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmk_kernel as k

PASS = []
FAIL = []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(f"[{'OK' if cond else 'FAIL'}] {name}")


def main():
    sandbox = tempfile.mkdtemp(prefix="fmk_test_")
    os.makedirs(os.path.join(sandbox, "raw"))
    open(os.path.join(sandbox, "raw", "secret_note.txt"), "w", encoding="utf-8").write(
        "这是绝密原文：某厂商在行业大会称自然语言红线违背率超过百分之八十，此句为域内原文。")
    # 重绑内核路径到沙箱
    k.RAW_DIR = os.path.join(sandbox, "raw")
    k.JOURNAL = os.path.join(sandbox, "journal.jsonl")
    k.SYNC_LOG = os.path.join(sandbox, "sync.log")
    k.RECEIPTS = os.path.join(sandbox, "receipts")

    # 1) 提纯与追加：z_new + 三租户验证
    k.distill("Z-TEST-001", "提示词软约束不保险：实测红线违背率超 80%（提纯陈述，出处见证据指针）",
              ["sha256:pointer-to-raw"])
    for did in ["DID-LOCAL-0001", "DID-TENANT-B", "DID-TENANT-C"]:
        k.append_record("z_verify", {"z_id": "Z-TEST-001", "tenant_did": did})
    entries, _ = k.load_journal()
    pool = k.recompute_states(k.pool_state(entries))
    z = pool["Z-TEST-001"]
    check("三租户验证后达 publishable", z["state"] == "publishable")

    # 2) 同租户重复验证不计数
    k.append_record("z_verify", {"z_id": "Z-TEST-001", "tenant_did": "DID-LOCAL-0001"})
    entries, _ = k.load_journal()
    pool = k.recompute_states(k.pool_state(entries))
    check("同租户重复验证不累加", len(pool["Z-TEST-001"]["tenants_verified"]) == 3)

    # 3) K 租户门：仅 2 租户不得发布
    k.distill("Z-TEST-002", "双租户验证条目", ["ptr"])
    k.append_record("z_verify", {"z_id": "Z-TEST-002", "tenant_did": "DID-TENANT-B"})
    entries, _ = k.load_journal()
    pool = k.recompute_states(k.pool_state(entries))
    ok, reason = k.publish_gate(pool["Z-TEST-002"], set())
    check("K 门拦截 2 租户条目", not ok and "K 租户门" in reason)

    # 4) 原文不出域：statement 抄原文 → 拦截；提纯陈述 → 放行
    fps = k.raw_guard_fingerprints()
    bad = {"z_id": "Z-BAD", "did": "DID-LOCAL-0001", "statement":
           "绝密原文：某厂商在行业大会称自然语言红线违背率超过百分之八十",
           "tenants_verified": ["a", "b", "c"], "evidence_ptrs": []}
    ok, reason = k.publish_gate(bad, fps)
    check("原文出域拦截命中", not ok and "原文出域" in reason)
    good = {"z_id": "Z-GOOD", "did": "DID-LOCAL-0001", "statement":
            "实测自然语言红线违背率超 80%，提示词软约束不可靠（提纯）",
            "tenants_verified": ["a", "b", "c"], "evidence_ptrs": ["ptr"]}
    ok, _ = k.publish_gate(good, fps)
    check("提纯陈述放行", ok)

    # 5) 只增不覆盖：更正走 z_correct 追加，历史行不变
    before = open(k.JOURNAL, encoding="utf-8").read()
    k.append_record("z_correct", {"z_id": "Z-TEST-001", "correct_rec": "更正：口径为实测样本统计"})
    after = open(k.JOURNAL, encoding="utf-8").read()
    check("更正为追加不覆盖", before in after and len(after) > len(before))

    # 6) 链校验：篡改历史行即报错
    lines = after.split("\n")
    rec0 = json.loads(lines[0])
    rec0["payload"]["z_id"] = "TAMPERED"
    lines[0] = json.dumps(rec0, ensure_ascii=False)
    tampered = os.path.join(sandbox, "tampered.jsonl")
    open(tampered, "w", encoding="utf-8").write("\n".join(lines))
    old_journal = k.JOURNAL
    k.JOURNAL = tampered
    try:
        k.load_journal()
        chain_ok = False
    except ValueError:
        chain_ok = True
    k.JOURNAL = old_journal
    check("journal 链篡改可检", chain_ok)

    # 7) 降级不阻塞：publish_to_hub 对不可达中枢返回 False 不抛（用坏 hub 模拟）
    pkg = k.build_publish_package(pool["Z-TEST-001"])
    ok, info = k.publish_to_hub("https://127.0.0.1:1", pkg)
    check("中枢不可达降级不抛错", ok is False)

    shutil.rmtree(sandbox, ignore_errors=True)
    print(f"\n自测结果：{len(PASS)} 过 / {len(FAIL)} 败")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
