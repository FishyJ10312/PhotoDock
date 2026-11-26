# 素材与模型范围

本轮没有下载新媒体、加载神经网络权重、训练，也没有解码私人照片作算法输入。只复用QA0626／QA0627已冻结的输入与结果：

- [Ivan Chumak，Pexels40063153](https://www.pexels.com/video/urban-autumn-street-with-cyclist-passing-cars-40063153/)，骑行者经过停放车辆，3840×2160，24帧。
- [George Morina，Pexels5962878](https://www.pexels.com/video/people-walking-in-the-park-5962878/)，行人、婴儿车与喷泉，1920×1080，24帧。

均为既有压缩视频抽帧，不是RAW连拍、空场真值或新盲测；许可为Pexels License，不是CC0，作者与逐帧SHA见 `qa/public-v0471/source-freeze.json`。

被审计的掩膜（只读）：QA0611 `completed-background-visible`、QA0610 `whole-instance-candidate/eligible`、QA0613 `unknown-shadow-proposals`、QA0626各帧 `*-native-exclusions.npz` 前景足迹；RGB来自QA0607原相机观察缓存。路径与SHA256逐项记录在 `exclusion-audit.json`。

这些掩膜本身是原冻结算法／人工控制的候选，不是标注真值。“RGB证据”只说明被排除帧的颜色与其他帧一致，静止遮挡物同样会一致；“几何证据”依赖QA0626网格条件门，该门总体合格层为0，覆盖极少。两者均只计数，未用于改变任何资格。

`preserve.py` 只读运行实例状态接口、数据库和原片文件SHA（不解码图像内容）。
