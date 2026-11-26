# QA0630复查入口

全部命令使用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，设置 `PYTHONDONTWRITEBYTECODE=1`，在本目录运行；输出拒绝覆盖。

1. `preserve.py before` —— 与QA0626 `preserve.py` 逐字节相同 → `preservation-before.json`、`preserve-before.log`。
2. `CLEAN-CRITERION.md` —— 在任何计算前写定并推送（提交e8f281a），SHA256记录在 `CLEAN-CRITERION.sha256`，`ring-audit.json` 中再次记录。
3. `ring_audit.py` —— 环内帧对的非RGB特征、描述性RGB统计、64px棋盘拟合／留出的规则搜索 → `ring-audit.json`、`ring-audit-first.log`。约3s。
4. `preserve.py after` → `preservation-after.json`、`preserve-after.log`。

结果未达到干净标准，按标准停止：没有预登记、准入实验或渲染。只提交脚本与说明文档；json、日志不入库。
