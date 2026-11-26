# QA0629复查入口

全部命令使用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，设置 `PYTHONDONTWRITEBYTECODE=1`，在本目录运行；输出拒绝覆盖。

1. `preserve.py before` —— 与QA0626 `preserve.py` 逐字节相同 → `preservation-before.json`、`preserve-before.log`。
2. `mechanism.py` —— 重算QA0611完成可见掩膜并断言与冻结文件逐值一致；逐项记录QA0628仅可见性帧对的阻断项 → `mechanism.json`、`a|b-mechanism-terms.npz`、`mechanism-first.log`。约16s。
3. `mechanism_distance.py` —— 被语义阻断帧对到语义掩膜边缘、原生足迹的距离 → `mechanism-distance.json`、`mechanism-distance-first.log`。
4. `temporal_basis_availability.py` —— 只用掩膜统计时间依据可用性（不看RGB、接缝） → `temporal-basis-availability.json`、`temporal-basis-first.log`。
5. `preserve.py after` → `preservation-after.json`、`preserve-after.log`。

第4步结果显示预定独立依据不可区分，按计划的停止规则没有写预登记、没有运行准入实验或渲染。只提交脚本与说明文档；npz、json、日志不入库。
