# QA0621 复核与复跑

工作根目录：`PROJECT_ROOT`。

证据为单次写入：所有推理／评分输出目录和 JSON 都要求不存在。**直接再跑会停止，不覆盖首次失败。** 复现实验应先复制此 QA 目录的代码／协议／公共输入到另一个明确命名的 QA 目录，保留各旧 QA 相对引用和公共输入 SHA；不要复制、解码或训练私人图库。原始结果可直接从 JSON 复核，无需下载或重复模型推理。

## 顺序与环境

1. `protocol-before-predictions.json` → `check_seed_contract.py` → `prepare_parts.py`。种子分体用应用研究 Python（`packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`）；SAM 推理用既有 `qa/sam2-runtime-v0448/.venv/bin/python`，该环境没有 cv2，必须先准备 PNG，运行 `run_part_memory.py`。
2. `candidate2-before-inference.json` 记载未执行的 crop 分支被替换。`run_native_temporal.py stroller provenance` 和 `bike-packing provenance` 用原生 Python 执行最终来源区分版本；`scooter-black provenance` 仅已知保护回归；流水执行 `run_known_water.py`。早期版本 helper 与 driver 按 `method-identity-audit.json` 成对使用，不能拿最新 helper 重放旧名。
3. 所有预测冻结后才跑 `evaluate_parts.py native-temporal-provenance development` / `protection`、`evaluate_known_water.py`、`audit_no_total_trade.py`。保留总量、每帧、每实例及几何薄边／底部诊断。不要只读 aggregate component_gate。
4. CDNet 与 SOBA 下载／转换清单已存在，不应再次取完整归档。`prepare_soba.py` 只写每帧 Object 输入和独立 Shadow 评分；`prepare_shadow_training.py` 只从 source11 写训练标签。各标签不是产品算法自身预测。
5. 阴影一次固定训练使用独立 `.venv-shadow`，其实际版本见 `shadow-isolated-runtime-actual.json`，精确依赖见 `shadow-runtime-requirements.txt`。执行顺序 `fit_shadow_rtrees_ml4.py` → `infer_shadow_fixed.py` → `evaluate_shadow_fixed.py`。训练 source11；来源30影子真值在训练／推理禁止打开。模型／特征 SHA 验证失败应停止。原 `.py` 与初次报错保留。
6. 已知负例 `shadow-protection-before-inference.json` 先冻结源图、选区与框，然后 `infer_shadow_protection.py` 全部预测封存，再 `evaluate_shadow_protection.py`。框只评分，不能限制分类器以伪造保护通过。
7. `test_native_temporal_contract.py` 为 12 个不同生成反例；`quality_gate.py` 本轮应退出 **2**，因为画质仍失败。`make_comparison_board.py` 只绘制固定原生裁切，不清除 RGB。

所有命令加 `PYTHONDONTWRITEBYTECODE=1`，不修改共享依赖或旧 QA。新隔离环境不是产品依赖；本轮权重和公共帧不随安装包分发。OpenCV 分类树投票契约参见 [官方 RTrees getVotes 文档](https://docs.opencv.org/4.12.0/d0/d65/classcv_1_1ml_1_1RTrees.html)；实际预测额外检查类别行、64 票总数与 SHA，没有把 .95 当已校准概率。

## 直接证据复核

- `method-identity-audit.json`：所有原生版本当时的源码 SHA 与每张预测。
- `holdout-consumption.json`：训练冻结 → 全部预测冻结 → 首次评分顺序，以及来源30已消耗状态。
- `previous-evidence-integrity.json`：旧 595 项、资格 66 项和根文档历史后缀。
- `preservation-before.json` / `preservation-after.json` / `original-availability.json`：43 可读原片、114 离线、38 历史失联；设置、星级、草稿、业务表与运行源码。
- `frozen-files.json`：本轮代码、清单、源 RGB、权重、首次失败、图及结果；隔离虚拟环境与缓存不纳入不可变结果，以固定依赖和实际环境清单记录。

源码、测试、阴影条件成绩、生成控制、选区图和完整清除成片是不同证据。本轮最后一项仍未通过，不连接硬件，不更新服务。
