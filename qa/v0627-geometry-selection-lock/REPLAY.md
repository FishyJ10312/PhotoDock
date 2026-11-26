# QA0627复查入口

全部命令使用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，设置 `PYTHONDONTWRITEBYTECODE=1`，在本目录运行。输出拒绝覆盖已有文件，复跑请另建同级目录。

1. `preserve.py before` —— 与QA0626 `preserve.py` 逐字节相同（SHA256 d54627d6…de0c）。只读运行状态、数据库、原片SHA、设置与118运行文件指纹 → `preservation-before.json`。
2. `lock_selection.py` —— 只读QA0626冻结模型与结果，逐帧重算并与冻结RGB栈／资格逐值比较；三张PNG、完整接缝、最坏边资格、53目标覆盖均须相同，否则写 `replay-FAILED*.json` 并停止。通过后计算strict锁定与诊断变体 → `replay-check.json`、`lock-result.json`、`a/`、`b/`（锁定PNG、模式图、锁定来源栈）。约62s，峰值RSS约2.5GiB。
3. `audit_and_render.py` —— 统计缺口处逐像素合格来源数 → `mesh-support-gap-audit.json`；渲染全部26窗原生100%三联 → `comparisons/`。约2s。
4. `preserve.py after` —— 与本轮before逐项比较，不同则断言失败 → `preservation-after.json`。

首次运行日志：`lock-first.log`、`audit-render-first.log`、`preserve-after.log`（before的标准输出未单独存档，结果在 `preservation-before.json`）。本轮没有失败后重跑。

`a/`、`b/` 中的 `*-locked-source-stack.npy`、PNG与JSON均为可再生数据，不提交到仓库；只提交脚本与说明文档。

## 仍失败的门

实拍完整几何、每处三个真实无人物无影来源、所有腿脚轮架和整影、全域内外接缝≤2码均未通过；锁定结果与原相机映射逐码相同，运行版未更新。
