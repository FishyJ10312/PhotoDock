# QA0617复核与全新目录重放

原目录保留协议、所有首次失败、六边/两路径原始观测和累计闭环复核；不覆盖生成文件。公开原图只读，私照仅SHA校验。

## 不写结果的软件复核

```sh
P='PROJECT_ROOT/packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3'
PYTHONDONTWRITEBYTECODE=1 "$P" -m unittest -v test_path_certificate test_native_path_trace
```

预期9个不同控制通过；原生积分控制包含静止光度变化、真实每跳1px累计3px以及中间可见性损失，不代替实拍质量。`cumulative-native-cycle-red.log`保存实际路径闭环总和未约束的反例；修后用原观测复核，没有重测。

## 新目录复核当前最终方法

在现有 `qa/` 下建全新同级目录，仅复制顶层 `.py` 和 `protocol-before-real.json`，保留兄弟QA0616/0615身份。使用上述Python并为每次调用设置 `PYTHONDONTWRITEBYTECODE=1`：

1. `prepare_paths.py`：先冻结同两路径、六边、原角色和完整可见查询集合。
2. `run_finite_probe.py`：预算180秒，固定六边及两独立原生路径，不失败后换帧。新支持预期0；脚本结束不等于清除通过。
3. 新鲜重放的当前方法已经包含路径闭环之和检查，可直接读取 `real/result.json` 和原生trace数组。原项目的 `recheck_and_audit.py`是对首次测量v1的追加策略核查，会检查`first-measurement-source/`，不要把它当新目录的普通生成步骤。

当前目录的原始追踪方法源码在 `first-measurement-source/`，SHA匹配误差前准备记录；后补的累计闭环门从既有NPZ导出，最终结果在 `final-audit/`，初版 `real/`未覆盖。协议0.5px/0.3px、节点、角色、查询、RGB和遮罩均未改变。

`verify_inputs.py`强制核验QA0616的151冻结项、继承QA0615的731项及原A/B输入。`preserve.py`是同轮私照全SHA、设置/11业务表/118运行文件核对，不是硬件验证。`finish_iteration.py`只作当前记录收尾，不在重放目录运行或改根README。

原53范围/26窗口与PNG/采样不变，因此沿用封存真实接缝A29.48298/B17.23071码，不重跑不变成片或称新全场景验收。当前两有限路径失败不证明所有背景路线不可能；[后续所需新证据与不同方法依据](EVIDENCE-NEEDED.md)已明确。
