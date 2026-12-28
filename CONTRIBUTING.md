# 贡献指南

欢迎 Issue 与 PR。约定：

1. **零第三方依赖**：内核与扩展只用 Python 标准库；
2. **扩展纪律**：可选字段、向后兼容、外挂文件、可整件摘除；不改动既有门的判定结果；
3. **自测必附**：新能力必须附带可复跑断言，并复跑既有三套自测确认零回归；
4. **append-only**：不接受改写历史语义的 PR；
5. 提交前 `python3 fmk_selftest.py && python3 fmk_temporal_selftest.py && python3 fmk_quad_selftest.py` 全绿。
