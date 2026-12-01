# 复跑与正确判读

使用项目已有运行时，无需安装依赖；只操作公开QA资料和新的QA输出目录，不写原片、正式库或现有草稿。原资料需仍在原QA位置。所有驱动拒绝覆盖既有输出，首次失败目录不删。

```sh
PD_ROOT='PROJECT_ROOT'
PD_PYTHON="$PD_ROOT/packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3"
PD_QA_DIR="$PD_ROOT/qa/v0614-stable-geometry"
cd "$PD_QA_DIR"
PYTHONDONTWRITEBYTECODE=1 "$PD_PYTHON" -m unittest test_geometry_selection test_stable_support test_sampling_transport test_verified_inputs test_completion_contract
PYTHONDONTWRITEBYTECODE=1 "$PD_PYTHON" run_selection.py --scene b --output "$PD_QA_DIR/replays/b-new-002" --require-whole-correspondence
```

测试目前22项通过；完整对应仍不足，最后命令**退出码2**，不是任务已成功或程序崩溃。实际已有`replays/verified-b-001`和逐字节一致性记录，不要重复用同名输出。

真实原生RGB/选区运输与全范围颜色/接缝复跑：

```sh
PYTHONDONTWRITEBYTECODE=1 "$PD_PYTHON" native_replay.py --scene b --output "$PD_QA_DIR/replays/native-b-new-002"
PYTHONDONTWRITEBYTECODE=1 "$PD_PYTHON" evaluate_actual_sampling.py --transport "$PD_QA_DIR/replays/native-b-new-002" --output "$PD_QA_DIR/replays/sampling-b-new-002"
```

运输成功是退出0；目前完整颜色/接缝仍退出2并保留原结果。生成单来源诊断（如`--scene a --source 23`）不能作为完整场景运输；评估器明确拒绝该完成记录，不因目录碰巧留有数组而绕过哈希。

`exact-selection`和`selection-frozen.json`固定本轮的精确支持/完整点集，原/新分支不改变潜在范围。改代码或输入后应建立新的版本与封存，不更新旧清单冒充同一首轮。

`independent_images.py`已经运行并封存614901/614902首次结果；它故意拒绝覆盖，不能再跑成新的盲测。`audit_independent_groups.py`只复核已知首次字段、不重拟合。想追加新独立素材，应先固定新协议和新目录。

`reproduce_regression.py`保留旧QA0613选择反例，按预期退出1；它不是当前算法仍失败的断言。当前修复见`test_geometry_selection`和真实A23重放。`reproduce_spatial_ties.py`不带`--fixed`演示旧查询失败；当前精确支持回归在`test_stable_support`。`completion-kind-red/green.log`记录实际错误完成类型前后，旧失败不清除。
