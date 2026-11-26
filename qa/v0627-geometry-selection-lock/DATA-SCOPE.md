# 素材与模型范围

本轮没有下载新媒体、加载神经网络权重、训练，也没有解码私人照片作算法输入。只复用QA0626已冻结的输入与结果：

- [Ivan Chumak，Pexels40063153](https://www.pexels.com/video/urban-autumn-street-with-cyclist-passing-cars-40063153/)，骑行者经过停放车辆，3840×2160，24帧。
- [George Morina，Pexels5962878](https://www.pexels.com/video/people-walking-in-the-park-5962878/)，行人、婴儿车与喷泉，1920×1080，24帧。

均为既有压缩视频抽帧（`qa/public-v0471/source-a|b/frames`），约3.84秒；不是RAW连拍、空场真值或新盲测。许可为Pexels License，不是CC0；作者、许可和逐帧SHA见 `qa/public-v0471/source-freeze.json`。仅本地派生测试，不分发原素材。

QA0626的47组背景网格、几何评分、候选RGB栈、资格掩膜和53目标定义全部只读，逐帧逐值复现后才使用；主图0、帧序、笔画、矩阵、保留区、流水策略不变。

主体、阴影和可见性建议来自原冻结算法／人工控制；资格掩膜命中不等于真实无人物无影来源。本轮的核心发现正依赖这些资格掩膜：缺口处只有1～2个合格来源。这说明资格是瓶颈，但不证明这些掩膜本身正确。

`preserve.py` 只读运行实例状态接口、数据库和原片文件的SHA（不解码图像内容）。用户原片、归档、设置、草稿与运行版未改动。
