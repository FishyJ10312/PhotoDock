# QA0624公开资源与范围

Spring dataset：Lukas Mehl、Jenny Schmalfuss、Azin Jahedi、Yaroslava Nalivayko、Andrés Bruhn，*Spring: A High-Resolution High-Detail Dataset and Benchmark for Scene Flow, Optical Flow and Stereo*，CVPR2023。[作者数据与许可](https://darus.uni-stuttgart.de/dataset.xhtml?persistentId=doi:10.18419/darus-3376)，[CC BY4.0](https://creativecommons.org/licenses/by/4.0/)，[论文](https://openaccess.thecvf.com/content/CVPR2023/html/Mehl_Spring_A_High-Resolution_High-Detail_Dataset_and_Benchmark_for_Scene_Flow_CVPR_2023_paper.html)。作者与许可来自保存的官方 `spring-owner-metadata.json`，不是从其他数据集推定。

本轮只取第一场景0001左目0001/0002及首个前向真值，共15,422,335网络字节；原PNG和flo5保持原字节、逐项CRC/SHA核验并设为只读。派生物是预测、真值误差图、固定裁切与风险标记；它们是几何控制，不是清除后的照片。原素材为渲染资产，不冒称用户相机实拍。

torchvision0.20.1 RAFT Large `C_T_V2`，按[官方版本源码](https://github.com/pytorch/vision/blob/v0.20.1/torchvision/models/optical_flow/raft.py)仅Chairs+Things训练文档选择，未使用含HD1K微调的DEFAULT/SKHT。官方checkpoint从 `download.pytorch.org` 获取，完整SHA及公开前缀在 `weight-download.json` 核对；本轮是预训练推理，未训练或微调。

代码许可见 [torchvision BSD3-Clause](notices/torchvision-LICENSE.txt)。框架许可不替代训练数据／权重的各自条款；研究checkpoint不自动纳入PhotoDock分发包。没有外部发布、账号、协议确认、付费、私人数据上传或产品依赖修改。

h5py3.12.1仅安装至本轮QA的 `decoder-libs/`，用于读取官方HDF5标签；未改变应用或SAM研究环境。精确环境、来源和可用性调查见 [PRIMARY-SOURCES.md](PRIMARY-SOURCES.md)。HD1K实拍下载、许可和不确定性编码未完整核实，未获取其媒体。Spring附加maps目录请求TLS超时，保留失败，未声称取得可见性或阴影标签。
