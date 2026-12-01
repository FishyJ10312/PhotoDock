# QA0700 · 时间合成评测脚手架

时间合成（同一运动员的多个瞬间叠在一张图里）的评测工具。它不含合成引擎，只规定引擎要交出什么、怎么打分。计划和验收门槛见 2026-12-01 的《时间合成 MVP 计划》；本目录是其中的第 1 个 PR。

素材不入库。源序列和结果都放在仓库外的临时目录，脚本通过参数接收路径。

## 文件

| 文件 | 作用 |
| --- | --- |
| `extract_frames.py` | 把固定机位视频切成一组“连拍”帧，并记录来源、许可和 SHA-256 |
| `synthetic.py` | 生成带精确真值的序列，用来检验脚手架本身 |
| `baseline.py` | 朴素参考合成（中值底板、差异阈值、最近质心跟踪、直接贴回），是后续引擎要超过的基线，不是产品代码 |
| `run_engine.py` | 用产品引擎 `sequence_composite.py` 跑源序列并写出结果包（预览尺寸，可选对齐） |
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

速度只记录在报告的 `seconds` 里，门槛（M4 Pro、20 张 24MP）在 Mac 验收时核对。相邻瞬间的重叠比例作为参考值写进报告，不设门槛。“涂抹识别”的回放在主体识别那个 PR 接入，这里先提供固定的模拟涂抹轨迹 `seqmetrics.simulated_stroke`。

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

## 当前结果（2026-12-01，Linux 云端，仅生成序列）

6 组生成序列上，朴素基线和产品引擎（`sequence_composite.py`，尚未区分多个主体）的对比。它说明脚手架能把问题查出来、引擎的机制是对的，不代表任何真实照片上的效果。

| 序列 | 内容 | 朴素基线 | 引擎 |
| --- | --- | --- | --- |
| single | 单人横穿 | 自动指标全部通过 | 全部通过 |
| shadow | 主体带影子 | 全部通过（影子被当成另一个主体，未保留） | 全部通过（影子随主体保留） |
| passerby | 另有路人反向走过 | 全部通过；路人被列为主体但不出现在成片里 | identification 未通过：路人和运动员算作同一个主体，一起被贴进成片 |
| crossing | 两个主体路径交汇 | identification 未通过：交汇的那一帧两个主体被并成一个 | identification 未通过，原因同上 |
| pan | 镜头平移（反例） | failure_visible、residual、seam 未通过：没有拒绝，直接出了坏图 | 通过：拒绝出图，提示只支持固定机位 |
| inplace | 原地起跳（反例） | failure_visible 等未通过：底板里留着站立的主体，没有任何提示 | 通过：给出 `plate_holes`，并因主体位移太小拒绝出图 |

passerby 和 crossing 要等主体识别与跟踪（下一个 PR）才能通过。

尚未完成：公开固定机位体育视频上的基线。云端环境访问不了 Pexels，需要在 Mac 上下载和抽帧后再跑。
