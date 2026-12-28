#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""紫府→烛龙内核桥接自测：六组断言。零第三方依赖，可复跑，全程沙箱隔离。
覆盖：①转换字段与指纹稳定 ②幂等同步 ③无可提纯陈述跳过 ④可选四维透传与非法省略
⑤真实联调（ZIFU_HOME 沙箱写事件→同步→账本校验→四维查询→出域门不加宽）⑥三套既有自测无回归。"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fmk_kernel as k
import fmk_quad as q
import zifu_fmk_bridge as br

PASS, FAIL = [], []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(f"[{'OK' if cond else 'FAIL'}] {name}")


def iso(ts):
    import datetime
    return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def main():
    sandbox = tempfile.mkdtemp(prefix="zifu_bridge_test_")
    # FMK 路径重绑沙箱，绝不碰正本 journal/raw
    k.RAW_DIR = os.path.join(sandbox, "raw")
    os.makedirs(k.RAW_DIR)
    k.JOURNAL = os.path.join(sandbox, "journal.jsonl")
    k.SYNC_LOG = os.path.join(sandbox, "sync.log")
    k.RECEIPTS = os.path.join(sandbox, "receipts")
    seen_path = os.path.join(sandbox, "seen_zifu.json")

    # ---------- ① 转换字段正确 + 指纹稳定 ----------
    ev = {"ts": 1766880000.0, "entity": "项目甲", "kind": "upsert",
          "payload": {"statement": "项目甲完成 v0.1 交付", "kind": "upsert"}}
    z1 = br.zifu_event_to_z(ev)
    z2 = br.zifu_event_to_z(dict(ev))
    check("① 转换字段正确且指纹稳定",
          z1["did"] == "DID-ZIFU-项目甲" and z1["statement"] == "项目甲完成 v0.1 交付"
          and z1["z_id"].startswith("Z-ZF-") and z1["z_id"] == z2["z_id"]
          and z1["evidence_ptrs"] == [f"zifu:{z1['z_id']}"]
          and z1["bridge"] == "zifu_bridge")

    # ---------- ② 幂等：同事件二次同步跳过 ----------
    r1 = br.sync_zifu_events([ev], seen_path)
    n_after_first = len(k.load_journal()[0])
    r2 = br.sync_zifu_events([ev], seen_path)
    n_after_second = len(k.load_journal()[0])
    check("② 同事件二次同步幂等跳过",
          len(r1["synced"]) == 1 and r2["synced"] == [] and r2["skipped"] == [z1["z_id"]]
          and n_after_first == n_after_second)

    # ---------- ③ 无可提纯陈述跳过不抛错 ----------
    empty1 = {"ts": 1766880001.0, "entity": "空载体", "payload": None}
    empty2 = {"ts": 1766880002.0, "entity": "空载体", "payload": {}}
    r3 = br.sync_zifu_events([empty1, empty2], seen_path)
    check("③ 空 payload 跳过不入账不抛错",
          r3["synced"] == [] and len(r3["skipped"]) == 2 and len(k.load_journal()[0]) == n_after_first)

    # ---------- ④ 可选四维透传、非法省略 ----------
    ok_ev = {"ts": 1766880003.0, "entity": "实体乙",
             "payload": {"statement": "实体乙到过上海", "temporal": {"start": "2026-12-28"},
                         "spatial": {"place": "上海徐汇"}, "cause_of": "Z-ZF-ROOT", "entity": "实体乙别名"}}
    bad_ev = {"ts": 1766880004.0, "entity": "实体丙",
              "payload": {"statement": "实体丙记录", "temporal": "不是字典", "spatial": [],
                          "cause_of": 123, "entity": 456}}
    zok, zbad = br.zifu_event_to_z(ok_ev), br.zifu_event_to_z(bad_ev)
    check("④ 可选四维合法透传非法省略",
          zok.get("temporal") == {"start": "2026-12-28"} and zok.get("spatial") == {"place": "上海徐汇"}
          and zok.get("cause_of") == "Z-ZF-ROOT" and zok.get("entity") == "实体乙别名"
          and "temporal" not in zbad and "spatial" not in zbad
          and "cause_of" not in zbad and "entity" not in zbad)

    # ---------- ⑤ 真实联调：紫府沙箱写事件 → 同步 → 账本 → 四维 → 出域门 ----------
    # 紫府正本目录经环境变量 ZIFU_MM_DIR 注入（不设置时跳过集成段，①-④⑥ 照常执行）
    zifu_dir = os.environ.get("ZIFU_MM_DIR", "")
    if not zifu_dir or not os.path.isdir(zifu_dir):
        print("[SKIP] ⑤ 真实联调：未设置 ZIFU_MM_DIR（紫府 memory_machine 所在目录）")
    else:
        zifu_home = os.path.join(sandbox, "zifu_home")
        os.environ["ZIFU_HOME"] = zifu_home  # 必须在导入 memory_machine 前生效
        sys.path.insert(0, zifu_dir)
        import memory_machine as mm

        # 沙箱 raw 放一段原文，用于验证桥接不加宽出域口径
        raw_text = "这是域内绝密原文：韦韬在云栖大会说自然语言红线违背率超过百分之八十。"
        open(os.path.join(k.RAW_DIR, "secret.txt"), "w", encoding="utf-8").write(raw_text)

        mm.record("联调项目", "upsert", {"statement": "联调项目完成紫府对接实测"})
        mm.record("联调项目", "upsert", {"statement": "联调项目到过上海徐汇",
                                         "spatial": {"place": "上海徐汇", "lat": 31.19, "lng": 121.44}})
        mm.record("联调项目", "upsert", {"statement": "联调项目因对接实测而立项",
                                         "cause_of": None})  # cause_of 非法省略，仅测透传边界
        mm.record("泄密事件", "observed", {"statement": raw_text})  # 抄原文的陈述，出域门须拦
        events = mm.read_events()
        r5 = br.sync_zifu_events(events, seen_path)
        entries, _ = k.load_journal()  # 链校验：篡改即抛错
        pool = k.recompute_states(k.pool_state(entries))
        bridged = [z for z in pool.values() if z.get("bridge") == "zifu_bridge"]
        tl = q.entity_timeline(entries, "DID-ZIFU-联调项目")
        check("⑤a 真实联调入账且账本链完整",
              len(r5["synced"]) == 4 and len(entries) == n_after_first + 4 and len(bridged) == n_after_first + 4
              and len(tl) == 3)
        hits = q.query_by_place(entries, "上海")
        cause_zid = br.zifu_event_to_z([e for e in events
                                        if e["payload"].get("statement") == "联调项目因对接实测而立项"][0])["z_id"]
        chain, ring = q.cause_chain(entries, cause_zid)
        check("⑤b 四维查询命中（空间/属性时间线）",
              len(hits) == 1 and hits[0][1]["place"] == "上海徐汇" and len(tl) == 3
              and chain == [cause_zid] and ring is False)
        # 出域门不加宽：K 门照旧拦截（桥接条目仅 1 租户）
        leak_z = next(z for z in pool.values() if z["statement"] == raw_text)
        ok_k, reason_k = k.publish_gate(leak_z, k.raw_guard_fingerprints())
        check("⑤c 出域门不加宽：K 门与原文门照旧拦截",
              not ok_k and "K 租户门" in reason_k)
        # 补满三租户后，抄原文的桥接条目仍被原文门拦截
        for did in ["DID-A", "DID-B", "DID-C"]:
            k.append_record("z_verify", {"z_id": leak_z["z_id"], "tenant_did": did})
        entries2, _ = k.load_journal()
        pool2 = k.recompute_states(k.pool_state(entries2))
        leak_z2 = pool2[leak_z["z_id"]]
        ok_raw, reason_raw = k.publish_gate(leak_z2, k.raw_guard_fingerprints())
        check("⑤d 三租户满额后抄原文桥接条目仍被原文门拦截",
              not ok_raw and "原文出域" in reason_raw)

    # ---------- ⑥ 三套既有自测复跑无回归 ----------
    rc1 = os.system(f'"{sys.executable}" {os.path.join(HERE, "fmk_selftest.py")} >/dev/null 2>&1')
    rc2 = os.system(f'"{sys.executable}" {os.path.join(HERE, "fmk_temporal_selftest.py")} >/dev/null 2>&1')
    rc3 = os.system(f'"{sys.executable}" {os.path.join(HERE, "fmk_quad_selftest.py")} >/dev/null 2>&1')
    check("⑥ 三套既有自测复跑仍全绿",
          os.WEXITSTATUS(rc1) == 0 and os.WEXITSTATUS(rc2) == 0 and os.WEXITSTATUS(rc3) == 0)

    shutil.rmtree(sandbox, ignore_errors=True)
    print(f"\n桥接自测结果：{len(PASS)} 过 / {len(FAIL)} 败")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
