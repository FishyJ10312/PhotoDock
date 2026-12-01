# QA0625素材、模型和标注边界

本轮复用已保存并冻结的公开实拍，无新外部下载或私人照片算法输入：

- A：[Ivan Chumak，Cyclist passing cars，Pexels40063153](https://www.pexels.com/video/urban-autumn-street-with-cyclist-passing-cars-40063153/)，原生3840×2160。
- B：[George Morina，People walking in the park，Pexels5962878](https://www.pexels.com/video/people-walking-in-the-park-5962878/)，原生1920×1080。

均为压缩实拍视频抽帧，原固定24帧跨度约3.84秒、输出主图0。原授权／作者／选样／SHA保存在 `qa/public-v0471/source-freeze.json` 和各 `source-plan.json`，许可是 [Pexels License](https://www.pexels.com/license/)，不是CC0。此次仅本地派生研究，不发布原库存素材或声称作者背书。现已多轮参与开发，不能再称独立留出或新盲测；A有人车但无流水，B有人流／婴儿车／流水，不宣称三者都在同一场景。

固定计划完整绑定原帧、相机矩阵、请求、原生遮罩、保留区与独立传统观测SHA。传统观测和手工内容角色并非标定几何、完整主体、硬阴影或真实无影背景标签。来源遮罩不命中／阴影建议为假都不能当真实背景证书。B23→12的共同锚点连接额外引入链式测量误差，未共享锚点ID保留未知。

同QA0624的官方预训练torchvision0.20.1 RAFT Large `C_T_V2`，完整SHA `1bb1363a43b40f8dea96c530217a7e8b1804ffc77506058db2ec0afa428ad4f6`，已保存的官方权重研究引用；使用Chairs+Things训练来源说明，未用含HD1K的DEFAULT。**本轮无训练、微调、checkpoint选择或重新下载**。框架许可和权重分发资格沿用 `qa/v0624-independent-correspondence/DATA-ATTRIBUTION.md`，不把研究使用自动等同于公开打包许可。

Spring渲染成绩没有混入本轮实拍分数。六对是固定已知回归，不是官方数据集排名、RAW长曝光真值或全部相机质量评测。
