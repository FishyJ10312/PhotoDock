# QA0700 · 时间合成评测脚手架

时间合成（同一运动员的多个瞬间叠在一张图里）的评测工具。它不含合成引擎，只规定引擎要交出什么、怎么打分。计划和验收门槛见 2026-12-01 的《时间合成 MVP 计划》；本目录是其中的第 1 个 PR。

素材不入库。源序列和结果都放在仓库外的临时目录，脚本通过参数接收路径。

## 文件

| 文件 | 作用 |
| --- | --- |
| `extract_frames.py` | 把固定机位视频切成一组“连拍”帧，并记录来源、许可和 SHA-256 |
| `synthetic.py` | 生成带精确真值的序列，用来检验脚手架本身 |
| `baseline.py` | 朴素参考合成（中值底板、差异阈值、最近质心跟踪、直接贴回），是后续引擎要超过的基线，不是产品代码 |
| `run_engine.py` | 用产品引擎 `sequence_composite.py` 和主体识别 `sequence_subjects.py` 跑源序列并写出结果包（预览尺寸）。`--align` 对齐，`--empty` 用序列里的 `clean.png` 当空场底板，`--keep 1,2` 选保留哪些主体，`--no-shadows` 去掉影子。被拒绝的序列也会写出分析报告、主体列表和耗时 |
| `evaluate.py` | 按门槛给结果打分，输出 JSON 报告和 Markdown 汇总 |
| `seqmetrics.py` | 各项指标的计算和门槛常量 |
| `bundle.py` | 两种目录格式的读写和校验 |

## 源序列格式 `SRC/<序列名>/`

- 帧：按文件名排序的 PNG/JPEG/TIFF。`clean`、`base`、`output` 这三个文件名保留。
- `labels.json`（可选，人工标注）：

```json
{"main": 1,
 "subjects": {"1": "滑板手", "2": "路人"},
 "frames": {"0006.png": "labels/0006.png"},
 "clean": "clean.png",
 "expect": {"status": "done", "warnings": []}}
```

- 标注图是单通道 8 位 PNG：像素值是主体编号，0 是背景，255 表示不计分（影子、拿不准的边缘）。每组至少标 3 帧。
- `clean` 是同机位的空场照。有它时，残影指标对照空场；没有时只能对照结果自己的底图，查不出底图里的残影。
- `expect.status` 取 `done`、`refused` 或 `any`；`expect.warnings` 列出必须出现的提示代码（如 `plate_holes`）。反例组靠它验收“失败可见”。

## 结果格式 `RESULT/<序列名>/result.json`

引擎每跑一组写一个目录：

```json
{"version": 1, "status": "done", "message": "", "warnings": [],
 "frames": ["0000.png", "0001.png"],
 "base": "base.png", "output": "output.png",
 "subjects": [{"id": 1, "name": "人 + 滑板", "default": true, "kept": true,
               "masks": {"3": "subject-1/0003.png"}}],
 "instances": [{"subject": 1, "frame": 3}],
 "transforms": {"3": [[1, 0, 0], [0, 1, 0]]},
 "seconds": {"analyse": 1.2, "compose": 0.4}}
```

- `subjects[].masks` 是该主体在每一帧上的遮罩（8 位，大于 127 算主体），坐标系与 `output` 相同。未保留的主体也要列出。
- `instances` 是实际贴进成片的瞬间，按叠放顺序从下到上。
- `transforms` 可选：输入帧到输出坐标的 2×3 仿射，按输出尺寸表示；不写表示没有对齐。
- 拒绝出图时写 `"status": "refused"` 和中文 `message`，不需要其他字段。
- `review.json`（可选）：人工看过后写 `{"usable": true}`，用于“选完即可用率”。
- 所有路径必须在各自目录内；指向目录外的路径会被拒绝，不参与打分。
- 输出可以小于源帧（比如 1600px 预览），标注和空场会缩放到输出尺寸再比较。

## 指标和门槛

| 指标 | 一组序列怎样算通过 | 需要通过的序列比例 | 需要 |
| --- | --- | --- | --- |
| failure_visible | 状态与预期一致，预期的提示都出现，拒绝时有文字说明 | 100% | — |
| identification | 每个标注帧里，覆盖主运动员最多的是同一个主体，它是默认预选，且没有把别的标注主体并进来 | 90% | 标注 |
| tracking | 保留主体的遮罩没有落到别的标注主体上 | 90% | 标注 |
| recall | 每个标注瞬间的遮罩召回 ≥ 95% | 100% | 标注 |
| residual | 保留瞬间以外，与参考差异 ≤ 4 个 sRGB 码值的像素 ≥ 99.5% | 100% | 最好有空场 |
| seam | 每个瞬间遮罩外一圈，源帧与底图的平均差异 ≤ 8 码值 | 100% | 源帧 |
| spacing | 相邻瞬间质心间距的变异系数 ≤ 0.25 | 100% | ≥ 3 个瞬间 |
| deterministic | 两次运行的输出文件逐字节一致 | 100% | `--again` |
| usable | 人工评分为可用 | 80% | `review.json` |

速度只记录在报告的 `seconds` 里，门槛（M4 Pro、20 张 24MP）在 Mac 验收时核对。相邻瞬间的重叠比例作为参考值写进报告，不设门槛。“涂抹识别”用固定的模拟涂抹轨迹 `seqmetrics.simulated_stroke` 回放，目前在 `tests/test_sequence_subjects.py` 里对 `Subjects.from_stroke` 验证，等界面那个 PR 定下涂抹的存储格式后再接进结果包。

对照空场时两边都先做轻微高斯模糊，压掉单帧噪声；遮罩外一圈的宽度按最长边的 1/500 取，最小 2 像素。

## 复现

