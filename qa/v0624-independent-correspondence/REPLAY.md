# QA0624复查与有需要时复跑

## 默认：读取冻结结果，不重复已完成推理

检查 `verification.json`、`frozen-files.json`、首次输出／输入SHA和 `preservation-after.json`。首轮主评分在 `spring-first-evaluation.json`，现用B7比较在 `existing-versus-dense-first.json`，全部风险场在 `spring-first-error-fields.npz`。后者已读GT，只能用于评分／风险诊断，不能进入推理。

输入与模型来源、精确Range、CRC、SHA、许可见 `public-data/spring-first-pair/download-manifest.json`、`weight-download.json`、`DATA-ATTRIBUTION.md`。只取两个PNG及一个前向flo5，未获取附加maps；不运行全归档下载。初次下载脚本拒绝覆盖现存目录。

## 环境与调用顺序

应用注册／评分使用仓库 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，提供NumPy、Pillow、OpenCV5。模型推理使用 `qa/sam2-runtime-v0448/.venv/bin/python`，Python3.12.14／torch2.5.1／torchvision0.20.1。h5py3.12.1只装在本QA `decoder-libs/`，评估器显式加入路径；没有改上述共享环境。MPS实际可用；CPU回放的资源／数值应另列，不冒充首次机器结果。

若新改动确实需要复跑，创建同级**新的**QA目录，复制脚本和只读协议／头信息，把原公开输入、权重和decoder目录作为只读引用；保留两层目录结构使B7根目录解析仍正确。不得复用首次输出目录或删除第一次输出。所有Python调用设 `PYTHONDONTWRITEBYTECODE=1`。

顺序为：

1. `test_four_sample_evidence.py`：四个评分口径控制，生成素材不是实拍。
2. `native_tiled_flow.py`：只读两个公开RGB和唯一固定checkpoint，拒绝GT／私人照片／网络输入；先输出两个完整流场和 `frozen-predictions-before-GT.json`。
3. `evaluate_dense_flow.py`：只有预测SHA相符后才解码flo5，按四相位评分全部有效像素、分块边界及实际回环假阳性。
4. `render_risk_audit.py`：原数据不变，只生成全部风险及确定性最坏窗口。
5. `compare_existing_alignment.py`：不改B7，先冻结矩阵／原生前向场，再评分；若原入口拒绝，保留失败，不以零流代替。

首次登记在前述JSON，后续复跑要有自己的新时间、代码SHA、预测SHA、耗时和独立结果。MPS输出不承诺不同系统／依赖间逐位一致；差异要报告，不覆盖首轮或调整阈值让它吻合。只有有新改动、失败或未解决测量问题时才重跑。

## 结果边界

一个1920×1080渲染对，不是官方全数据集排名、4K表现、实拍清人或模型训练。B7比较是人物／画笔长曝光逐来源对齐入口，不是两帧合成的默认路径。首次零流对照与后补B7结果分别保留。生成误差图不得标成清除照片。

`preserve.py before/after`只用于本地保护核验，读取原片完整SHA、不解码私人RGB，不输出凭据；首次记录已存在会拒绝覆盖。下次迭代应新建自己的保护记录，不能重复运行覆盖本轮。
