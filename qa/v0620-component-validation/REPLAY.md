# QA0620 可复核材料

本轮未改运行版。旧A/B不重放；所有新预测只使用公开DAVIS／CDNet资料，预测目录首次结果拒绝覆盖。

## 不重新推理即可核查

1. 对 `holdout-evaluation-lock.json` 中各方法及预测清单复算SHA；评分后这些算法文件没有改变。
2. `predictions/{native,crop-memory}/{stroller,bike-packing,scooter-black}/frozen-predictions.json` 各有24份预测SHA。对照官方后续实例标签可重算全像素FN/FP、每实例覆盖和2px边界召回，不是官方DAVIS480p比赛成绩。
3. `shadow-predictions/` 的预测已在硬影评分前封存；分类器输入只有RGB及单独的运动／未知布尔遮罩。完整GT仅在评价器中用于硬影50与静态0计数。零正例不算通过。
4. 原始下载成员的CRC由ZIP读取核验，SHA保存在每份 `holdout-sources/*/download-manifest.json`；只作本机研究，没有全库／权重下载或商业素材分发声明。

## 复跑使用新目录

保留现有首轮输出。另建目录复制协议、源代码、当前小样及预测清单后重算指标；已有源图和既有模型不需再次下载。推理脚本拒绝网络与后续评价标签访问，固定源SHA、首帧、帧序、阈值和裁切规则。

当前已存在的Python环境：普通NumPy/OpenCV评测用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`；SAM2推理用 `qa/sam2-runtime-v0448/.venv/bin/python`，设 `PYTHONDONTWRITEBYTECODE=1`、`HF_HUB_OFFLINE=1`。只有需要验证新实现时才重跑，不为重复次数或测试数量反复调用模型。

## 首次失败与适配错误

- `baseline-harness-error.log` 和 `baseline_components_harness_v0.py` 保存了第一版适配脚本误解 `choose_tiles` 返回值的错误；没有算法输出可用。适配器按真实接口修复后得到 `baseline-first-valid.log`、`baseline/first-result.json`。二者不混作画质失败或成功。
- 原生外观、主体尺度时序、曝光消除等候选的首次预测与失败评分不覆盖。原`baseline_components.py`最终退出码由实际FN/FP决定，不靠常量制造红灯。
- backdoor首轮零硬影正例、copyMachine补充仍零正例，分别保留，不能用覆盖失败解释成阴影算法通过。
- 生成亮斑反例和20项相关回归是代码修复验证，独立于公开实拍指标。

**本轮完整任务目标未达成**：所有分割候选未通过，独立硬影正例覆盖未完成，未得到新清除成片、背景接缝、停车或流水的联合通过结论。