```sh
SRC=$(mktemp -d); RUN=$(mktemp -d); RUN2=$(mktemp -d)
python -I qa/v0700-sequence/synthetic.py $SRC                 # 或用 extract_frames.py 准备公开视频
python -I qa/v0700-sequence/baseline.py $SRC $RUN
python -I qa/v0700-sequence/baseline.py $SRC $RUN2                # 产品引擎把 baseline.py 换成 run_engine.py
python -I qa/v0700-sequence/evaluate.py $SRC $RUN report.json --again $RUN2
```

公开视频：

```sh
python -I qa/v0700-sequence/extract_frames.py VIDEO.mp4 $SRC/<序列名> --start 2.0 --duration 1.5 --count 30 \
    --url <素材页面> --author <作者> --licence "Pexels License"
```

每个来源单独放在一个新的空临时目录。视频帧有压缩和运动模糊，只用于开发，不作为验收结论；正式验收用三脚架 RAW 连拍。

## 当前结果（2026-12-01）

### 生成序列（Linux 云端）

7 组生成序列上，朴素基线和产品引擎的对比。它说明脚手架能把问题查出来、引擎的规则是对的，不代表任何真实照片上的效果。

| 序列 | 内容 | 朴素基线 | 引擎 |
| --- | --- | --- | --- |
| single | 单人横穿 | 自动指标全部通过 | 全部通过 |
| shadow | 主体带一块分离的影子 | 全部通过（影子被当成另一个主体，未保留） | 全部通过；影子随主体保留，`--no-shadows` 可去掉 |
| passerby | 另有路人反向走过 | 全部通过；路人被列为主体但不出现在成片里 | 全部通过；路人是 2 号主体，默认不保留 |
| busy | 晃动的树叶、闪烁的灯、远处驶过的车、带影子的主体 | 全部通过 | 全部通过；树叶不算前景，灯不算主体，车是 2 号主体 |
| crossing | 两个主体路径交汇 | identification 未通过：交汇的那一帧两个主体被并成一个 | identification 未通过，原因相同；交汇的 6 帧被标为 `merged_frames`，不会被选作瞬间，其余指标通过 |
| pan | 镜头平移（反例） | failure_visible、residual、seam 未通过：没有拒绝，直接出了坏图 | 通过：拒绝出图，提示只支持固定机位 |
| inplace | 原地起跳（反例） | failure_visible 等未通过：底板里留着站立的主体，没有任何提示 | 通过：给出 `plate_holes` 并拒绝；加 `--empty` 后正常出图（地面和空中两个瞬间），不再提示 |

汇总：引擎 failure_visible 7/7，identification 4/5（门槛 90%，未达标，差在 crossing），其余各项 5/5。

已知缺口：两个主体贴在一起的那几帧，遮罩分不开，只能不选这些帧。busy 这组对朴素基线也不难，说明生成序列里的干扰比真实场地弱，结论要看下面的真实视频。

### 公开视频（Mac，Pexels 4 段，各抽 30–36 帧）

主体识别之前的引擎（只有底板、前景和选帧）在 4 段视频上的结果：3 段正例（BMX 土坡、滑板台阶、跑酷）全部被 `little_motion` 拒绝，4 段都报了 `plate_holes`。原因是一帧里所有前景被当成一个主体，树叶、车辆、路人和光斑都并了进去。朴素基线能出图但质量不行：residual 0.49–0.83（门槛 0.995），接缝 11–111 码值（门槛 8），原地跳的反例没有任何提示。

主体识别之后（提交 ada3ab8，M 系列 Mac，分析尺寸长边 1600）：4 段里 1 号主体都是运动员。

| 序列 | 不对齐 | `--align` | `--empty` | 人眼看图 |
| --- | --- | --- | --- | --- |
| bmx-sandheap | 出图，2 个瞬间 | 出图，2 个瞬间 | 出图，3 个瞬间，间距不匀（CV 0.34） | 抠图完整，背景干净；腾空后影子成了另一个主体，那一帧没有影子 |
| skate-ledge | 拒绝 `little_motion` | 同左 | 同左 | 主体和滑板都抠对了；人朝镜头骑来、越来越大，瞬间互相重叠 |
| parkour-vault | 拒绝 `little_motion` | 出图，3 个瞬间 | 空场对不上，未使用 | 腿没抠出来（深色裤子对暗背景），越过障碍前后被分成两个主体；路过的公交车在背景里留下拖影 |
| snowboard-inplace（反例） | 拒绝并提示 `plate_holes` | 同左 | 没有空场照 | 结果正确；主体只是碎片，和背景人群并在一起 |

指标：出图的序列 residual 0.82–0.84（BMX）和 0.12（跑酷），接缝 10–32 码值，都未达标；determinism 达标。BMX 的空场参考是视频开头的一帧，和后面的画面本身就有差别（车轮在沙上留痕），所以它的 residual 不全是引擎的问题。耗时：分析 7–10 秒，合成约 2 秒；对齐时分析 15–20 秒，合成 6–7 秒。

据此又改了一轮（本提交），真实视频上的效果待下一次重跑确认：

- 瞬间数量优先：排不开时允许两个瞬间重叠到 40%（后面的盖住前面的，结果里给出 `moments_overlap`），再不行才减少数量。
- 影子判定放宽到日光下偏蓝的影子；腾空时影子留在地面，只要求它和主体朝同一个方向移动。
- 前景阈值从 4σ 降到约 2σ（闪烁区域仍按像素抬高），续接断开的轨迹时放宽面积和颜色的限制。
- `plate_holes` 只在主体路径上确实留有残影时给出。

还缺：跟拍反例，以及凑满 10 段。低对比度的肢体只靠差异抠不全，要等人物模型接入后再补。视频素材不入库，来源记录在各序列的 `source.json`。
