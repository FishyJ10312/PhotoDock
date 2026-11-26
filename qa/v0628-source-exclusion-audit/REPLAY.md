# QA0628复查入口

全部命令使用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，设置 `PYTHONDONTWRITEBYTECODE=1`，在本目录运行；输出拒绝覆盖。

1. `preserve.py before` —— 与QA0626 `preserve.py` 逐字节相同 → `preservation-before.json`、`preserve-before.log`。
2. `exclusion_audit.py` —— 每个缺口像素×24帧的原因位集，断言与冻结资格逐值一致；单一原因误报可达三来源计数；53目标逐项 → `exclusion-audit.json`、`a|b/gap-exclusion-bits.npz`、`audit-first.log`。约6s。
3. `evidence_split.py` —— 把RGB证据与几何证据分开计数（首次运行合并条件几乎无法区分，原结果保留） → `evidence-split.json`、`a|b/rgb-evidence.npz`、`evidence-split-first.log`。
4. `render_and_rank.py` —— 首次运行写 `comparisons/`（窄窗版式截断，保留）与 `target-ranking.json`；`render_and_rank.py comparisons-v2` 只重排版式 → `comparisons-v2/`。
5. `preserve.py after` → `preservation-after.json`、`preserve-after.log`。

只提交脚本与说明文档；npz、json、PNG、日志为可再生数据，不入库。

本轮未改变任何资格、掩膜或门槛，没有新成片；53目标完整清除仍为0，运行版未更新。
