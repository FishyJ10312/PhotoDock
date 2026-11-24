# 基础 Beta 的第三方分发收尾

2026-11-02，目标0.4.61 build467，依赖配置no-FFmpeg。实际来源与条款见 [分发核查](DISTRIBUTION_REVIEW.md)，签名准备见 [用户清单](USER_SIGNING_SETUP.md)。这是本机候选，尚未公开发布。

| 组件 | 已完成 | 余下边界 |
|---|---|---|
| CPython及附属库 | 官方同版完整归档的14份许可原文、扩展许可索引，另补实际携带的Itcl 4.3.8和Thread 3.0.6原文；绑定11个实际原生输入 | 完整与stripped原生文件不声称字节相同；实际运行时另作SHA绑定 |
| NumPy / Pillow / pip / FTP组件 | 保留原轮子的原始通知；清单列出实际包名、版本和许可路径；逐个映射实际63个原生组件 | 主包许可不能替代内嵌库许可；未来依赖更新必须重新核对 |
| OpenCV | 固定官方源码、两处本地修改、构建配方和对应源码；实际载荷无FFmpeg/x264/x265 | 最终签名后重新核对包；旧私有候选不适用此结果 |
| rawpy / LibRaw | 固定源码、LGPL2.1/CDDL与X3F、DCB/FBDD通知；原JPEG、JasPer、LCMS原文和源码保留 | 未声称原预编译轮子可逐字节重建；签名后验证库替换/重签，不在应用条款中限制相应许可权利 |
| YOLOX-S权重 | 固定上游README明确该目录全部文件适用Apache-2.0；LFS哈希/大小与实际模型一致，许可和来源随包 | 不包含或授予COCO训练照片的再分发权利 |
| DeepLab转换权重 | 来源、原始与转换SHA、转换参数、代码许可及官方权重条款提示已记录 | **权重独立再分发许可尚未确认，仍阻塞完整功能包公开分发**；建议先做不捆绑该实验权重的公开基础包 |
| Sony SDK | 基础候选未含厂家运行库及helper | 原私有SDK包保留，仅供既定验证 |
| PhotoDock自有代码 | 发布范围与说明整理完成 | 开源许可证及署名仍需用户决定，未替整个混合包授予MIT/Apache许可 |

材料包包含87份通知/来源文件（包括索引和manifest，不是87个独立许可证）、6份固定源码归档、组件清单、SHA及重建说明；不含用户照片、凭据、Sony SDK或模型权重。伴随应用仍含实验模型，因此材料完整不等于公开发行获准。

[YOLOX明确目录许可](https://github.com/opencv/opencv_zoo/blob/47534e27c9851bb1128ccc0102f1145e27f23f98/models/object_detection_yolox/README.md#license) · [TorchVision官方权重条款提示](https://docs.pytorch.org/vision/stable/models.html#general-information-on-pre-trained-weights)。没有训练、更换权重或将推理通过当作授权。

build466是同轮审查中间件，发现缺Itcl/Thread声明后保留供追溯，不作为最终交付；最终候选使用新构建号467。旧包与旧QA不覆盖。
