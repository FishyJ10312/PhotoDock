# QA0621：公开资料、项目拆分与实际训练范围

2026-11-17。本文件是调查后续事实的补充，不覆盖 `qualification/` 内首次调查与失败。

## CDNet 资格失败保持

预登记顺序 cubicle → streetLight；各取整个 temporalROI 均匀分布的 12 张原生 GT。两组都没有灰度 50 硬影正例，因此没有取它们的 RGB 作硬影成绩，没有把 0/0 当通过，也没有改帧或添加第三个 CDNet 随机序列。调色板解码的首次错误与修正同样保留；归档成员 Range、CRC、SHA 与离线 24 张核验见 [原资格报告](qualification/QUALIFICATION.md)、[首次选择结果](qualification/SELECTION.json)。原 66 个冻结文件保持。

## SOBA-VID：有阴影正例，覆盖仍有限

使用作者的 [公开仓库](https://github.com/HarryHsing/Video-Instance-Shadow-Detection)、[固定提交 README](https://github.com/HarryHsing/Video-Instance-Shadow-Detection/blob/def0c22e25a1c380c3ec00bc0fbbab1bf3bb0afc/README.md)、[论文的数据集说明](https://arxiv.org/html/2211.12827v3#S4.SS1)和官方独立发布的 [annotations.zip](https://github.com/HarryHsing/Video-Instance-Shadow-Detection/releases/download/dataset/annotations.zip)、[frames.zip](https://github.com/HarryHsing/Video-Instance-Shadow-Detection/releases/download/dataset/frames.zip)。仅按成员 Range 获取两个注册序列，没有下载完整帧包或远程模型。

首次 README 调查时未找到数据许可。随后读取作者 COCO 标注元数据，`licenses` 确有 `Attribution-NonCommercial-ShareAlike License` / [BY-NC-SA 2.0](https://creativecommons.org/licenses/by-nc-sa/2.0/) 条目；每幅图没有明确链接至该条目的 license 字段，混合原始来源权属亦未逐项厘清。本文只记录实际作者发布和元数据，不将论文许可替代图片许可，不把本机研究权重视为可随商业产品分发。Pexels 原资产当前未成功核查，不写成源页已验证或商业权利已清除。

| 项目角色 | 作者视频 ID / 序列 | 发布帧 | 本轮用途 |
|---|---|---:|---|
| 开发 | 11 / `video_instance_shadow_20000` | 全部 22 帧 | 一次固定传统 RTrees 监督训练 |
| 来源留出 | 30 / `video_instance_shadow_pexels-mikhail-nilov-7722331_segm1` | 全部 21 帧 | 固定模型首次外部阴影评分 |

两者都来自作者已标注的 test 发布包。本项目重新指定开发／留出角色，**不是官方 test 成绩**。两组 JPEG 完整 SHA 无相同文件；这不能证明所有捕获会话无重合，更不能证明任何预训练模型从未见过它们。留出在本轮评分后已经消耗，后续用于改算法时只能叫已知回归。

来源 30 的 21/21 张都有官方 Shadow 标注，共 693,411 像素；其与 Object 标注无重合。只在预测外的转换阶段用官方 COCO RLE 逐项核验面积、包围框和编码往返，生成对象输入和独立阴影评分标签；推理进程拒绝打开后者。RLE 适配保留 [COCO BSD 许可](COCO-LICENSE.txt)。

RGB 源图资格只看预指定的 0/10/20，确认龟体投影含清晰硬边，也有树叶静态阴影；**不是人物、骑行者或婴儿车专项**。类别 Shadow 没有逐像素硬软分类，不能把全部 693,411 像素等同 CDNet 50 硬影。发布 JPEG 实测 1280×720，归档路径含 resized，不是原相机 RAW 连拍。相机与背景明显移动，不能按同坐标合成，亦无无影背景 RGB / 准确物理表面对齐真值。[独立源图检查](qualification/SOBA-SOURCE-QUALIFICATION.md)。

## 实际训练与防泄漏

本轮确实进行了**一次传统监督模型训练**：64 棵 OpenCV RTrees，深度 12、最小样本 16、固定种子 62101；开发 22 帧每帧 1,500 阴影／3,000 非阴影样本，共 99,000。特征与 0.95 投票阈值、关联距离及最小组件面积均在留出评分前固定；没有阈值网格或见结果后重新拟合。训练脚本拒绝来源 30、其阴影标签与网络；推理只读 RGB 和每帧正确 Object，拒绝阴影真值。原 SAM2 权重完整 SHA 保持，没有神经网络训练，没有私人 RGB 输入或外发。

主体每帧官方选区是隔离阴影子问题的有意条件，不能据此声称单次画笔追踪或完整产品流程通过。高斯／方差滤波只用于分类特征，未模糊输出 RGB、扩张输出选区或生成背景。

既有应用 OpenCV 缺少 ml 组件，首次拟合报错保留；改在独立 QA 环境用固定 OpenCV 4.12.0.88 / NumPy 2.0.2 / Pillow 11.3.0，未改应用与 SAM 环境。首次不支持的 NumPy / pip 参数错误也保留；训练参数没有因此变化。

## 未运行的结构留出

最初登记的 DAVIS motorbike 没有取 RGB、推理或评分：两个结构开发候选均未过关，不消耗该留出再挑结果。stroller / bike-packing 是已知开发，scooter-black 是上一轮已评分来源、现在只作已知停车回归；blackswan 同样是已知流水回归。几何细边、底部 35% 和稀疏人工窗口都不冒称逐像素腿脚、辐条或硬影真值。
