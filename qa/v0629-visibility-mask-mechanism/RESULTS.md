# QA0629：可见性掩膜的过度排除机制已查明；独立依据不可区分，按停止规则未进入预登记实验

2026-11-27。计划四步：查机制 → 预登记 → 训练半准入、留出半评估 → 完整测量。**第1步的结果使后续实验失去意义，本轮在第1步后停止**：没有改变任何资格，没有新成片，53目标完整清除仍为0。

## 1. QA0611掩膜如何生成

[mechanism.py](mechanism.py) 按 `qa/v0611-evidence-contract/run_visibility_plan.py` 与 `background_visibility_completion.complete()` 重算，两组与冻结 `completed-background-visible.npy` **逐值相同**。

`完成可见[i] = 原清空[i] ∪ 新增[i]`

- `原清空[i] = 见证(QA0609 novelty) ∧ ¬语义[i]`
- `语义[i] = QA0609 semantic-motion[i] ∪ 重观察掩膜[i] ∪ 上下文掩膜[i]`（后两者含笔画，经同一矩阵投影）
- `新增[i] = ¬原清空 ∧ ¬占用 ∧ 有纹理 ∧ 票数≥3`；`占用 = 语义 ∪ ¬初始覆盖(QA0608)`；纹理为5×5结构张量最小特征值≥1.0（Sobel 3×3、比例1/8）；票数为其他帧中“3×3腐蚀后的原清空”且3×3补丁逐通道差≤3码的帧数。

对QA0628中A的10,005个“仅可见性排除且RGB一致”帧对（4,503像素）：

| 阻断项 | 帧对 |
|---|---:|
| 原路径：语义（QA0609 semantic-motion） | 9,942 |
| 原路径：缺见证 | 310 |
| 原路径：重观察／上下文掩膜 | 0／0 |
| 新增路径：票数<3 | **10,005（全部）** |
| 新增路径：语义占用 | 9,942 |
| 新增路径：纹理不足 | 8,154 |
| 新增路径：初始覆盖缺失 | 0 |

B的13帧对：语义13、票数<3 13、纹理不足3。[全部数值](mechanism.json)。

### QA0609 semantic-motion 的来源

`prepare_semantic_motion.py` 中 `semantic.npy` 直接取自 `qa/v0603-perspective-removal/renders/<场景>/people-audited-final/sampling-audit/NN-excluded.png`，即QA0603实际合成器在人物模式（remove_people、small_people、shadow_cleanup、preserve_motion）中传给 `PersonExcludedMean.add` 的排除掩膜。生成方式（`qa/v0603-perspective-removal/candidate/people_mask.py`）：

- DeepLab人物概率>0.2；
- **方形膨胀半径 round(0.008×长边)**：A（3840）为31px（63×63核），B（1920）为15px；
- 小人物细化：确认骑行者的车辆掩膜，以及局部2～12px膨胀；
- 再经 `warp_exclusion_mask` 投影，任何非零插值贡献都排除。

[mechanism_distance.py](mechanism_distance.py)：A中9,942个被语义阻断的帧对，**8,543（86%）位于语义掩膜边缘31px（+1）以内**，即可由膨胀环单独解释；1,399个在更内部（模型核心或车辆掩膜）。它们到QA0626原生人物足迹的中位距离22px，7,109个在31px内。这些帧集中在1～5与19～23，即骑行者进入和离开画面时。B：13个中7个在15px环内。

**机制结论：A的过度排除主要来自QA0603人物掩膜的31px固定膨胀环，加上新增路径的“三票”要求在骑行者附近得不到足够的已清空参考帧。**

## 2. 为什么停止

预定的独立依据有两项，按第1步结果都不能区分误报与真遮挡：

1. **原生人物足迹为空**：QA0628“仅可见性排除”的定义就已要求该帧原生足迹清空，所以全部帧对都满足，没有信息量。
2. **时间上位于遮挡物经过之前／之后**：[temporal_basis_availability.py](temporal_basis_availability.py) 只用掩膜（不看RGB、接缝）统计：A仅可见性帧对39,829中39,337（98.8%）满足；B 1,036中1,034。RGB与合格帧矛盾的27,465对也几乎都满足。

因此“RGB一致 ∧ 独立依据”实际退化为只凭RGB一致准入。按QA0628已写明的原则，RGB一致不足以证明无人物无影（静止遮挡、附着阴影也会一致），这样的实验结果不能用于采用。继续执行第2～4步只会产生一个预先已知不可采用的数字，所以**没有写预登记、没有运行训练／留出实验、没有渲染新的26窗**。

另一个提示：RGB矛盾的帧对同样位于遮挡经过之外、原生足迹为空，更可能是未标注的阴影或运动模糊，而不是人物本身；这正是膨胀环原本在保护的东西。

## 3. 资源与状态

机制重算15.9s、峰值RSS 751MB；距离分析与时间依据统计各约1～2s。使用 `runtime-no-ffmpeg-final-v0563` 自带Python；无训练、下载、新依赖、模型推理或私照解码。

[原片保护核验](preservation-after.json) 与本轮 [before](preservation-before.json) 一致（基线同QA0627／0628：外接盘“T7 Shield蓝”未挂载、运行源文件与B7清单不符，非本轮造成）。全部首次运行日志保留。

见 [NEXT-STAGE.md](NEXT-STAGE.md)。
