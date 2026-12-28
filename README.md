# 烛龙记忆内核（Zhulong Memory Kernel / FMK）

**有限时空论的工程化：任一时刻有限可验、跨版本无界生长的记忆内核。**

烛龙，出自《山海经》：睁眼为昼、闭眼为夜，司掌时间明暗——正合时序记忆的定位。

烛龙记忆内核是一个总名，涵盖两个组件：

- **烛龙内核（FMK，联邦记忆内核）**：可信账本层——append-only 账本、prev-hash 链式指纹、K=3 租户门、原文不出域滑窗、时序出域门、断联降级；
- **紫府插件（接入层）**：外部智能体（Claude Code、Codex 等）接入记忆，事件流按时间窗读取（另仓发布）；经桥接件 `zifu_fmk_bridge` 把事件流提纯同步进 FMK 账本。

代码标识保持 `FMK` 不变；对外展示用「烛龙内核 / 烛龙记忆内核」。

## 道统：为什么是「有限时空」

一个声称「可验证生长」的认知体系，其记忆层必须本身就是有限时空的：

| 方法论 | 内核对应件 |
|---|---|
| 任一时刻有限可验 | as-of 时间重放、时序门、K=3 租户门、原文不出域滑窗 |
| 跨版本无界生长 | append-only 账本，只增不改；新维度全部外挂追加 |
| 锚点稳定、跨版本演化 | 不变量（链校验、出域门）任一时刻稳定，新维度向后兼容叠加 |
| 进化有账 | journal 逐条 prev-hash 链式指纹，篡改可检 |
| 认知半径决定理解上限 | 本地原始档案永不出域，journal 只记提纯层 |

详见 [docs/道统口径.md](docs/道统口径.md)。

## 四维记忆

| 维度 | 状态 | 能力 |
|---|---|---|
| 时间 | ✅ v0.1 | as-of 时间点重放、temporal 时序字段（baseline/conditional/hypothesis）、新鲜度分级、时序出域门 |
| 空间 | ✅ v0.1 | `spatial` 可选字段（place/lat/lng/relation），按地点过滤查询 |
| 因果 | ✅ v0.1（引用与回溯） | `cause_of` 指针、因果链回溯、环检测、悬空安全截断（因果建模属后续方向，本版诚实不做） |
| 属性 | ✅ v0.1 | `entity_timeline` 按实体聚合属性变更时间线 |

四维全部为查询与标注层，不进出域门——扩展不改变任何门的判定结果。

## 快速开始

零第三方依赖，Python 3.8+。

```bash
git clone https://github.com/tanbopiao/zhulong-memory-kernel.git
cd zhulong-memory-kernel
python3 fmk_selftest.py              # 原八组断言
python3 fmk_temporal_selftest.py     # 时序 12 断言
python3 fmk_quad_selftest.py         # 四维 8 断言（含前两套复跑）
python3 zifu_fmk_bridge_selftest.py  # 紫府桥接 9 断言（含前三套复跑）
```

四套自测共 37 断言，全绿即验证通过。桥接自测的集成段（真实联调）需环境变量 `ZIFU_MM_DIR` 指向紫府 `memory_machine.py` 所在目录，未设置时自动跳过、其余断言照常执行。

## 紫府接入层桥接

`zifu_fmk_bridge` 把紫府事件流按时间窗同步进 FMK 可信账本：

- 紫府事件 → FMK 提纯条目：实体映射为身份标识、payload 提炼陈述、证据指针指向事件指纹；
- 全程走 `append_record` 唯一写入口，不旁路写 journal；
- 幂等：同一事件指纹只入账一次；
- 出域仍过 FMK 三道门，桥接不加宽口径（自测 ⑤c/⑤d 实证）。

```python
import zifu_fmk_bridge as br

events = zifu_read_events(since_ts=...)   # 紫府 read_events 时间窗读回
result = br.sync_zifu_events(events, seen_path="seen_zifu.json")
# result = {"synced": [...], "skipped": [...]}
```

```python
import fmk_kernel as k
import fmk_temporal as tp
import fmk_quad as q

# 提纯新记忆（append-only，journal 只记提纯层）
k.distill("Z-001", "实测结论：提示词软约束不可靠（提纯陈述）", ["sha256:pointer-to-raw"])

# 多租户验证 → K=3 达 publishable
for did in ["DID-A", "DID-B", "DID-C"]:
    k.append_record("z_verify", {"z_id": "Z-001", "tenant_did": did})

entries, _ = k.load_journal()
pool = k.recompute_states(k.pool_state(entries))

# 四维查询
chain, ring = q.cause_chain(entries, "Z-001")      # 因果回溯
rows = q.entity_timeline(entries, "DID-A")          # 属性时间线
hits = q.query_by_place(entries, "上海")            # 空间过滤
pool_mid = tp.pool_as_of(entries, "2026-12-28T12:00:00")  # as-of 重放
```

节点身份与上报令牌经环境变量注入：`FMK_SELF_DID`、`FMK_CAPTURE_TOKEN`。不设置时内核以本地模式运行（上报通道不携带令牌）。

## 设计要点

- **append-only**：唯一写入口 `append_record`，只增不覆盖；更正走 `z_correct` 追加条目。
- **链式指纹**：journal 逐条 prev-hash ＋内容指纹，任何历史行篡改即校验失败。
- **K 租户门**：独立租户验证 ≥3 才可发布，防单点污染。
- **原文不出域**：`raw/` 目录原文指纹库仅本地持有；出域陈述经滑窗子串比对，命中原文即拦截。
- **时序门**：hypothesis 超窗 / conditional 过期拒绝出域；续期走更正条目。
- **断联降级**：上报失败返回 False 不抛错，本地池权威，幂等重投。
- **可整件摘除**：时序、四维均为外挂文件，摘除即回原状。

## 许可

Apache-2.0。署名：火斗云智AIOS（huodouai.com）。
