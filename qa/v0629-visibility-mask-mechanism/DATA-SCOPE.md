# 素材与模型范围

没有下载新媒体、加载或运行神经网络、训练，也没有解码私人照片作算法输入。只读复用：

- 公开Pexels A（Ivan Chumak，40063153，3840×2160）与B（George Morina，5962878，1920×1080）各24帧压缩视频抽帧；许可Pexels License，非CC0；见 `qa/public-v0471/source-freeze.json`。
- QA0611 `run_visibility_plan.py`、`background_visibility_completion.py` 及其冻结输出；QA0609 novelty见证、semantic-motion；QA0608初始覆盖与本地RGB；QA0604／QA0611重观察与上下文掩膜；QA0603 `people-audited-final` 采样审计掩膜及当时的 `candidate/people_mask.py` 源码（只读，用于读出膨胀参数）；QA0628缺口与原因位集。

QA0603掩膜来自当时的人物分割与检测模型输出，本轮未重新推理。膨胀环解释是几何上的一致性（距离≤半径+1），不是逐像素的因果证明：环内像素也可能同时被模型核心覆盖。

`preserve.py` 只读运行实例状态接口、数据库与原片SHA。
