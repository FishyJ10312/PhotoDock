# QA0615复核与重放

现有研究目录保留首轮结果，不在原目录重跑生成文件或覆盖失败。生产服务、用户库和私照只读校验，算法仅访问已冻结的公开帧。

## 不写文件的控制复核

在本目录运行，使用现有固定运行环境：

```sh
P='PROJECT_ROOT/packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3'
PYTHONDONTWRITEBYTECODE=1 "$P" -m unittest -v test_native_context test_balanced_features test_context_diagnostics test_retained_guards test_pose_observations test_background_graph
```

期望17个不同控制通过。`actual-native-alias-red.log` 是旧方法真实72px误对应的失败，`actual-native-alias-green.log` 是同查询的新0.193px观测。它们不是完整清除通过。

## 完整重放到全新目录

新目录必须直接位于现有 `qa/` 下，保持兄弟QA身份，不编辑旧QA或`source*`。将本目录所有顶层 `.py` 和 `diagnostic-protocol-before-probe.json` 复制进去；不复制旧结果。脚本仍校验QA0613/0614与原公开输入身份。依次执行：

1. `initial_context_audit.py --require-complete`：**预期退出1**，复现B23原保留区缺口。
2. `build_native_observations.py`：原生全图与ROI RGB逐位核对。
3. `build_balanced_observations.py`：所有裁切特征保留后增加区外特征。
4. `probe_context_pairs.py`：首版全局互选检查，初版所有原始点强约束仍记录。
5. `recheck_retained_guards.py`：同测量/同模型，仅恢复原发现/留出角色；没有重拟合。
6. `probe_pose_pairs.py`：独立冻结相机位置的局部原生观测；两固定参考、原所有帧、全留出。
7. `reproduce_native_alias.py --mode legacy`：**预期退出1**，不得删固定查询1278。
8. `reproduce_native_alias.py --mode candidate`：预期通过；原1px真实运动软件控制仍须失败0.5px资格。
9. `audit_complete_scene.py`：全部53原范围、26固定窗口和真实float取样；脚本完成并不表示清除通过，结果中完整质量仍false。
10. `render_comparisons.py`：固定同位置100%图，最终前后相同且明确标注。

每次调用前设置 `PYTHONDONTWRITEBYTECODE=1`；不修改兄弟QA的缓存/文件。`preserve.py`只用于同一轮前后原片SHA/设置/11业务表/118运行文件核对，不能替代算法输入验证或硬件实测。`finish_iteration.py`属于当前记录收尾，不在重放目录直接执行或修改根README。

## 明确失败门

原RGB保持不代表清人成功。仍必须满足完整几何/三共同来源/无人物无影/所有实际内外接缝≤2码。QA0615新增连接为0，所有原53范围均无新增完整通过，原完整接缝A29.483/B17.231码仍失败；不得将脚本退出0、某些表面或17软件控制称作上线通过。
