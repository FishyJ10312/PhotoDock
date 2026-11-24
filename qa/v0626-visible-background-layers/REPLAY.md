# QA0626复查入口

本轮保留全部开发中间结果和首失败，不能混用为最终结论。

## 最终有效路径

1. 方法：`background_layers.py`（v6），`compiled_background_map.py`，`mesh_cache.py`。
2. 原生观察：`real-observations/frozen-background-observations-before-fit.json`。A使用 `balanced-background/frozen-before-final-fit.json` 中局部优先观察，B复用已有局部＋全图观察。
3. 实际拟合：`layers-exclusive/all-models-frozen-before-evaluation.json`。47组、每组独立前反方向、唯一锚点归属。`layers-final` 保存相同原生观察和保留索引，是上一版模型，不是最终效果。
4. 全部旧查询：`geometry-exclusive/result.json`；46,512条观测、15,770旧留出、0精确训练坐标重合。未知不打零，物理真值声明为false。
5. 完整RGB：`real-rgb-trial/result.json`，全部24帧、53原目标。`fair-whole-join-comparison.json` 精确重现前图后测完整接缝。`candidate-pixels.npy` 是可复查的实际取样栈，来源掩膜另存。
6. 全部26窗：`comparisons/all26-fixed-window-records.json`，均100%原生网格。`comparisons/stencil-before-after-audit.json` 保留完整50,700像素和未知区；原实际整窗命令仍失败，不能把20,713像素支持当全窗通过。

## 只在有新改动或实际问题时复跑

使用现有 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`；所有调用设置 `PYTHONDONTWRITEBYTECODE=1`。没有新依赖、模型训练或私照解码。另建同级QA输出目录，原首次结果不得覆盖。

准备观察、原生匹配、空间留出、模型冻结、旧查询评分、RGB、整边界测量是顺序依赖，不能边拟合边读待评分结果。数值网格重载不重拟合，并在每对原生全部观察上检查逐位一致。

已通过且具有实际红绿记录的控制：不可观测大群不遮蔽可见小平面、窄带内部插值／带外拒绝、同一锚点唯一归属。最终方法在相同固定生成输入上再检查31500像素和真实来源RGB，仍0码；这不是新盲测。不要重复跑绿色控制累计数量。

`layers-first`、`layers-reserved`、`layers-reserved-v3`、`layers-final` 以及 `geometry-evaluation`、`geometry-final` 均为保留的开发阶段。`failed-first/` 保存对应源码；初期观察既可能有重复坐标，也可能重复了同一背景锚点的层归属，不能作为独立有效通过证据。初次绘图缺模块路径的错误日志也保留，未影响算法预测或原图。

## 仍失败的门

实拍完整几何、三真实无影来源、所有腿脚轮架和整影、全域内外接缝≤2码尚未通过。原研究最终图保持原像素，运行B7没更新；查看候选PNG不是成功或部署证据。

`preserve.py before/after`只读核对完整原片SHA／路径／大小、全部设置／11表／118运行文件，不能代替硬件测试；已有记录拒绝覆盖。
