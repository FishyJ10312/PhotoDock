# QA0619：公开实拍数据的标注与许可可行性

核查日期：2026-11-17；下载响应头观测时间：04:25:13–04:25:14 UTC（悉尼 15:25）。本报告是 QA0619 的**元数据子任务**，仅核查 **CDNet 2014、DAVIS 2017、ViSha** 三个数据家族的作者主页、官方仓库、原始论文和公开目录元信息。此子任务未获取媒体内容、归档目录或归档成员；未登录、接受新条款、付款、训练、拟合或执行算法；只创建／更新本文件。下文“本轮”均限于此子任务，**不概括整个 QA0619 的媒体获取情况**。

主任务已另行取得 busStation 小样，其实测尺寸、temporal ROI、范围请求与本地观察以 [local-evidence/result.json](PROJECT_ROOT/qa/v0619-public-data-feasibility/local-evidence/result.json) 和 [sample/download-manifest.json](PROJECT_ROOT/qa/v0619-public-data-feasibility/sample/download-manifest.json) 为准；本元数据子任务没有独立读取或复核这些媒体。

## 可用于什么、不能证明什么

| 数据家族 | 可用的原始标注 | 对本题的实际边界 |
| --- | --- | --- |
| CDNet 2014 | 逐帧运动／静态／硬阴影／未知／ROI 标签 | 可核查已标出的硬移动阴影；运动标签不是完整语义物体轮廓，静态标签不是全面无影背景证明。详见下文。 |
| DAVIS 2017 | 目标实例的逐帧像素掩膜及实例 ID | 最接近人物、自行车、推车的可见轮廓评估；缺少单独阴影类、像素对应、背景可见性和移除后的 RGB 真值。详见下文。 |
| ViSha | 逐帧二值阴影掩膜 | 可评估阴影检测；不是人物／车轮／车架掩膜，也不是目标与其影子的对应标注。详见下文。 |

**没有查到任何一组在公开规格中同时提供完整目标轮廓、阴影与洁净背景分离、物理面跨帧对应／可见性以及目标移除后的实拍背景真值。** 这是本轮对已核查公开规格的结论，不是断言所有归档中绝无其他文件。逐帧标注、跨帧实例身份、像素对应和反事实背景是不同证据，不能互相替代。

暴露记录依据本次任务给定的项目历史：CDNet `peopleInShade`、`bungalows`，DAVIS `bmx-trees`、`stroller` 已用于 PhotoDock 开发，**均不得称盲测**。本轮未查看 `busStation` 媒体；这也不能证明项目全历史中从未接触它。

## 1. CDNet 2014

### 实拍、标注和 temporal ROI

