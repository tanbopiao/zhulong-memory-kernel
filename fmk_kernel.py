#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""烛龙记忆内核（FMK，联邦记忆内核）v0.1（S1 冷启动收敛层）

铁律：append-only（只增不覆盖）；原文不出域（publish 门代码级校验）；
     K 租户门（独立租户 ≥K=3 才可发布）；断联降级本地池，幂等重投；
     journal 逐条 prev-hash 链式指纹，sync.log 审计。
零第三方依赖。节点身份与上报令牌经环境变量注入（FMK_SELF_DID / FMK_CAPTURE_TOKEN），
不硬编码、不写入任何输出。
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(HERE, "raw")
JOURNAL = os.path.join(HERE, "journal.jsonl")
SYNC_LOG = os.path.join(HERE, "sync.log")
RECEIPTS = os.path.join(HERE, "receipts")
K_REQUIRED = 3
SELF_DID = os.environ.get("FMK_SELF_DID", "DID-LOCAL-0001")  # 本域节点身份锚

TOKEN = os.environ.get("FMK_CAPTURE_TOKEN", "")  # 上报通道令牌，环境变量注入


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _sha256(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def log_sync(direction: str, detail: str):
    with open(SYNC_LOG, "a", encoding="utf-8") as f:
        f.write(f"{_now()} {direction} {detail}\n")


def load_journal():
    """返回 (条目列表, 链尾哈希)。校验整条 prev-hash 链，篡改即抛错。"""
    entries, prev = [], "GENESIS"
    if not os.path.exists(JOURNAL):
        return entries, prev
    with open(JOURNAL, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("prev_hash") != prev:
                raise ValueError(f"journal 链校验失败：{rec.get('rec_id')}")
            expected = _sha256({"kind": rec["kind"], "payload": rec["payload"],
                                "ts": rec["ts"], "prev_hash": rec["prev_hash"]})
            if rec.get("entry_hash") != expected:
                raise ValueError(f"journal 内容指纹校验失败：{rec.get('rec_id')}")
            prev = rec["entry_hash"]
            entries.append(rec)
    return entries, prev


def append_record(kind: str, payload: dict) -> dict:
    """append-only 唯一写入口：kind ∈ {z_new, z_verify, z_correct, z_state}。"""
    _, prev = load_journal()
    body = {"kind": kind, "payload": payload, "ts": _now()}
    entry_hash = _sha256({**body, "prev_hash": prev})
    rec = {**body, "prev_hash": prev, "entry_hash": entry_hash,
           "rec_id": f"rec-{int(time.time()*1000)}-{entry_hash[:8]}"}
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def pool_state(entries):
    """从 journal 重放出各 z 的当前状态（本地权威，云端不直接写本地）。"""
    pool = {}
    for rec in entries:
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


def recompute_states(pool):
    """状态机：verified 计数≥K 即达 publishable（draft→verified→publishable 只前进）。"""
    for z in pool.values():
        n = len(z["tenants_verified"])
        if n >= K_REQUIRED and z["state"] != "publishable":
            z["state"] = "publishable"
            z["history"].append(("", f"auto->publishable(n={n})"))
        elif n >= 1 and z["state"] == "draft":
            z["state"] = "verified"
    return pool


def raw_guard_fingerprints():
    """raw/ 目录原文指纹库：逐文件紧凑文本（仅本地持有，永不出域），供出域门滑窗子串比对。"""
    texts = []
    if os.path.isdir(RAW_DIR):
        for fn in os.listdir(RAW_DIR):
            path = os.path.join(RAW_DIR, fn)
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            compact = "".join(text.split())
            if compact:
                texts.append(compact)
    return {"texts": texts}


def publish_gate(z, raw_fps):
    """出域门：K 租户门 + 原文不出域校验（滑窗子串，无视对齐偏移）+ 时序门（v0.1 时序扩展）。
    时序门经 fmk_temporal 提供；该文件缺失时自动退回原两道门（可整文件摘除回滚）。返回 (bool, 原因)。"""
    if len(z["tenants_verified"]) < K_REQUIRED:
        return False, f"K 租户门未达（{len(z['tenants_verified'])}/{K_REQUIRED}）"
    texts = raw_fps.get("texts", []) if isinstance(raw_fps, dict) else []
    compact = "".join(z["statement"].split())
    W, STEP = 16, 4
    for i in range(0, max(1, len(compact) - W + 1), STEP):
        w = compact[i:i + W]
        for t in texts:
            if w in t:
                return False, "原文出域拦截：statement 与 raw/ 原文片段指纹命中"
    try:
        import fmk_temporal as _tp
        ok, reason = _tp.temporal_publish_gate(z)
        if not ok:
            return False, reason
    except ImportError:
        pass
    return True, "OK"


def build_publish_package(z) -> dict:
    """出域包：仅提纯层（statement/evidence 指针），raw 内容永不进包。"""
    return {
        "z_id": z["z_id"],
        "did": z["did"],
        "ts": int(time.time()),
        "statement": z["statement"],
        "evidence_ptrs": z.get("evidence_ptrs", []),
        "tenants_verified": len(z["tenants_verified"]),
    }


def publish_to_hub(hub: str, pkg: dict):
    """经已验证网关真值通道上报；幂等回执落 receipts/。失败返回 False 不抛。"""
    os.makedirs(RECEIPTS, exist_ok=True)
    rp = os.path.join(RECEIPTS, f"fmk_{pkg['z_id']}.json")
    if os.path.exists(rp) and json.load(open(rp, encoding="utf-8")).get("succeeded"):
        return True, "此前已成功，幂等跳过"
    body = json.dumps({"key": pkg["z_id"], "value": {
        "did": pkg["did"], "ts": pkg["ts"], "content": {
            "type": "fmk_semantic_unit", "statement": pkg["statement"],
            "evidence_ptrs": pkg["evidence_ptrs"],
            "tenants_verified": pkg["tenants_verified"]}}}, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{hub}/api/report/truth", data=body, method="POST")
    req.add_header("X-DID", SELF_DID)
    if TOKEN:
        req.add_header("X-Capture-Token", TOKEN)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ok = resp.status == 200
            reply = json.loads(resp.read().decode("utf-8", "replace")) if ok else {}
            receipt = {"ts": _now(), "http_code": resp.status, "succeeded": ok, "reply": reply}
    except urllib.error.HTTPError as e:
        receipt = {"ts": _now(), "http_code": e.code, "succeeded": False,
                   "reply": {"error": e.read().decode("utf-8", "replace")[:200]}}
    except Exception as e:
        receipt = {"ts": _now(), "http_code": -1, "succeeded": False,
                   "reply": {"error": f"{type(e).__name__}: {e}"[:200]}}
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(receipt, f, ensure_ascii=False, indent=2)
    log_sync("PUBLISH", f"{pkg['z_id']} succeeded={receipt['succeeded']}")
    return receipt["succeeded"], receipt


def distill(z_id: str, statement: str, evidence_ptrs: list, did: str = None):
    """提纯新 z：本地原始档案永不出域，journal 只记提纯层。"""
    return append_record("z_new", {"z_id": z_id, "did": did or SELF_DID, "statement": statement,
                                   "evidence_ptrs": evidence_ptrs, "tenants_verified": [did or SELF_DID]})
