# 实际发行物的依赖与权重核查

2026-11-02，目标0.4.61 build467、no-FFmpeg基础候选。这里区分“文本和来源已绑定”与“已具备公开发行条件”，不把许可证文件数量当成许可结论。

## 已落实的材料

| 实际组件 | 依据及随包材料 | 本轮结果 |
|---|---|---|
| CPython 3.12.14 / python-build-standalone 20260901 | 固定install-only-stripped归档SHA与同版本arm64 pgo+lto full归档SHA；CPython原始LICENSE及官方PYTHON.json扩展许可索引 | 补回14份Python/附属库原文，并单独补回Itcl 4.3.8及Thread 3.0.6原文，覆盖bzip2、libffi、liblzma、libuuid、mpdecimal、OpenSSL、SQLite、Tcl/Tk及系统库相关通知。保留上游列出的OpenSSL两份文本；实际版本为3.5.8。没有误把缺失的zlib-ng替代文本当作已包含的库 |
| NumPy 2.2.6 | 原轮子许可证与第三方声明，绑定实际文件 | 保留原文；实际原生组件逐一映射到通知路径，不凭主包名推断所有内嵌代码同一许可 |
| Pillow 11.3.0 | 原轮子综合LICENSE包含图像/字体/压缩相关组件；实际.dylibs列入检查 | 保留原文，单独列出实际动态库：JPEG、PNG、TIFF、WebP、AVIF、OpenJPEG、FreeType、HarfBuzz、Brotli、zlib-ng、XZ、XCB、Xau、LittleCMS等；不拿LibRaw的JPEG/LCMS版本套用到Pillow |
| OpenCV 5.0.0.93+photodock3 | 原Apache-2.0与LICENSE-3RD-PARTY、固定官方源码、两处本地改动、构建配方 | 原材料保持；实际载荷无FFmpeg/x264/x265，不能把此结果套给旧私有包 |
| rawpy 0.25.1 / LibRaw 0.21.4 | rawpy MIT、LibRaw COPYRIGHT、LGPL2.1与CDDL原文、固定完整LibRaw源码及构建依赖 | 补X3F、DCB/FBDD内嵌代码的完整BSD类许可注释；原JPEG/JasPer/LCMS声明保留。实际flags中GPL2/GPL3 demosaic扩展均未启用 |
| FTP、异步组件与随解释器附带的pip组件 | 各dist-info与pip/_vendor原始声明 | 保留并列入实际文件清单，包括未直接调用但仍随包携带的组件 |
| YOLOX-S权重 | 固定OpenCV Zoo目录README明确该目录所有文件适用Apache-2.0；官方Git LFS SHA/size与本机ONNX一致 | 已找到覆盖模型文件的明确上游依据，保留Apache原文、来源、重命名但未改字节的说明；不分发COCO数据或上游示例照片 |
| DeepLabV3 MobileNetV3 Large权重 | 官方下载源/源SHA、转换后ONNX SHA、TorchVision模型定义、转换记录 | **仍有明确阻塞**：代码BSD文本不能直接当作独立权重再分发许可；官网要求使用者单独判断相关模型/数据条件。没有将转换或推理测试当成授权 |

Python完整归档是来源核验缓存，不直接塞入应用或给用户分发其中测试材料。通知提取只读官方归档，不执行其中程序。两份Python归档来自相同版本/构建/架构，三个纯Python/许可证文件与实际安装内容逐字节一致；本轮没有声称stripped和full原生文件逐字节一致。打包校验另外绑定11个实际解释器/原生输入、6个模型与元数据输入，任何变化都必须更新审查。

LibRaw由上游提供LGPL2.1或CDDL双许可选择；随包保留两份原文，不强制整个PhotoDock采用其中一种。当前按已有rawpy包的LGPL2.1路径准备对应源码与可替换动态库资料。发行时必须让收件人同时获得准确对应的源代码和许可，不得在PhotoDock条款里禁止适用许可证允许的修改/调试。签名后应在新副本验证库替换/重签流程，不要求关闭系统安全机制。预编译rawpy轮子未在本轮重新编译，不能声称已证明逐字节可重建。

## 模型依据

- [YOLOX固定目录明确许可](https://github.com/opencv/opencv_zoo/blob/47534e27c9851bb1128ccc0102f1145e27f23f98/models/object_detection_yolox/README.md#license)：覆盖该目录所有文件。模型原始字节对应同目录的 `object_detection_yolox_2022nov.onnx` LFS指针。
- [TorchVision官方权重条款提示](https://docs.pytorch.org/vision/stable/models.html#general-information-on-pre-trained-weights)：预训练权重可能有单独条款，需判断具体用途。
- [本次转换所依据的TorchVision v0.23.0模型定义](https://github.com/pytorch/vision/blob/v0.23.0/torchvision/models/segmentation/deeplabv3.py)：确认使用的权重下载源及COCO/VOC类别；这只证明来源，不额外授予许可。

当前完整功能候选仍含DeepLab，**不得公开发布**。可以继续本机测试、向权利方确认许可，或另外准备不捆绑该实验权重的公开基础版；不会暗中移除现有功能或替换未核实的新模型。

## 发行包中的可检查清单

`Notices/distribution/manifest.json`绑定附加通知及确切输入；`BUILD-LICENSE-INDEX.json`保留精简的上游许可/模块索引。配套材料继续绑定实际app文件SHA，收录全部原通知、LibRaw/OpenCV对应源码、重建说明、模型审查、签名准备和版本说明。材料不含用户照片、设置、密码、私钥、内部QA或Sony SDK。

尚需落实的最终条件：DeepLab权重处理、PhotoDock自有代码许可/署名、Developer ID与公证、硬件验收。收集第三方材料不会代替这些条件，也不代表Apple会直接接受当前临时签名包。