官方主页明确说明两个版本均为相机实拍、无 CGI，2014 版包含 2012 版的视频。[CDNet 官方主页](https://changedetection.net/)

官方 2014 下载页的像素类定义如下。序列包内有 JPEG 输入、BMP groundtruth、空间 ROI 文件和 `temporalROI.txt`；后者的两个帧号限定官方计分的帧范围，不表示对应、遮挡或背景可见性真值。[CDNet 2014 下载页](https://changedetection.net/dataset2014/)

| 灰度值 | 官方含义 | 本题不能作出的推断 |
| --- | --- | --- |
| 0 | Static | 不能直接推断无静态阴影、无对象、光照一致或干净背景 |
| 50 | Hard shadow | 不能据此覆盖所有软影、静态影或反光 |
| 85 | Outside region of interest | 不应作为正例或负例计分 |
| 170 | Unknown motion | 不能硬并入对象、阴影或洁净背景 |
| 255 | Motion | 不能直接解释为某个语义对象的完整可见轮廓 |

原作者论文进一步限定：50 是边界清晰的硬移动阴影；半遮挡、运动模糊及接近运动目标边界的像素会落入 Unknown。因而细轮缘、辐条和车架若处在这些位置，255 没有“完整覆盖”的保证。2012 原论文给出其视频分辨率范围 320×240–720×576；本元数据子任务未读取 `busStation` JPEG 或 `temporalROI.txt`，**该序列的实测尺寸与具体 ROI 帧号以主任务的小样记录为准，不由这里的文献范围或 HEAD 推导**。[作者托管的 CDNet 原始论文，§3、§3.2](https://www.porikli.com/mysite/pdfs/porikli%202012%20-%20changedetectionnet%20A%20new%20change%20detection%20benchmark%20dataset.pdf)

2014 论文延续五类定义，并说明初始化阶段的前几百帧可为 Non-ROI；官方运动检测指标把阴影按静态类处理。因此沿用官方总分不能直接证明阴影被正确移除。[CDNet 2014 原始论文，§3.2–3.3](https://www.cv-foundation.org/openaccess/content_cvpr_workshops_2014/W12/papers/Wang_CDnet_2014_An_2014_CVPR_paper.pdf)

### busStation 官方小范围获取条件

官方页面列出 `shadow/busStation` 为 **1250 帧**，有独立 ZIP 和 7z，不必获取整个类别。页面本身没有要求注册或点击接受额外协议。[CDNet 2014 单序列下载入口](https://changedetection.net/dataset2014/)

以下是本轮实际发送 **HEAD + `Range: bytes=0-0`** 获得的响应；没有发媒体 GET，也没有读取响应体。206 与 `Accept-Ranges` 是服务器声明的可分段证据，**不是小样 GET 已经成功的证明**。

| 官方归档 URL | HEAD 状态 | Content-Range | 声明总大小 | Accept-Ranges |
| --- | --- | --- | --- | --- |
| [busStation.zip](https://changedetection.net/static/dataset/shadow/busStation.zip) | 206 | `bytes 0-0/21961518` | 21,961,518 B / 20.944 MiB | bytes |
| [busStation.7z](https://changedetection.net/static/dataset/shadow/busStation.7z) | 206 | `bytes 0-0/17317046` | 17,317,046 B / 16.515 MiB | bytes |

ZIP 的 `Last-Modified` 为 `Tue, 14 Jan 2014 22:22:42 GMT`，7z 为 `Tue, 14 Jan 2014 22:23:20 GMT`。两者响应的 `Content-Length: 1` 是请求的范围长度，**不是整个归档大小**。完整归档均超过上级协议的 16 MiB 小样预算；本轮没有触发 `bungalows` 备选获取。

### 公开评测邀请与许可范围

原始依据是官方主页 Participation：作者邀请 “Researchers from both academia and industry” 测试变化／运动检测算法并报告方法及结果；发表使用结果时要求承认网站并引用论文。若提交为官方网站排名，还需遵守各类别全部序列、统一参数等规则，8 对小样不能冒称完整官方 CDNet 成绩。[CDNet 官方参与规则](https://changedetection.net/)

**状态：PUBLIC ACCESS；BENCHMARK INVITED；DATA LICENSE UNKNOWN。** 在本轮主页、Overview 和 2014 下载页中未见明确覆盖视频／帧／标注的标准数据许可证或再分发、商业素材授权。公开邀请提供评测用途的作者意图依据，但不能升级成任意使用或再分发许可。没有发现额外点击接受条款，仅能描述本轮访问路径。[主页](https://changedetection.net/)、[Overview](https://changedetection.net/datasetOverview/)、[下载页](https://changedetection.net/dataset2014/)

若后续获取的前置门槛是“必须有明确素材数据许可证”，本轮证据不满足该门槛，应保持停止；不能把无登录直链等同于许可已确定。

## 2. DAVIS 2017

### 目标轮廓、身份与分辨率

2017 原论文定义多实例像素分割，语义上将人物与可分离的携带物分开，并保留各目标 ID。Train/Val 公开整段标注；Test-Dev 与 Test-Challenge 只公开首帧掩膜，后续真值未公开。论文指出新增视频多数为原始 3840×2160，也有 1440p、1080p、720p；480p 是下采样评测版本。[DAVIS 2017 原始论文，§2–3](https://arxiv.org/pdf/1704.00675)

作者仓库元数据将 `bmx-trees` 列为 val、80 帧，`stroller` 列为 train、91 帧，两者都来自 2016 序列。2016 原论文说明该批素材实拍于 Full HD 1080p／24 fps；这支持其高清来源，但本轮没有读取实际 JPEG 尺寸或核验逐帧细结构。[作者序列元数据](https://raw.githubusercontent.com/fperazzi/davis-2017/main/data/db_info.yaml)、[继承素材的原始 DAVIS 论文，§3](https://www.cv-foundation.org/openaccess/content_cvpr_2016/papers/Perazzi_A_Benchmark_Dataset_CVPR_2016_paper.pdf)

官方评测读取逐帧实例 PNG，255 单独作为 void。**实例 ID 能支持对象级跨帧身份；不能由此推导像素／表面点的对应、遮挡后的外形、可见背景证明或光流真值。** 背景标签也不是“所有对象和阴影均不存在”。本题中可以评估已选对象的可见分割边界，但“所有薄轮缘／车架都已精确标出”仍需逐帧审阅，不能仅凭数据集名称认证。[官方评测数据读取代码](https://raw.githubusercontent.com/davisvideochallenge/davis2017-evaluation/master/davis2017/davis.py)

### 公开获取与 HEAD 元信息

官方页直接链接 TrainVal 的图像与标注，提供 480p 和 Full-Resolution；同一 TrainVal 的 semi-supervised 与 unsupervised 标注不同，不能混用。该页未列逐序列独立归档，本轮未进一步获取归档内容。[DAVIS 2017 官方下载页](https://davischallenge.org/davis2017/code.html)

| 官方归档 URL | HEAD + Range 状态 | Content-Range | 声明总大小 | Accept-Ranges |
| --- | --- | --- | --- | --- |
| [TrainVal 480p](https://data.vision.ee.ethz.ch/csergi/share/davis/DAVIS-2017-trainval-480p.zip) | 206 | `bytes 0-0/832766765` | 832,766,765 B / 794.188 MiB | bytes |
| [TrainVal Full-Resolution](https://data.vision.ee.ethz.ch/csergi/share/davis/DAVIS-2017-trainval-Full-Resolution.zip) | 206 | `bytes 0-0/2956935323` | 2,956,935,323 B / 2819.953 MiB | bytes |

同样仅 HEAD、零响应体读取。480p 的 `Last-Modified` 为 `Wed, 05 Apr 2017 15:28:22 GMT`；Full-Resolution 为 `Wed, 05 Apr 2017 15:19:33 GMT`。

### 必须分开记录的许可

| 范围 | 本轮观察到的官方声明 |
| --- | --- |
| 整体 DAVIS 2017 Dataset 元数据 | 实时主页 JSON-LD 的 `license` 为 CC BY-NC 4.0；作者网站源码同样可复核。[官方主页](https://davischallenge.org/)、[官方网站源码](https://raw.githubusercontent.com/davisvideochallenge/davisvideochallenge.github.io/master/index.html) |
| 后来新增的 annotations | 2019 semi-supervised 页面明确称新增标注归挑战组织者，并给出 CC BY 4.0；该句并未把原视频重新授权为 CC BY。[官方标注声明](https://davischallenge.org/challenge2019/semisupervised.html) |
| Python 评测代码 | `davis2017-evaluation/LICENSE` 为 BSD 3-Clause，涉及源代码／二进制分发、保留声明和不得借作者名背书等条件；它不是视频或标注的数据许可。[官方代码 LICENSE](https://raw.githubusercontent.com/davisvideochallenge/davis2017-evaluation/master/LICENSE) |

CC BY-NC 4.0 要求署名、许可链接、标明修改并限制商业用途；CC BY 4.0 的署名等条件仍在，但不含 NC。这里只记录作者所指向的范围，不替作者解决整体元数据与新增标注声明的范围差异。[CC BY-NC 官方说明](https://creativecommons.org/licenses/by-nc/4.0/)、[CC BY 官方说明](https://creativecommons.org/licenses/by/4.0/)

**状态：PUBLIC ACCESS；DATASET METADATA = CC BY-NC 4.0；NEW ANNOTATIONS = CC BY 4.0（声明范围内）；原视频单独、无条件商业使用／再分发许可 = UNKNOWN。** 不得用 BSD、MIT 或任意代码许可证替代素材许可，也不得笼统写成“DAVIS 全部 CC BY”。

## 3. ViSha（Video Shadow Detection）

### 实拍来源与阴影真值

作者主页说明有 120 段、11,685 帧，50 段 train／70 段 test；其中 59 段自拍，其余来自五个视频跟踪基准。此处只核查 ViSha 作者对来源的说明，未另行检查那些基准或其素材许可。视频统一为 30 fps，因此不是全部保留原拍摄时序。[ViSha 作者主页](https://erasernut.github.io/ViSha.html)

原论文 §3.2 说明逐帧人工二值阴影掩膜、复核及软阴影跨帧一致性；背光物体自身变暗的部分按非阴影处理。所谓 object-level annotations 在这里不能解释成投影物体的独立轮廓／实例对应。二值非阴影区域仍可能包含人物、车辆等，**不是干净背景**；跨帧一致的标影要求也不是像素对应、物理面可见性或阴影移除后的 RGB 真值。论文报告的 416×416 是网络处理尺寸，不能当成数据原生分辨率。本轮未找到官方逐序列原生尺寸表，故记 **UNKNOWN**。[ViSha 原始论文，§3.1–3.3、§4.4](https://arxiv.org/html/2103.06533)

### 下载与许可

作者页面给出 [官方 Google Drive 发布目录](https://drive.google.com/drive/folders/1Hp2mn_ui8I9GfxpXbLZ8zOvLlc_YJH4X?usp=sharing) 和 [Baidu 发布链接](https://pan.baidu.com/s/1DYjXERQuIlbtNPe4wFcJXA)（作者页面公布提取码 `q0lh`）。本轮匿名获取 Drive 目录 HTML 为 200，能列出 `train`、`test` 文件夹及 Download 操作；没有点击下载。目录显示的总文件大小为破折号，**归档大小、下载 Range 能力及完整媒体可下载性均未验证**。Baidu 仅核对作者所给链接，未登录或输入提取码。[作者下载入口](https://erasernut.github.io/ViSha.html)

**DATA LICENSE = UNKNOWN。** 作者主页要求引用论文，但未给出明确数据许可证；官方仓库 README 也未见明确数据授权。该仓库的 [License 问题 #5](https://github.com/eraserNut/ViSha/issues/5) 在本轮仍公开为 Open、没有作者答复可供采用；匿名读取的 [官方 issue 元数据](https://api.github.com/repos/eraserNut/ViSha/issues/5) 返回 `state: open`、`comments: 0`。公共链接和引用请求不构成商业或再分发许可；其转引素材的权利也不能由仓库代码许可自动覆盖。[ViSha 官方仓库](https://github.com/eraserNut/ViSha)

## 对 QA0619 的证据约束

1. 可以把 CDNet `50` 与多个其他帧同坐标的 `0` 当作**待核验的标签候选**；不能直接称为已认证无影背景、同一物理面或亚像素配准真值。空间 ROI、temporal ROI 与 85／170 必须保留其排除含义。
2. DAVIS 的轮廓评估与 ViSha 的阴影评估不能拼成同一场景的联合真值。三组规格也未提供本题所需的反事实背景配对。
3. 本元数据子任务没有导入数据、查看源图或运行 PhotoDock；主任务另行取得的小样及其观察见开头所链的两份记录。两者都不能仅凭本文升级为“完整移除通过”、独立 GT 已确立、盲测通过或发布就绪的声明。
